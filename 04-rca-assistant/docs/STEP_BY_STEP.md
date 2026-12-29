# Build it yourself: an AI root cause assistant for Databricks workflows

This guide takes you from an empty Databricks Free Edition workspace to a working setup in about
30 minutes. You don't write any code: everything is in this repository. You will:

1. Load CSV files into bronze, silver and gold tables with a small PySpark framework.
2. Run it as a Lakeflow job.
3. Break the job on purpose.
4. Watch an AI agent explain why it broke and suggest the fix, both automatically and in a chat app.

![Architecture](images/architecture.png)

## How it works in one minute

- **Framework** (`src/framework`). Each pipeline is described in `config/pipelines.json`: its columns, keys, derived columns and data quality rules. The code reads that config; there's no per-table code.
  - Bronze loads the day's CSV files as text and adds audit columns.
  - Silver casts types, adds derived columns, checks data quality, removes duplicates and merges.
  - Gold aggregates.
- **Logging.** Every task writes one row to `rca_meta.run_log`, including the error and stack trace if it fails. Data quality results go to `rca_meta.dq_result`. The source columns of each batch go to `rca_meta.schema_snapshot`. This metadata is what makes the root cause easy to find.
- **Agent** (`src/rca_agent`). A Python agent with 9 read-only tools: the Jobs API (errors and traces), the metadata tables and the task code.
  - It first gathers evidence with plain code, then asks the model (`system.ai.gpt-oss-120b` through Unity Gateway) to explain it.
  - The answer always has the same parts: root cause (Confirmed, Probable or Hypothesis), evidence, the fix as a diff, prevention and validation.
  - It never changes code and never reruns jobs.
- **Two ways in:**
  - The job's last task, `rca_on_failure`, runs only when another task failed. It saves a report to `rca_meta.rca_case`.
  - A Streamlit Databricks App lets engineers ask questions in plain English.
- **MLflow tracing.** Every answer is recorded with its model calls and tool calls, so you can see how the agent reached it.

## What you need

- A Databricks Free Edition account. Sign up at <https://www.databricks.com/learn/free-edition>. It's free and needs no cloud account.
- Nothing installed on your laptop. Everything runs in the browser.

## Step 1. Bring the code into Databricks (Git folder)

1. In Databricks, click **Workspace** in the left sidebar, then open your user folder (**Users > your email**).
2. Click **Create > Git folder**.
3. For **Git repository URL**, paste `https://github.com/chennakesavareddykoppula/databricks-ai-engineering.git`. Leave the provider as **GitHub** and click **Create Git folder**. The repository is public, so no token is needed.
4. Until the code is merged to `main`, switch the folder to the `rca-assistant` branch: open the Git folder, click the branch name at the top, choose `rca-assistant`.

Everything for this project is in `databricks-ai-engineering/04-rca-assistant`.

