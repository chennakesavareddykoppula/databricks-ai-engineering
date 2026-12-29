# Why did my pipeline fail? An RCA assistant for Databricks workflows

A small metadata-driven PySpark framework (landing files to bronze, silver and gold) and an AI
assistant that explains why a run failed. It reads the real run, its errors, the code and the
framework's metadata, then suggests a fix. Built and tested on Databricks Free Edition with
serverless compute.

## What is in this folder

| Path | What it does |
|---|---|
| `config/pipelines.json` | One entry per pipeline: columns and types, keys, derived columns, data quality rules |
| `src/framework/` | The framework: `bronze.py`, `silver.py`, `dq.py`, `gold.py`, `run_logger.py`, `config.py`, `ddl.py` |
| `src/rca_agent/` | The agent: read-only tools over the Jobs API and metadata tables, a tool-calling loop, MLflow tracing |
| `sql/`, `genie/` | Unity Catalog RCA functions and the Genie space definition |
| `notebooks/` | Setup, the task notebooks the workflow runs, failure injection, the agent, and deployment |
| `app/app.py` + `app.yaml` | Streamlit Databricks App to ask questions, run an RCA and browse past reports |
| `tests/` | Unit tests that run without Spark (`pytest tests`) |

## How it works

1. **Bronze** loads one day of CSV files from a Unity Catalog volume as strings, adds audit
   columns and saves the source columns of every batch to `schema_snapshot`.
2. **Silver** casts the configured columns, adds derived columns, runs data quality rules
   (`dq_result`), keeps the latest row per key and merges into the silver table.
3. **Gold** builds sales per customer.
4. Every task writes a row to `run_log`, with the error and stack trace when it fails.
5. If any task fails, the last task `rca_on_failure` runs the agent and saves a report to `rca_case`.
6. In the app, engineers ask questions. The agent calls tools, compares the failed run with the
   last successful one, reads the code and answers with a root cause, evidence and a fix.

The model is called through Unity Gateway (`system.ai.gpt-oss-120b` by default; Llama 4
Maverick and Qwen3.5 can be picked in the app).

## Databricks services it uses

| Service | What it does here |
|---|---|
| Lakeflow Jobs (serverless) | Runs bronze, silver, gold, and `rca_on_failure` only when a task fails |
| Unity Catalog | Data tables, metadata tables, and 4 RCA SQL functions in `sql/rca_functions.sql`: `latest_failure()`, `compare_with_last_success(run_id)`, `schema_changes(pipeline)`, `downstream_of(node)` |
| Genie space "Pipeline RCA" | Built-in Databricks chat over the metadata tables and functions (`genie/build_space.py`). Also shown in the app's Ask Genie tab |
| Unity Gateway | Hosts the model the agent calls (`system.ai.gpt-oss-120b`) |
| MLflow tracing | Every agent answer is a trace (model and tool calls) in `/Shared/rca-assistant-traces` |
| Databricks Apps | The Streamlit app |

Genie answers "what failed, what changed, how often" questions with SQL. The agent goes further: it
reads the Jobs API errors and the code, and suggests a fix as a diff.

## Run it

1. In your workspace, create a Git folder from this repository.
2. Run `notebooks/00_setup` (schemas, volume, metadata tables, configs, sample files).
3. Run `notebooks/07_deploy` (creates the workflow and the app, and grants the app access).
4. Run `notebooks/08_genie_space` (RCA functions, the Genie space, the MLflow experiment, app access).
5. Run the workflow once so there is a successful run to compare with.
6. Run `notebooks/04_inject_failure` with a scenario, run the workflow again, and ask the app why it failed.

| Scenario | What breaks | Expected root cause |
|---|---|---|
| `schema_change` | The source renames `email` to `email_address` | Source schema change, silver_customers fails |
| `duplicate_keys` | The same `order_id` arrives twice with different amounts | Data quality rule `order_id_unique` fails in silver_orders |
| `missing_files` | No files for today | Missing source data, bronze tasks fail |
| `zero_quantity` | An order with quantity 0 | `unit_price = amount / quantity` divides by zero in silver_orders |

## Ideas borrowed from open-source RCA agents

- [HolmesGPT](https://github.com/HolmesGPT/holmesgpt) (Apache 2.0): narrow, typed tools with trimmed output, read-only by default.
- [rca-agent](https://github.com/soul-bits/rca-agent): collect evidence with plain code first, then let the model reason. Only the design is used; the repository has no license, so no code was copied.
- [OpsHarness](https://github.com/bytedance/OpsHarness) (MIT): score the agent on known failures before changing it. The failure scenarios above are that test set.

All names and data are invented.
