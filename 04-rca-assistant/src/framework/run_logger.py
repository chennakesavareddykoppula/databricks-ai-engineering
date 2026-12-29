"""Record every task run in the run_log table, including the error when it fails.

Usage in a notebook:

    with RunLogger(spark, settings, job_run_id, task_key, "orders", "silver") as log:
        log.metrics["rows_in"] = 100
        ...  # any exception is logged and then re-raised, so the job still fails
"""

import traceback
from datetime import datetime, timezone

from pyspark.sql import Row


class RunLogger:
    def __init__(self, spark, settings, job_run_id: str, task_key: str, pipeline_name: str,
                 layer: str, parameters: dict | None = None):
        self.spark = spark
        self.settings = settings
        self.job_run_id = str(job_run_id)
        self.task_key = task_key
        self.pipeline_name = pipeline_name
        self.layer = layer
        self.parameters = parameters or {}
        self.metrics: dict = {}
        self.started = None

    def __enter__(self):
        self.started = datetime.now(timezone.utc)
        return self

    def __exit__(self, exc_type, exc, tb):
        ended = datetime.now(timezone.utc)
        failed = exc is not None
        row = Row(
            job_run_id=self.job_run_id,
            task_key=self.task_key,
            pipeline_name=self.pipeline_name,
            layer=self.layer,
            status="FAILED" if failed else "SUCCEEDED",
            start_ts=self.started,
            end_ts=ended,
            duration_s=round((ended - self.started).total_seconds(), 2),
            rows_in=int(self.metrics.get("rows_in", 0)),
            rows_out=int(self.metrics.get("rows_out", 0)),
            rows_rejected=int(self.metrics.get("rows_rejected", 0)),
            parameters=str(self.parameters),
            error_class=type(exc).__name__ if failed else None,
            error_category=getattr(exc, "category", "unexpected") if failed else None,
            error_message=str(exc)[:4000] if failed else None,
            error_trace="".join(traceback.format_exception(exc_type, exc, tb))[-6000:] if failed else None,
        )
        try:
            self.spark.createDataFrame([row], schema=RUN_LOG_SCHEMA).write.mode("append") \
                .saveAsTable(self.settings.meta("run_log"))
        except Exception as log_error:  # never hide the real error because logging failed
            print(f"WARNING: could not write run_log: {log_error}")
        return False  # re-raise the original exception


RUN_LOG_SCHEMA = (
    "job_run_id string, task_key string, pipeline_name string, layer string, status string, "
    "start_ts timestamp, end_ts timestamp, duration_s double, rows_in long, rows_out long, "
    "rows_rejected long, parameters string, error_class string, error_category string, "
    "error_message string, error_trace string"
)
