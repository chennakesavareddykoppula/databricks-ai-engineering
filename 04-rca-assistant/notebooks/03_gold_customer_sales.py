# Databricks notebook source
# MAGIC %md
# MAGIC # 03 Gold: customer sales
# MAGIC Joins silver customers and orders into one row per customer.

# COMMAND ----------

# MAGIC %run ./_bootstrap

# COMMAND ----------

from framework import gold
from framework.run_logger import RunLogger

with RunLogger(spark, settings, job_run_id, task_key, "customer_sales", "gold") as log:
    result = gold.build_customer_sales(spark, settings)
    log.metrics.update(result)

print(result)