> Prefer the command line? With the [Databricks CLI](https://docs.databricks.com/dev-tools/cli/) signed in:
>
> ```bash
> databricks repos create https://github.com/chennakesavareddykoppula/databricks-ai-engineering.git gitHub \
>   --path /Workspace/Users/<your-email>/databricks-ai-engineering
> databricks repos update /Workspace/Users/<your-email>/databricks-ai-engineering --branch rca-assistant
> ```

## Step 2. Create the tables, the volume and sample data

1. Open `04-rca-assistant/notebooks/00_setup`.
2. At the top right, pick **Serverless** compute, then click **Run all**.

It creates:

| Object | What it is |
|---|---|
| `workspace.rca_bronze`, `rca_silver`, `rca_gold` | Schemas for the data |
| `workspace.rca_meta.landing` | A volume where the daily CSV files land |
| `rca_meta.pipeline_config`, `config_history` | The pipeline configs, and every change to them |
| `rca_meta.pipeline_dependency` | Which task feeds which |
| `rca_meta.run_log`, `dq_result`, `schema_snapshot` | What each run did |
| `rca_meta.rca_case` | The AI's RCA reports |

It also writes today's sample files: 40 customers and 120 orders. It's safe to run again.

![Catalog after setup](images/03-catalog-tables.png)

## Step 3. Create the job and the app

1. Open `04-rca-assistant/notebooks/07_deploy` and click **Run all** on Serverless. It takes about 5 minutes, mostly waiting for the app.
2. It does the following:
   - Creates the Lakeflow job `rca_demo_customer_orders` with 6 tasks. The last one, `rca_on_failure`, is set to **Run if: At least one failed**.
   - Creates the Databricks App `rca-assistant` and connects it to your SQL warehouse and the job.
   - Gives the app's service principal only what it needs: read access to the schemas, write access to `rca_case` only, use of the model, and read access to the code folder.
   - Creates the MLflow experiment `/Shared/rca-assistant-traces`.
   - Deploys the app from this folder (`app.yaml` and `app/app.py`).

The model comes from **Unity Gateway** (`system.ai.gpt-oss-120b`), which Free Edition includes. To use another model, change `RCA_MODEL` in `app.yaml`, or pick one in the app's sidebar.

## Step 4. Run the job once, healthy

1. Go to **Jobs & Pipelines > rca_demo_customer_orders** and click **Run now**.
2. All five data tasks should turn green. `rca_on_failure` is skipped because nothing failed.

This first successful run matters: the agent compares later failures against it.

## Step 5. Break it on purpose

1. Open `04-rca-assistant/notebooks/04_inject_failure`.
2. Pick a **scenario** in the widget at the top, then click **Run all**. It rewrites today's landing files.
3. Run the job again (**Run now**).

| Scenario | What breaks | What you should see |
|---|---|---|
| `duplicate_keys` | The same `order_id` arrives twice with different amounts | `silver_orders` fails: data quality rule `order_id_unique` |
| `zero_quantity` | An order with quantity 0 | `silver_orders` fails: `DIVIDE_BY_ZERO` in `unit_price = amount / quantity` |
| `missing_files` | No files arrive today | Both bronze tasks fail: no source files |
| `schema_change` | The source renames `email` to `email_address` | A schema change recorded in `schema_snapshot` |

`duplicate_keys` and `zero_quantity` were run end to end on Free Edition while writing this guide.

![The job with a failed task and the automatic RCA task](images/05-workflow-run-failed.png)

Click the red task to see the real error. The framework raises a clear error with the rule name and example keys:

![Failed task error](images/06-failed-task-error.png)

## Step 6. Read the automatic RCA

Because a task failed, `rca_on_failure` ran the agent and saved a report. Open the
`rca_on_failure` task output to read it, or query it in the SQL editor:

```sql
SELECT created_ts, failed_tasks, root_cause_category, status, summary
FROM workspace.rca_meta.rca_case
ORDER BY created_ts DESC;
```

For `duplicate_keys`, the agent reports **Confirmed / data_quality**: `order_id_unique` found 4 duplicate `order_id` values (examples 1011 and 1026). It then suggests how to fix and prevent it.

## Step 7. Ask questions in the app

1. Go to **Compute > Apps > rca-assistant** and open the app URL. Click **Authorize** the first time.
2. The **Ask** tab has suggested questions such as "Why did the latest run fail?", or you can type your own.
3. The **Runs** tab lists recent runs and has a **Run RCA** button for any failed run.
4. **RCA history** shows every saved report.

![Runs](images/08-app-runs.jpg)

![The agent's answer with a suggested diff](images/09-app-chat-answer.jpg)

![RCA history](images/11-app-rca-history.jpg)

## Step 8. See how the agent got there (MLflow traces)

Go to **Experiments > rca-assistant-traces > Traces**. Each answer is a trace. It shows every model call, every tool the agent used, the inputs, the outputs and the time each step took.

![MLflow trace of an RCA](images/10-mlflow-trace.png)

## Step 9. Reset

Run `04_inject_failure` with `healthy`, then run the job again. You should get a green run.

## Add your own pipeline

1. Add an entry to `config/pipelines.json`. Give it the column types, `primary_keys`, `order_by`, any `derived_columns`, and its `dq_rules`. Rule types are `not_null`, `unique` and `expression`, each with action `fail` or `warn`.
2. Drop CSV files into `/Volumes/workspace/rca_meta/landing/<landing_subdir>/load_date=YYYY-MM-DD/`.
3. Add its bronze and silver tasks to the `tasks` list in `notebooks/07_deploy`, and add its dependencies to `DEPENDENCIES` in `src/framework/ddl.py`.
4. Run `00_setup` and `07_deploy` again.

The agent needs no change: it reads the new config, run log and code through the same tools.

## Run the unit tests on your laptop

```bash
git clone https://github.com/chennakesavareddykoppula/databricks-ai-engineering.git
cd databricks-ai-engineering/04-rca-assistant
pip install pytest
pytest tests
```

The tests check the configs, the sample-data scenarios, error grouping and report parsing. None of them needs Spark.

## Troubleshooting

| Problem | Fix |
|---|---|
| The app page doesn't load | Free Edition stops apps after 24 hours. Go to **Compute > Apps > rca-assistant > Start**, or rerun `07_deploy` |
| `PERMISSION_DENIED` when the app calls the model | Give the app's service principal `EXECUTE` on `system.ai.gpt-oss-120b`, and `USE CATALOG` and `USE SCHEMA` on `system` and `system.ai`. `07_deploy` tries to do this |
| `NoSourceFilesError` in bronze | There are no files for today. Run `04_inject_failure` with `healthy` |
| Compute stops for the rest of the day | You hit Free Edition's daily quota. Try again tomorrow |
| The agent answer is cut off or vague | Pick another model in the app sidebar, or ask a narrower question such as "Compare run X with the last successful run" |

## Safety by design

- The agent's tools only read. It can't edit code, change tables (other than saving its own report) or rerun jobs.
- Fixes are suggestions in a diff for a person to review.
- Text from errors and files is treated as data, not instructions to the model.
- The app runs as its own service principal, with the narrow permissions listed in Step 3.

## Ideas borrowed from open-source RCA agents

- [HolmesGPT](https://github.com/HolmesGPT/holmesgpt) (Apache 2.0): narrow, typed, read-only tools with trimmed output.
- [rca-agent](https://github.com/soul-bits/rca-agent): collect evidence with code first, then let the model reason. Only the idea is used; the repository has no license.
- [OpsHarness](https://github.com/bytedance/OpsHarness) (MIT): test the agent against known failures. The scenarios in Step 5 are that test set.
