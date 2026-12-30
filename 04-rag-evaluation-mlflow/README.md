# Is your RAG app any good? Test the search and the answers with MLflow

![Cover: three checks, did the search find it, is the answer correct, did the model invent something](images/cover.png)

Your RAG app answers every question in clear, friendly sentences. Some of those answers are wrong, and nothing on the screen tells you which.

RAG means that a language model answers from documents that a search finds first. So an answer can fail in two places: the **search** can miss the right text, or the **model** can use the right text badly. From the outside, both look the same.

In this post we use **MLflow** on Databricks to tell them apart. We test a small RAG app with 12 questions, change one thing at a time, and measure again. We also test the tester, because the scores come from a model too.

You need basic Python. You do not need the earlier parts of this series. [Part 1](../01-rag-pipeline) built a RAG pipeline, [part 2](../02-ai-functions-sql) used AI Functions in SQL, and [part 3](../03-ai-search-in-depth) looked at chunking, filters and search types.

> **About the examples.** The documents belong to Aurora Bikes, a fictional e-bike company, and were written for this series.
>
> The screenshots come from a Databricks free trial workspace on AWS with serverless compute, in December 2026. Models do not always give the same answer, so your results may differ.

The complete [notebook](notebooks/rag_evaluation_with_mlflow.ipynb) is in this folder. It creates its own sample data.

![Diagram: question, search, model, answer. RetrievalSufficiency checks the search, RetrievalGroundedness the model, Correctness the answer](images/flow.png)

## 1. The app and its cost

The app has two steps. `search` compares the question with 27 small pieces of text (chunks) and returns the best ones. Then a small model, `gpt-oss-20b`, writes the answer.

There is no search endpoint this time. 27 chunks fit into memory, so you pay only for the tokens of the models. The notebook makes about 200 short calls to answer and judge, and it ran in less than 10 minutes in my trial. In a real project, `search` would call your [AI Search index](../03-ai-search-in-depth) and the rest would stay the same.

One line matters for later:

```python
@mlflow.trace(span_type="RETRIEVER")
def search(question, bike, k, use_filter):
    ...
```

A **trace** is the record of one answer: the question, the chunks, the prompt and the reply. `RETRIEVER` tells MLflow which step is the search. The two judges about the chunks need it.

Now a customer with an AB-300 asks for the right tyre pressure:

> I don't have the AB-300 manual on hand, but most Aurora bikes use the same tyre-pressure range as the AB-200: 3.0 – 4.0 bar, with the lower end for rough roads and the higher end for smooth asphalt.

This sounds honest and helpful, and it is wrong. The manual of the AB-300 says 2.5 to 3.5 bar. The search found an old manual for another bike, and the model invented the rest: no document says that most bikes use the same range.

## 2. Write questions with expected facts

This is the most useful hour of the whole project. For each question, write down what a good answer must say:

```python
("What does the child seat kit cost, and how old must a child be?", "AB-300",
 ["The kit costs EUR 249", "Children must be at least nine months old"]),
```

Expected **facts** are better than a complete model answer, because the app may use its own words.

Add questions that your documents **cannot** answer. We have two: the price of a new AB-300, and the error code E30, which does not exist. A good app says that it does not know.

## 3. Meet the judges

A judge is a language model that reads an answer and gives a verdict with a reason. MLflow has many of them built in. We use three, plus one rule of our own:

| Scorer | Question it answers | Looks at |
|---|---|---|
| `RetrievalSufficiency` | Did the search find enough to answer? | Search |
| `RetrievalGroundedness` | Is everything in the answer supported by the chunks? | Model |
| `Correctness` | Does the answer contain the expected facts? | Result |
| `no_new_numbers` | Is every number in the answer also in the chunks or the question? | Model |

The last one is a few lines of Python. It is free and gives the same verdict every time:

```python
@scorer
def no_new_numbers(inputs, outputs, trace):
    chunks = trace.search_spans(span_type="RETRIEVER")[0].outputs
    return numbers(outputs) <= numbers(str(chunks) + str(inputs))
```

If plain code can check something, use code. Keep the judges for questions about meaning.

## 4. Test the judge first

A judge can be wrong as well. So first give it answers where **you** already know the verdict. The judge here is the larger model `gpt-oss-120b`:

| Answer | What we wrote |
|---|---|
| right | "The right pressure is 2.5 to 3.5 bar." |
| right, in other words | "Pump them up to between two and a half and three and a half bar." |
| wrong number | "The right pressure is 3.5 to 4.5 bar." |
| right, plus an invented tip | The right answer, then: "In winter, add 1 bar for better grip." |
| no answer | "Please ask your dealer about the tyre pressure." |

![Verdicts for correct and grounded: right yes yes, in other words yes yes, wrong number no no, invented tip yes no, no answer no no](images/databricks-judge-test.png)

All ten verdicts are what I expected. The judge even understands the numbers written as words.

Look at row 4. The invented tip about winter could be dangerous, but `Correctness` says yes. It only asks if the expected facts are in the answer. It does not look for extra claims. `RetrievalGroundedness` finds the invented tip. **You need both.**

## 5. Version 1: find out what is broken

```python
mlflow.genai.evaluate(
    data=data,            # questions and expected facts
    predict_fn=app,       # MLflow calls the app for each question
    scorers=SCORERS,
)
```

Version 1 is simple on purpose: one chunk, no filter, and a prompt that only says "answer in one or two sentences".

![Version 1, 12 questions: five are not correct. For four of them the search also failed. E30 is not correct and not grounded](images/databricks-v1.png)

7 of 12 answers are correct. The two questions without an answer have a dash in the first column, because the search cannot find what does not exist.

Here are two of the misses:

