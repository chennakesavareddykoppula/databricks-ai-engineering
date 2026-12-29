"""Landing files -> bronze Delta table.

Bronze keeps the data as it arrived: every column as a string, plus audit columns that say
where each row came from. The source schema of every batch is saved to schema_snapshot, so a
schema change at the source is easy to prove later.
"""

import hashlib
import json
import os
from datetime import datetime, timezone

from pyspark.sql import functions as F

from .errors import NoSourceFilesError


def landing_path(settings, cfg: dict, load_date: str) -> str:
    return f"{settings.landing_root}/{cfg['landing_subdir']}/load_date={load_date}"


def list_source_files(path: str) -> list[str]:
    if not os.path.isdir(path):
        return []
    return sorted(f for f in os.listdir(path) if not f.startswith(("_", ".")))


def read_source(spark, cfg: dict, path: str):
    reader = spark.read.format(cfg["source_format"])
    if cfg["source_format"] == "csv":
        reader = reader.option("header", "true").option("inferSchema", "false")
    return reader.load(path)


def schema_fingerprint(columns: list[str]) -> str:
    return hashlib.sha256(",".join(sorted(columns)).encode()).hexdigest()[:16]


def ingest(spark, settings, cfg: dict, load_date: str, batch_id: str) -> dict:
    """Load one day of files for one pipeline into bronze. Returns metrics."""
    path = landing_path(settings, cfg, load_date)
    files = list_source_files(path)
    if not files:
        raise NoSourceFilesError(
            f"No source files found for pipeline '{cfg['pipeline_name']}' at {path} "
            f"(load_date={load_date}). Check the load_date parameter and whether the upstream "
            f"system delivered files."
        )

    raw = read_source(spark, cfg, path)
    source_columns = raw.columns
    bronze_df = (
        raw.withColumn("_source_file", F.col("_metadata.file_path"))
        .withColumn("_ingest_ts", F.current_timestamp())
        .withColumn("_batch_id", F.lit(str(batch_id)))
        .withColumn("_load_date", F.lit(load_date))
    )
    target = settings.bronze(cfg["bronze_table"])
    bronze_df.write.mode("append").option("mergeSchema", "true").saveAsTable(target)
    rows = spark.table(target).where(F.col("_batch_id") == str(batch_id)).count()

    _save_schema_snapshot(spark, settings, cfg["pipeline_name"], batch_id, source_columns)
    return {"rows_in": rows, "rows_out": rows, "files": len(files), "source_columns": source_columns}


def _save_schema_snapshot(spark, settings, pipeline_name: str, batch_id: str, columns: list[str]):
    spark.sql(
        f"""INSERT INTO {settings.meta('schema_snapshot')}
            VALUES (:p, 'landing', :b, CAST(:ts AS TIMESTAMP), :h, :c)""",
        args={
            "p": pipeline_name,
            "b": str(batch_id),
            "ts": datetime.now(timezone.utc).isoformat(),
            "h": schema_fingerprint(columns),
            "c": json.dumps(columns),
        },
    )
