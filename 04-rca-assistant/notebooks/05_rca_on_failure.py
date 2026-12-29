# Databricks notebook source
# MAGIC %md
# MAGIC # 05 RCA on failure
# MAGIC The last task of the workflow. It runs only when another task failed
# MAGIC (`run_if = AT_LEAST_ONE_FAILED`), investigates this run and saves the report to `rca_case`.

# COMMAND ----------

# MAGIC %pip install -q "openai>=1.50" "databricks-sdk>=0.40" "mlflow>=3.1"
# MAGIC %restart_python

# COMMAND ----------

# MAGIC %run ./_bootstrap

# COMMAND ----------

dbutils.widgets.text("model", "system.ai.gpt-oss-120b")
from databricks.sdk import WorkspaceClient
from rca_agent import RcaAgent, RcaTools, SparkSql

w = WorkspaceClient()
tools = RcaTools(w, SparkSql(spark), settings)
agent = RcaAgent(tools, w, model=dbutils.widgets.get("model"))

result = agent.investigate(int(job_run_id))
case_id = tools.save_rca(job_run_id, ", ".join(result["failed_tasks"]), result["category"], result["status"],
                         result["summary"], result["report_md"], agent.model, source="auto_on_failure")
print(f"Saved RCA case {case_id}\n")
print(result["report_md"])