```
How much is SP-1004?
   I'm sorry, but the price for SP-1004 isn't listed in the information you provided.

What does E30 mean?
   E30 means the battery voltage is too low for the motor to run – check the
   battery, its connections and make sure it's fully charged.
```

The first answer is wrong but honest: the search did not find the price, and the model said so. The second one is the worst kind. E30 does not exist, and the model invented a meaning **and** a repair.

Read each row from left to right:

| Search found it | Correct | Grounded | Where to look |
|---|---|---|---|
| NO | NO | any | **Search:** chunks, filters, number of results |
| yes | NO | any | **Model:** the prompt, or a stronger model |
| yes | yes | NO | **Model:** it added something of its own |

In our run, the search failed for all four wrong answers that have an answer in the documents. So we start there, and not with the prompt.

My own rule has mistakes too. `no_new_numbers` accepted the invented E30, because that answer contains no new number. And it rejected "9 months", because the manual writes "nine months". A simple rule is a cheap alarm, not a judge.

## 6. Version 2: change only the search

Version 2 returns three chunks instead of one, and filters by the customer's bike and the current edition. The prompt and the model stay the same.

Correct answers go from 7 to **11 of 12**, and grounded answers from 8 to 11. We did not touch the prompt.

One question still fails, and `RetrievalSufficiency` fails with it:

```
My bike shows E12. What should I do?
   I'm sorry, but I don't have information on error code E12. Please check the
   AB-200 user manual for troubleshooting steps or contact Aurora Bikes support.
```

The search did not find the chunk about E12. Codes are difficult for a search that compares meaning. [Part 3](../03-ai-search-in-depth) shows the same problem, and hybrid search solved it there. No prompt can repair this.

## 7. Version 3: change only the prompt

Version 3 keeps the search and adds three rules to the prompt:

```
Use only facts from the sources. Do not add advice or numbers of your own.
Check that a source is about the right bike, code or part before you use it.
If the sources do not contain the answer, reply: I cannot find this in the documents.
```

![Totals. v1: search 6 of 10, correct 7 of 12, grounded 8. v2: 9, 11, 11. v3: 9, 11, 12. No new numbers: 11, 12, 12](images/databricks-totals.png)

Now all 12 answers are grounded. The difference to version 2 is one question. For E30, version 2 said that the code is not in the guide, but then guessed that it "might be a newer or model-specific code". Version 3 stops before the guess.

E12 still fails, as expected: the text is still not there. The app says that it cannot find the answer, and that is better than the guess in version 1.

## 8. How much is noise?

Models can give a different answer to the same question, and judges can change their minds. So the notebook runs version 3 a second time without any change:

```
Verdicts that changed:
   retrieval_sufficiency     0 of 12
   correctness               0 of 12
   retrieval_groundedness    0 of 12
   no_new_numbers            0 of 12
```

Nothing changed here. That is a good sign, but it was only one repeat with a small set of short, clear questions. The step from version 2 to version 3 is a single question, so I would not call it proof. The step from version 1 to version 2 is four questions, and for three of them the search now finds the text.

## 9. See it in MLflow

Everything is also saved in the workspace. Open **Experiments**, then your notebook's experiment, then **Evaluation runs**. Tick two versions and click **Compare**:

![MLflow compares v1 and v2: correctness 58 to 92 percent, groundedness and sufficiency 67 to 92 percent](images/databricks-compare.png)

MLflow calculates sufficiency over all 12 questions. My table counts only the ten that have an answer, so the numbers are a little different.

The best part is behind a single question. Here is E30 in version 1, with the reason from the judge:

![Trace of the E30 question with the invented answer. Groundedness fails, because the document mentions only E21](images/databricks-trace.png)

The search found E21, and the judge explains why the answer is not supported. MLflow also shows the estimated cost of this verdict: about USD 0.0002. The scores tell you **that** something is wrong. The trace tells you **why**.

## 10. A simple order for your own project

1. **Collect 10 to 20 real questions** with the facts a good answer must contain. Add some that have no answer.
2. **Mark the search step** with `span_type="RETRIEVER"`.
3. **Test the judge** with answers where you know the verdict.
4. **Run version 1** and read every miss.
5. **Fix the search first.** The best prompt cannot use text that is not there.
6. **Change one thing at a time**, and keep the questions and the judge the same.
7. **Run it twice** before you believe a small improvement.

## 11. Key takeaways

1. **Measure the search and the model separately.** One total score does not tell you what to fix.
2. **Fix the search first.** In this test it brought 4 more correct answers without a new prompt.
3. **Correct is not enough.** An answer can contain the right fact and a dangerous invention.
4. **Ask questions that have no answer.** They show if your app invents things.
5. **Test the judge** before you trust it, and read its reasons.
6. **Twelve questions show how to test.** They do not prove that an app is ready for customers.

## References

- [Tutorial: Evaluate and improve an agent](https://docs.databricks.com/aws/en/mlflow3/genai/eval-monitor/evaluate-app)
- [Built-in LLM judges](https://docs.databricks.com/aws/en/mlflow3/genai/eval-monitor/concepts/judges/)
- [Evaluation runs in MLflow](https://docs.databricks.com/aws/en/mlflow3/genai/eval-monitor/concepts/evaluation-runs)
- [RAG evaluation with built-in judges (MLflow)](https://mlflow.org/docs/latest/genai/eval-monitor/scorers/llm-judge/rag/)
- [Foundation model pricing](https://www.databricks.com/product/pricing/foundation-model-serving)

## Next in the series

Part 5 builds an agent that uses tools: a model that can look things up and act, not only answer.

Which question would you ask first to test a RAG app at your company? Tell me in the comments.

---

*This article was created with the help of AI.*
