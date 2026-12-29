# Databricks notebook source
# MAGIC %md
# MAGIC # 02 Silver transform
# MAGIC Casts, adds derived columns, checks data quality, deduplicates and merges one bronze
# MAGIC batch into silver. Parameters: `pipeline_name`, `job_run_id`, `task_key`.

# COMMAND ----------

# MAGIC %run ./_bootstrap

# COMMAND ----------

dbutils.widgets.text("pipeline_name", "customers")
pipeline_name = dbutils.widgets.get("pipeline_name")

from framework import config, silver
from framework.run_logger import RunLogger

params = {"pipeline_name": pipeline_name, "batch_id": job_run_id}
with RunLogger(spark, settings, job_run_id, task_key, pipeline_name, "silver", params) as log:
    cfg = config.load(spark, settings, pipeline_name)
    result = silver.transform(spark, settings, cfg, batch_id=job_run_id)
    log.metrics.update(result)

print(result)
