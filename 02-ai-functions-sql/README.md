# Turn customer messages into columns with three SQL functions on Databricks

![Cover: a customer message becomes a row with columns](images/cover.png)

"How many customers reported a safety problem this week?" is a simple question. But if the answer is hidden in hundreds of free-text messages, `GROUP BY` cannot help you.

**AI Functions** close this gap. They are built into Databricks SQL, and they run a language model on every row of a table. You do not write Python, manage an API key or deploy a model.

In this post we take 12 customer messages and turn them into a table with a category, an order number, a bike model, an error code, an amount and a one-line summary. You need basic SQL and no earlier experience with AI.

This is part 2 of a series about AI engineering on Databricks. [Part 1](../01-rag-pipeline) built a RAG pipeline that answers questions about documents. You do not need it to follow this one.

> **About the examples.** The messages were written for this post. They belong to Aurora Bikes, a fictional e-bike company.
>
> The screenshots come from a Databricks free trial workspace on AWS with serverless compute, in December 2026. Model answers can vary, so your results may differ.

The complete [notebook](notebooks/ai_functions_in_sql.ipynb) is in this folder. It creates its own sample data, so there is nothing to upload.

## 1. Three functions, three questions

| Function | Question | Returns |
|---|---|---|
| `ai_classify` | Which team should handle this? | One label from your list |
| `ai_extract`, or `ai_query` | Which facts does it contain? | The fields you ask for |
| `ai_summarize` | What is it about? | A short text |

**What you need**

