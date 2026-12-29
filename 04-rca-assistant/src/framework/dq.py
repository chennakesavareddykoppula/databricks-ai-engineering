"""Data quality rules driven by config: not_null, unique and SQL expressions.

Each rule result is saved to dq_result. Rules with action 'fail' stop the task with a
DataQualityError that names the rule and the number of bad rows.
"""

from datetime import datetime, timezone

from pyspark.sql import functions as F

from .errors import DataQualityError

DQ_SCHEMA = (
    "job_run_id string, pipeline_name string, rule_name string, rule_type string, action string, "
    "rows_checked long, rows_failed long, passed boolean, sample string, checked_ts timestamp"
)


def evaluate_rule(df, rule: dict) -> tuple[int, str]:
    """Return (number of failing rows, small sample of failing values)."""
    if rule["type"] == "not_null":
        bad = df.where(F.col(rule["column"]).isNull())
        return bad.count(), ""
    if rule["type"] == "unique":
        dupes = df.groupBy(rule["column"]).agg(F.count(F.lit(1)).alias("n")).where("n > 1")
        sample = [str(r[rule["column"]]) for r in dupes.limit(5).collect()]
        failing = dupes.agg(F.sum("n")).collect()[0][0] or 0
        return int(failing), ", ".join(sample)
    if rule["type"] == "expression":
        bad = df.where(f"NOT ({rule['expression']})")
        return bad.count(), ""
    raise ValueError(f"Unknown rule type {rule['type']}")


def run_rules(spark, settings, df, cfg: dict, job_run_id: str) -> list[dict]:
    total = df.count()
    results = []
    for rule in cfg.get("dq_rules", []):
        failed, sample = evaluate_rule(df, rule)
        results.append({
            "job_run_id": str(job_run_id),
            "pipeline_name": cfg["pipeline_name"],
            "rule_name": rule["name"],
            "rule_type": rule["type"],
            "action": rule["action"],
            "rows_checked": total,
            "rows_failed": int(failed),
            "passed": failed == 0,
            "sample": sample,
            "checked_ts": datetime.now(timezone.utc),
        })
    if results:
        spark.createDataFrame(results, schema=DQ_SCHEMA).write.mode("append") \
            .saveAsTable(settings.meta("dq_result"))

    blocking = [r for r in results if not r["passed"] and r["action"] == "fail"]
    if blocking:
        details = "; ".join(
            f"{r['rule_name']}: {r['rows_failed']} of {r['rows_checked']} rows failed"
            + (f" (examples: {r['sample']})" if r["sample"] else "")
            for r in blocking
        )
        raise DataQualityError(f"Data quality check failed for '{cfg['pipeline_name']}': {details}")
    return results
