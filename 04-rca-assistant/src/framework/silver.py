"""Bronze batch -> silver Delta table.

Steps: pick this batch from bronze, cast to the configured types, add derived columns,
check data quality, keep the latest row per key, then MERGE into silver.
"""

from pyspark.sql import Window
from pyspark.sql import functions as F

from . import dq


def conform(df, cfg: dict):
    """Select and cast the configured columns. A missing source column fails here, by name."""
    cols = [F.col(name).cast(dtype).alias(name) for name, dtype in cfg["columns"].items()]
    out = df.select(*cols, "_batch_id", "_ingest_ts")
    for name, expression in cfg.get("derived_columns", {}).items():
        out = out.withColumn(name, F.expr(expression))
    return out


def deduplicate(df, cfg: dict):
    window = Window.partitionBy(*cfg["primary_keys"]).orderBy(F.col(cfg["order_by"]).desc_nulls_last())
    return df.withColumn("_rn", F.row_number().over(window)).where("_rn = 1").drop("_rn")


def merge_into(spark, df, target: str, keys: list[str]):
    if not spark.catalog.tableExists(target):
        df.limit(0).write.saveAsTable(target)
    df.createOrReplaceTempView("_silver_batch")
    on = " AND ".join(f"t.{k} = s.{k}" for k in keys)
    spark.sql(
        f"MERGE INTO {target} t USING _silver_batch s ON {on} "
        f"WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *"
    )


def transform(spark, settings, cfg: dict, batch_id: str) -> dict:
    bronze = spark.table(settings.bronze(cfg["bronze_table"])).where(F.col("_batch_id") == str(batch_id))
    rows_in = bronze.count()
    if rows_in == 0:
        raise ValueError(
            f"Bronze table {settings.bronze(cfg['bronze_table'])} has no rows for batch {batch_id}. "
            f"The bronze task for '{cfg['pipeline_name']}' probably did not run or loaded nothing."
        )

    conformed = conform(bronze, cfg)
    dq.run_rules(spark, settings, conformed, cfg, batch_id)
    latest = deduplicate(conformed, cfg)
    # Force evaluation of derived columns before the merge so errors point at this step.
    rows_out = latest.count()
    merge_into(spark, latest, settings.silver(cfg["silver_table"]), cfg["primary_keys"])
    return {"rows_in": rows_in, "rows_out": rows_out, "rows_rejected": rows_in - rows_out}
