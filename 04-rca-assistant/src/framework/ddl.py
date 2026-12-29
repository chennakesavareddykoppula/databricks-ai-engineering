"""Create the schemas, the landing volume and the metadata tables. Safe to run many times."""


def statements(settings) -> list[str]:
    m = settings.meta
    return [
        f"CREATE SCHEMA IF NOT EXISTS {settings.bronze_schema} COMMENT 'Raw data as delivered'",
        f"CREATE SCHEMA IF NOT EXISTS {settings.silver_schema} COMMENT 'Cleaned, typed, deduplicated'",
        f"CREATE SCHEMA IF NOT EXISTS {settings.gold_schema} COMMENT 'Business aggregates'",
        f"CREATE SCHEMA IF NOT EXISTS {settings.meta_schema} COMMENT 'Framework metadata and RCA store'",
        f"CREATE VOLUME IF NOT EXISTS {settings.meta_schema}.landing COMMENT 'Files from source systems'",
        f"""CREATE TABLE IF NOT EXISTS {m('pipeline_config')} (
              pipeline_name STRING, config_json STRING, config_hash STRING,
              updated_at TIMESTAMP, updated_by STRING)
            COMMENT 'Current config per pipeline (source of truth for the framework)'""",
        f"""CREATE TABLE IF NOT EXISTS {m('config_history')} (
              pipeline_name STRING, config_hash STRING, config_json STRING,
              changed_at TIMESTAMP, changed_by STRING, reason STRING)
            COMMENT 'Every config change, for what-changed analysis'""",
        f"""CREATE TABLE IF NOT EXISTS {m('pipeline_dependency')} (
              upstream STRING, downstream STRING, dependency_type STRING)
            COMMENT 'Which task or table feeds which'""",
        f"""CREATE TABLE IF NOT EXISTS {m('run_log')} (
              job_run_id STRING, task_key STRING, pipeline_name STRING, layer STRING, status STRING,
              start_ts TIMESTAMP, end_ts TIMESTAMP, duration_s DOUBLE, rows_in BIGINT, rows_out BIGINT,
              rows_rejected BIGINT, parameters STRING, error_class STRING, error_category STRING,
              error_message STRING, error_trace STRING)
            COMMENT 'One row per task run, written by RunLogger'""",
        f"""CREATE TABLE IF NOT EXISTS {m('schema_snapshot')} (
              pipeline_name STRING, layer STRING, batch_id STRING, captured_ts TIMESTAMP,
              schema_hash STRING, columns_json STRING)
            COMMENT 'Source columns of every batch'""",
        f"""CREATE TABLE IF NOT EXISTS {m('dq_result')} (
              job_run_id STRING, pipeline_name STRING, rule_name STRING, rule_type STRING, action STRING,
              rows_checked BIGINT, rows_failed BIGINT, passed BOOLEAN, sample STRING, checked_ts TIMESTAMP)
            COMMENT 'Result of every data quality rule'""",
        f"""CREATE TABLE IF NOT EXISTS {m('rca_case')} (
              case_id STRING, job_run_id STRING, created_ts TIMESTAMP, source STRING,
              failed_tasks STRING, root_cause_category STRING, status STRING, summary STRING,
              report_md STRING, model STRING, confirmed_by STRING, confirmed_cause STRING)
            COMMENT 'RCA reports written by the agent, plus engineer confirmation'""",
    ]


DEPENDENCIES = [
    ("landing/customers", "bronze_customers", "files"),
    ("landing/orders", "bronze_orders", "files"),
    ("bronze_customers", "silver_customers", "task"),
    ("bronze_orders", "silver_orders", "task"),
    ("silver_customers", "gold_customer_sales", "task"),
    ("silver_orders", "gold_customer_sales", "task"),
]
