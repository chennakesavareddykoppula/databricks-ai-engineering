# Databricks notebook source
# MAGIC %md
# MAGIC Shared setup for every notebook: makes `src/` importable and reads the common parameters.
# MAGIC Run it with `%run ./_bootstrap`.

# COMMAND ----------

import os
import sys
from datetime import datetime, timezone

SRC = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if SRC not in sys.path:
    sys.path.insert(0, SRC)

dbutils.widgets.text("catalog", "workspace")
dbutils.widgets.text("load_date", "today")
dbutils.widgets.text("job_run_id", "manual")
dbutils.widgets.text("task_key", "manual")

from framework import Settings

settings = Settings(catalog=dbutils.widgets.get("catalog"))
_ld = dbutils.widgets.get("load_date").strip()
load_date = datetime.now(timezone.utc).strftime("%Y-%m-%d") if _ld in ("", "today") else _ld
job_run_id = dbutils.widgets.get("job_run_id")
task_key = dbutils.widgets.get("task_key")
print(f"catalog={settings.catalog} load_date={load_date} job_run_id={job_run_id} task_key={task_key}")
