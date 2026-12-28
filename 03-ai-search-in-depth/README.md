# Find the right chunk: chunking, filters and hybrid search on Databricks

![Cover: a question about tyre pressure and three similar answers, one of them highlighted](images/cover.png)

Your search finds the right topic and still gives the wrong answer. The customer has an AB-300, but the first result is the tyre pressure of the AB-200. Nothing crashed, and the text looks correct.

This is a common problem in RAG, where a language model answers from documents that a search finds first. If the search returns the wrong piece of text, the best model cannot save the answer.

In this post we use **Databricks AI Search** (formerly Vector Search) and look at three decisions that shape every result:

1. **Chunking:** where do we cut the documents?
2. **Filters:** which pieces may take part in the search?
3. **Search type:** do we compare meaning, words, or both?

We change one at a time and count what gets better. You need basic Python. You do not need the earlier parts.

This is part 3 of a series about AI engineering on Databricks. [Part 1](../01-rag-pipeline) built a complete RAG pipeline, and [part 2](../02-ai-functions-sql) used AI Functions in SQL.

> **About the examples.** The documents were written for this post. They belong to Aurora Bikes, a fictional e-bike company.
>
> The screenshots come from a Databricks free trial workspace on AWS with serverless compute, in December 2026. Your results may differ.

The complete [notebook](notebooks/ai_search_in_depth.ipynb) is in this folder. It creates its own sample data, so there is nothing to upload.

![Diagram: documents are cut into chunks, a filter limits them, meaning and word search run, and the lists are merged](images/flow.png)

## 1. Before you start: the cost

You need a workspace with Unity Catalog, serverless compute and AI Search.

