# Databricks notebook source
# MAGIC %md
# MAGIC # 00 Setup
# MAGIC Creates the schemas, the landing volume and the metadata tables, saves the pipeline
# MAGIC configs, and writes healthy sample files for today. Safe to run again.

# COMMAND ----------

# MAGIC %run ./_bootstrap

# COMMAND ----------

import json
from framework import ddl, config, sample_data

for stmt in ddl.statements(settings):
    spark.sql(stmt)
print("Schemas, volume and metadata tables are ready.")

# COMMAND ----------

with open(os.path.join(SRC, "..", "config", "pipelines.json")) as f:
    pipelines = json.load(f)

for cfg in pipelines["pipelines"]:
    changed = config.upsert(spark, settings, cfg, changed_by="00_setup", reason="initial load")
    print(f"{cfg['pipeline_name']}: {'saved' if changed else 'unchanged'}")

spark.sql(f"DELETE FROM {settings.meta('pipeline_dependency')}")
spark.createDataFrame(ddl.DEPENDENCIES, "upstream string, downstream string, dependency_type string") \
    .write.mode("append").saveAsTable(settings.meta("pipeline_dependency"))

# COMMAND ----------

print(sample_data.write_landing(settings.landing_root, load_date, "healthy"))
display(spark.sql(f"SHOW TABLES IN {settings.meta_schema}"))