- A workspace in a [region that supports AI Functions](https://docs.databricks.com/aws/en/large-language-models/ai-functions)
- Serverless compute, or a Pro or Serverless SQL warehouse. Classic SQL warehouses do not support these functions
- On a cluster, Databricks recommends Runtime 18.2 or above

`ai_summarize` is in Public Preview at the time of writing.

**On a free trial?** `ai_extract` was blocked in the trial workspace used here: "Access to this model is disabled for your workspace". Section 4 shows both `ai_extract` and the `ai_query` version that worked instead.

## 2. Start with one message

Before you process a table, look at one raw result:

```sql
SELECT to_json(ai_classify(
         message,
         '["delivery", "repair", "billing", "product_question", "safety"]',
         map('version', '2.1')
       )) AS result
FROM customer_messages
WHERE message_id = 5;
```

![Databricks notebook: ai_classify returns JSON with the value safety, no error, and version 2.1](images/databricks-raw-classify.png)

The result is a `VARIANT`, a column that holds JSON-like data. `to_json` turns it into text, because the notebook could not display the raw type. It has three parts: `response` is the answer, `error_message` tells you if something went wrong, and `metadata` names the version.

Two small habits save trouble later:

- **Name the version.** Without `'version', '2.1'`, Databricks picks a version from the input types, and different versions return different shapes.
- **Read the value with a path.** `result:response[0].value::STRING` takes the first label and turns it into normal text.

## 3. Describe your labels

Message 5 is about a brake lever that came loose downhill, with a child on the bike. Is that "repair" or "safety"? Both words fit, so a name alone leaves the decision to the model. A description makes the rule clear:

```sql
'{
  "repair": "A fault or broken part that needs fixing, with no danger to people",
  "safety": "Anything that could injure someone or start a fire, even if the customer only asks a question"
}'
```

The first single call, with names only, said "safety". The next one said "repair". Same message, same code. So I classified message 5 ten times with each set of labels:

![Ten runs: names only gave safety 8 times, descriptions gave safety 9 times](images/databricks-repeat-test.png)

"Safety" came back 8 times out of 10 with names only, and 9 times out of 10 with descriptions. That is too small a test to prove that descriptions help. It does prove something else: **a model can change its mind about a borderline message.** Section 7 shows how to find those messages.

## 4. Ask for typed fields

`ai_extract` accepts a simple list of names, such as `'["order_number", "bike_model"]'`. A schema with types and descriptions gives you more control:

```sql
ai_extract(
  message,
  '{
    "order_number": {"type": "string", "description": "Starts with AUR-. A serial number is not an order number"},
    "bike_model":   {"type": "enum", "labels": ["AB-200", "AB-300"]},
    "error_code":   {"type": "string", "description": "The letter E and two digits, as shown on the bike display"},
    "amount_eur":   {"type": "number", "description": "Money the customer paid or wants back"}
  }',
  map('version', '2.1')
)
```

- `number` lets you use `sum()` later.
- `enum` allows only the values you list.
- The description explains the traps. Message 5 contains the serial number `AB2-52210` and no order number, so the correct answer is an empty field.

### If `ai_extract` is blocked

`ai_query` sends your own prompt to a model that you choose. With `responseFormat`, the model must answer in the structure you define:

```sql
ai_query(
  'system.ai.gpt-oss-120b',
  concat('Extract the fields from this customer message. Use null for a field that is not in the message. Message: ', message),
  responseFormat => '{
    "type": "json_schema",
    "json_schema": {"name": "fields", "strict": true, "schema": {
      "type": "object",
      "properties": {
        "order_number": {"type": ["string", "null"], "description": "Starts with AUR-. A serial number is not an order number"},
        "bike_model":   {"type": ["string", "null"], "enum": ["AB-200", "AB-300", null]},
        "error_code":   {"type": ["string", "null"], "description": "The letter E and two digits, as shown on the bike display"},
        "amount_eur":   {"type": ["number", "null"], "description": "Money the customer paid or wants back"}
      },
      "required": ["order_number", "bike_model", "error_code", "amount_eur"]
    }}
  }',
  failOnError => false
)
```

- `["string", "null"]` allows an empty field. Without it, the model has to invent a value.
- `failOnError => false` keeps the query running if one row fails. The result then has two parts, `result` and `errorMessage`.

All results below come from this version. For message 5 it returned the bike model AB-200 and no order number, so the serial number did not fool it. I could not test `ai_extract` in this workspace.

## 5. Summarize

```sql
ai_summarize(message, 15)
```

The second argument is the approximate number of words. The default is 50, and 0 removes the limit.

Message 12 is the longest one. A customer describes a rainy ride, error E11 and a hard ride home without the motor, and then asks for a mechanic to visit or for the bike to be collected. The summary:

> Bike malfunctioned with E11 error, needs repair or service.

That is correct and short, but the actual request is gone. Use summaries to scan a list, and keep the original message next to them.

## 6. Run the model once, query many times

![Diagram: messages pass through three AI functions into a saved table, which plain SQL then filters, counts and joins](images/flow.png)

Every call costs time and money. If you put `ai_classify` directly into a dashboard query, the model can run again each time the dashboard refreshes. So we save the results in a table and process **only messages that have no result yet**:

```sql
INSERT INTO message_ai_results
SELECT
  message_id,
  ai_classify(message, '{ ...labels with descriptions... }',
              map('version', '2.1', 'enableConfidenceScores', 'true')),
  ai_query('system.ai.gpt-oss-120b', ...),   -- or ai_extract
  ai_summarize(message, 15)
FROM customer_messages m
WHERE NOT EXISTS (
  SELECT 1 FROM message_ai_results r WHERE r.message_id = m.message_id
);
```

A view then turns the saved results into normal columns. It does not call a model:

```sql
CREATE OR REPLACE VIEW message_insights AS
SELECT
  m.message_id,
  r.category_result:response[0].value::STRING            AS category,
  r.category_result:response[0].confidence_score::DOUBLE AS confidence,
  r.fields_result.result:order_number::STRING            AS order_number,
  r.fields_result.result:amount_eur::DOUBLE              AS amount_eur,
  r.summary
  -- the notebook has all columns
FROM customer_messages m
JOIN message_ai_results r USING (message_id);
```

The path for the fields fits the `ai_query` result. With `ai_extract` it would be `r.fields_result:response.order_number.value::STRING`.

![Twelve messages as rows with category, confidence, order number, bike model, error code, amount and summary](images/databricks-insights.png)

Now the question from the start needs only a `GROUP BY`:

```sql
SELECT category,
       count(*)          AS messages,
       count(error_code) AS with_error_code,
       sum(amount_eur)   AS amount_eur
FROM message_insights
GROUP BY category
ORDER BY messages DESC, category;
```

![Messages per category: billing 3, repair 3, delivery 2, product question 2, safety 2](images/databricks-group-by.png)

Two safety messages, number 5 and 6. The notebook version of the query also lists the message numbers. Neither customer used the word "safety", so a text search would have missed both.

The first `INSERT` added 12 rows. Then two new messages arrived, I ran the same cell again, and it added 2 rows. The first 12 were skipped:

![The two new messages with category, order number, bike model and summary](images/databricks-new-messages.png)

## 7. Check the answers

Before you trust a column, compare it with answers from a person. We write down the correct values for the 12 messages and count the matches:

```sql
SELECT count(*)                                    AS messages,
       count_if(i.category     <=> k.category)     AS category,
       count_if(i.order_number <=> k.order_number) AS order_number
       -- the notebook checks all columns
FROM answer_key k
LEFT JOIN message_insights i USING (message_id);
```

`<=>` is an equals sign that also treats two empty values as equal. That matters here, because an empty field is often the correct answer.

![All 12 messages correct in every column, with names only and with descriptions](images/databricks-accuracy.png)

12 out of 12 in every column. That looks perfect, but there are two reasons to be careful:

- **It is a small, clean test.** Twelve invented messages in good English are easier than a real inbox.
- **One run hides the doubt.** We already saw message 5 change between "safety" and "repair".

The confidence score helps with the second point. Sort by it, lowest first:

![The five least certain messages. Message 5 is first with a confidence of 0.65](images/databricks-confidence.png)

Message 5 is at the top with 0.65, and we saw its label change. Next comes message 11, which mentions two topics. So a practical rule is to **send the least certain messages to a person**. The score is not a probability you can rely on, so choose the limit with your own data.

## 8. What does it cost?

You pay for the model and, separately, for the compute that runs the query. These are the [published list prices](https://www.databricks.com/product/pricing/ai-functions) for US East in December 2026:

| Function | Price for 1,000 short texts |
|---|---|
| `ai_classify` | USD 0.21 to 0.42 |
| `ai_extract` | USD 2.10 to 4.20 |
| `ai_summarize` | Not in that table |
| `ai_query` | Depends on the model and the number of tokens |

Other regions and clouds can have different prices.

Four habits keep the bill small:

1. Test with 10 rows and read them.
2. Save the results, and send only new rows.
3. Ask only for fields you use.
4. Look at your real usage in `system.billing.usage`. It usually appears within 12 hours. The notebook has the query.

## 9. When to use something else

- **Totals and dates that are already in columns:** use normal SQL. A model adds cost and can be wrong.
- **Several yes/no questions or scores about one text:** look at `ai_decide`.
- **Your own prompt or a specific model:** use `ai_query`, as in section 4.
- **PDFs and scans:** read them with `ai_parse_document` first, then pass the result to `ai_classify` or `ai_extract`. Part 1 explains what to do if your trial blocks that function.

## 10. Key takeaways

1. **Look at one raw result first**, and name the version.
2. **Describe labels and fields.** Write down the rule a new colleague would need.
3. **Allow empty fields.** Otherwise the model may invent a value.
4. **Run the model once per message** and save the result. After that it is plain SQL.
5. **Check against answers from a person**, and repeat the borderline cases.
6. **Send the least certain rows to a person.**

## References

- [AI Functions overview](https://docs.databricks.com/aws/en/large-language-models/ai-functions)
- [`ai_classify`](https://docs.databricks.com/aws/en/sql/language-manual/functions/ai_classify)
- [`ai_extract`](https://docs.databricks.com/aws/en/sql/language-manual/functions/ai_extract)
- [`ai_query`](https://docs.databricks.com/aws/en/sql/language-manual/functions/ai_query)
- [`ai_summarize`](https://docs.databricks.com/aws/en/sql/language-manual/functions/ai_summarize)
- [AI Functions pricing](https://www.databricks.com/product/pricing/ai-functions)

---

*This article was created with the help of AI.*
