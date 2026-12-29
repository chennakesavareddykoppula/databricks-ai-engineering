# Databricks notebook source
# MAGIC %md
# MAGIC # 06 Ask the agent
# MAGIC Try the agent from a notebook before using the app.

# COMMAND ----------

# MAGIC %pip install -q "openai>=1.50" "databricks-sdk>=0.40"
# MAGIC %restart_python

# COMMAND ----------

# MAGIC %run ./_bootstrap

# COMMAND ----------

dbutils.widgets.text("model", "system.ai.gpt-oss-120b")
dbutils.widgets.text("question", "Why did the latest run of the workflow fail? Suggest the fix.")
from databricks.sdk import WorkspaceClient
from rca_agent import RcaAgent, RcaTools, SparkSql

w = WorkspaceClient()
agent = RcaAgent(RcaTools(w, SparkSql(spark), settings), w, model=dbutils.widgets.get("model"))
answer = agent.chat([{"role": "user", "content": dbutils.widgets.get("question")}])
print("Tools used:", [t["tool"] for t in agent.trace], "\n")
displayHTML(f"<pre style='white-space:pre-wrap'>{answer}</pre>")
