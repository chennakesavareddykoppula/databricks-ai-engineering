# Databricks notebook source
# MAGIC %md
# MAGIC # 01 Bronze ingest
# MAGIC Loads one day of landing files for one pipeline into its bronze table.
# MAGIC Parameters: `pipeline_name`, `load_date`, `job_run_id`, `task_key`.

# COMMAND ----------

# MAGIC %run ./_bootstrap

# COMMAND ----------

dbutils.widgets.text("pipeline_name", "customers")
pipeline_name = dbutils.widgets.get("pipeline_name")

from framework import config, bronze
from framework.run_logger import RunLogger

params = {"pipeline_name": pipeline_name, "load_date": load_date}
with RunLogger(spark, settings, job_run_id, task_key, pipeline_name, "bronze", params) as log:
    cfg = config.load(spark, settings, pipeline_name)
    result = bronze.ingest(spark, settings, cfg, load_date, batch_id=job_run_id)
    log.metrics.update(result)

print(result)
