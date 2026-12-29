# Databricks notebook source
# MAGIC %md
# MAGIC # 04 Inject a failure
# MAGIC Rewrites today's landing files so the next workflow run fails in a known way.
# MAGIC Pick `healthy` to go back to normal.
# MAGIC
# MAGIC | Scenario | What breaks | Where it fails |
# MAGIC |---|---|---|
# MAGIC | schema_change | source renames `email` to `email_address` | silver_customers |
# MAGIC | duplicate_keys | same `order_id` twice, different amounts | silver_orders (DQ rule) |
# MAGIC | missing_files | no files delivered today | bronze tasks |
# MAGIC | zero_quantity | an order with quantity 0 | silver_orders (divide by zero) |

# COMMAND ----------

# MAGIC %run ./_bootstrap

# COMMAND ----------

from framework import sample_data

dbutils.widgets.dropdown("scenario", "schema_change", sample_data.SCENARIOS)
scenario = dbutils.widgets.get("scenario")
print(sample_data.write_landing(settings.landing_root, load_date, scenario))