An **endpoint** is the compute that answers searches. An **index** is the searchable copy of your table. The endpoint is billed by the hour while it holds an index, **even when nobody searches**. The [list price](https://www.databricks.com/product/pricing/ai-search) for a Standard endpoint in US East is USD 0.28 per unit per hour, and one unit is the minimum. Left alone, that is about USD 200 in a month.

So delete the index and the endpoint when you finish. The last section of the notebook does it for you.

## 2. Documents with traps

We use six small documents: two user manuals, an old edition of one manual, an error code guide, a spare parts list and the warranty rules. They contain traps that real collections have too:

- The manuals of the AB-200 and the AB-300 have the same sections with **different numbers**.
- The AB-200 manual exists in a **2024 and a 2026 edition**.
- Error codes such as E11 and E12 **look almost the same**.

## 3. Decision one: where to cut

A search index stores small pieces of text, called chunks. We cut the same documents in three ways:

![Diagram: fixed cuts through words, overlap repeats the edge, section keeps each topic whole](images/chunking.png)

| Strategy | Rule |
|---|---|
| `fixed` | A new chunk every 300 characters |
| `overlap` | The same size, but each chunk repeats the last 60 characters of the one before |
| `section` | One chunk per heading, with the document title in front |

Read your chunks before you index them. This is one `fixed` cut, at the advice about winter storage:

> ...charge the battery to about 60 percent, take it off the bike and ke

> ep it in a dry place. An empty battery that is left alone for months...

The advice is now in two halves. The second one does not say which bike it is about, or even that the topic is storage.

The section version needs only a few lines, because our documents mark headings with `##`:

```python
def by_section(text, title):
    parts = [p.strip() for p in re.split(r"(?m)^## ", text) if p.strip()]
    return [f"{title}\n{p}" for p in parts]
```

The title matters. "The correct pressure is 3.5 to 4.5 bar" is useless without the name of the bike.

## 4. Create one index for all three versions

You might expect to need three indexes. One is enough: we put the strategy into a column and pick it with a filter. Creating the endpoint and loading the index took 19 minutes in my run, for only 61 chunks, so this saves time and money.

```python
index = client.create_delta_sync_index(
    endpoint_name=ENDPOINT,
    index_name=INDEX,
    source_table_name=TABLE,
    pipeline_type="TRIGGERED",      # updates when we ask
    primary_key="chunk_id",
    embedding_source_column="text",
    embedding_model_endpoint_name="databricks-gte-large-en",
)
```

The table also has the columns `strategy`, `title`, `model` and `edition`. This information about a chunk is called **metadata**. Plan it early, because you can filter only on columns that are in the index.

## 5. Decision two: what may be searched

A customer asks, "What is the right tyre pressure?" The question does not name the bike:

![Three results about tyre pressure without a filter: AB-200 from 2024, AB-200 from 2026, then AB-300](images/databricks-no-filter.png)

All three chunks are about tyre pressure, so the search did its job. But they contain three different numbers, and the first one comes from the old edition of the wrong manual. The AB-300 is last.

The search cannot know which bike the customer has. Your app often does, for example from the customer's account. Pass it as a filter:

```python
index.similarity_search(
    query_text="What is the right tyre pressure?",
    columns=["title", "edition", "model", "text"],
    num_results=3,
    filters={"model": ["AB-300", "all"], "edition >=": 2026},
)
```

![With the filter, the AB-300 tyre pressure is first, followed by two spare parts with lower scores](images/databricks-filter.png)

Now the right chunk is first. The other two are only fillers: a filter removes wrong chunks, but the search still returns three results if it can find them. The score shows the difference, 0.64 against 0.48.

The most useful filters on a Standard endpoint:

| Filter | Meaning |
|---|---|
| `{"model": "AB-300"}` | Equal |
| `{"model": ["AB-300", "all"]}` | One of these values |
| `{"model NOT": "AB-200"}` | Not equal |
| `{"edition >=": 2026}` | Compare numbers |

Two things to know:

- **Storage Optimized endpoints use a string**, like a SQL `WHERE`: `"model = 'AB-300' AND edition >= 2026"`.
- **A filter is not a permission.** Everybody who may query the index can leave the filter out.

## 6. Decision three: meaning, words, or both

| `query_type` | Compares | Good at |
|---|---|---|
| `ANN` (default) | Meaning | Questions in the user's own words |
| `FULL_TEXT` (Beta) | Words | Codes and names |
| `HYBRID` | Both, then merges the two lists | A mix of both |

A code such as E12 has little meaning to compare, so word search should help. `FULL_TEXT` worked in this trial workspace, but yours may need the preview turned on. Here is "My bike shows E12" with both types:

![ANN results: E07 first, E03 second, and the correct E12 third with a score of 0.5841](images/databricks-e12-ann.png)

![Hybrid results: the correct E12 first with a score of 0.9841, then E07 and an unrelated chunk about maximum load](images/databricks-e12-hybrid.png)

`ANN` (first picture) puts E07 and E03 above E12. To a model that compares meaning, all error codes look alike. `HYBRID` (second picture) also looks for the word E12 and puts it first.

Look at the scores too. The third hybrid result is about maximum load and has nothing to do with the question, but its score is 0.95. The correct ANN result has only 0.58.

The two types use different score scales. **Never compare a hybrid score with an ANN score**, and do not reuse a score limit from one type for the other. Hybrid search also needs more resources than ANN, and it returns at most 200 results.

## 7. Measure it

Examples can be lucky, so we use 12 test questions of three kinds: four in the customer's own words, four with a code, and four that depend on the bike. For each one we wrote down the document and the words that a useful chunk must contain. A question counts only if **one single chunk** has them all.

**Chunking.** Same search, same questions, only the cut changes:

![Chunking test: fixed 4 of 12 first and 9 in the top 3, overlap 5 and 10, section 7 and 12](images/databricks-test-chunking.png)

Each step helps. The overlap repairs some of the cut sentences. Cutting by section is best, and all 12 answers are in the top 3.

**Search type.** Chunks by section, no filter:

![Search type test: ANN 7 of 12 first and 12 in the top 3, HYBRID 9 and 10, FULL_TEXT 7 and 9](images/databricks-test-types.png)

This one surprised me. Hybrid is better for the **first** place, 9 against 7. But for the **top 3** it is worse, 10 against 12.

**Filters.** With the bike and the edition of the customer:

![Filter test: ANN 7 of 12 first, ANN with filter 8, HYBRID 9, HYBRID with filter 9. In the top 3: 12, 12, 10 and 11](images/databricks-test-filters.png)

The filter adds one question for ANN in first place and one for hybrid in the top 3. That is less than I expected, so let's see why.

A total hides the reason, so look at the questions one by one:

![Table of the 12 questions with yes or a dash for each of five settings](images/databricks-detail.png)

The table explains the totals:

- **Codes (5 to 8):** hybrid gets 4 of 4, ANN only 1 of 4.
- **"Is my toddler allowed to ride along?" (4):** ANN finds the section about carrying children, although the word "toddler" is not in it. Hybrid puts error E12 first. That chunk contains the word "ride", and the section about children does not.
- **Tyre pressure (9):** only the settings with a filter get it right.
- **"How much weight can the bike carry?" (12):** hybrid is right without the filter and wrong with it. The filter changes which chunks compete, so the merged order can change too.
- **"Which charger do I need?" (10):** no setting passes, but this is partly a mistake in my test. With the filter, ANN returns "Charger CH-42 for the AB-200" from the spare parts list. That is a correct answer. My test accepted only the manual.

I left the test as it was, because this happens in real projects too. **Read the misses before you change the search.** Sometimes the test is wrong.

So which type is better? It depends on what happens next. If your app shows only the first result, hybrid wins here. If a model reads the top three, as in most RAG apps, ANN had the answer every time.

Be careful with these numbers. I repeated the ANN and hybrid tests twice and got the same totals. But twelve questions on six short documents only show **how** to test. They do not prove which setting is best for your data. Also, the test asks for complete facts in one chunk, which is exactly what cutting by section is good at.

## 8. A simple order for your own project

1. **Write 10 to 20 test questions** with the words a good chunk must contain.
2. **Cut at headings** if your documents have them, and keep the title in each chunk. If not, start with a fixed size and an overlap.
3. **Add metadata** for everything that makes two similar documents different: product, version, country, date.
4. **Filter** on what your app already knows.
5. **Compare ANN and hybrid** with your test questions.
6. **Look at the misses**, not only at the total.

If the right chunk is in the list but not at the top, a [reranker](https://docs.databricks.com/aws/en/ai-search/query-ai-search) can sort the results again. It costs extra. It was not enabled in this trial workspace when I ran part 1, so I did not test it.

## 9. Clean up

Run the last section of the notebook. It deletes the index and the endpoint, and then checks that the endpoint is gone:

```
Endpoint still exists: False
```

## 10. Key takeaways

1. **Cut at headings and keep the title.** In this test, the right chunk came first 7 times instead of 4.
2. **Similar documents need a filter.** No search type can guess which bike the customer has.
3. **Hybrid is strong with codes and names**, but common words can pull in wrong chunks.
4. **Decide what you measure:** the first result, or the top results that a model will read.
5. **Never compare scores** between search types.
6. **Read the misses.** The search may be wrong, and so may the test.
7. **Delete the index and the endpoint** when you finish.

## References

- [Create AI Search endpoints and indexes](https://docs.databricks.com/aws/en/ai-search/create-ai-search)
- [Query an AI Search index](https://docs.databricks.com/aws/en/ai-search/query-ai-search)
- [Filtering guide](https://docs.databricks.com/aws/en/ai-search/filtering-guide)
- [Retrieval quality guide](https://docs.databricks.com/aws/en/ai-search/retrieval-quality)
- [Cost management guide](https://docs.databricks.com/aws/en/ai-search/cost-management)
- [AI Search pricing](https://www.databricks.com/product/pricing/ai-search)

## Next in the series

Part 4 evaluates a complete RAG pipeline with MLflow: not only what the search finds, but also what the model answers.

Which two documents in your company look almost the same but say different things? Tell me in the comments.

---

*This article was created with the help of AI.*
