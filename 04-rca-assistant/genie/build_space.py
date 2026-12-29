"""Build the serialized_space for the "Pipeline RCA" Genie space. Writes genie/pipeline_rca_space.json."""
import json
import os
import uuid

M = "workspace.rca_meta"


def ids(n):
    return sorted(uuid.uuid4().hex for _ in range(n))


questions = [
    "Why did the latest workflow run fail?",
    "Compare the latest failed run with the last successful run",
    "Which tasks failed most often in the last 7 days?",
    "Show data quality rule failures for orders",
    "Did the source schema change for customers?",
    "What is downstream of bronze_orders?",
]
examples = [
    ("Why did the latest workflow run fail?",
     f"SELECT DISTINCT job_run_id, task_key, error_class, error_category, error_message FROM {M}.latest_failure()"),
    ("Compare run 657714610431787 with the last successful run",
     f"SELECT * FROM {M}.compare_with_last_success('657714610431787')"),
    ("Which tasks failed most often in the last 7 days?",
     f"SELECT run_log.task_key, count(DISTINCT run_log.job_run_id) AS failed_runs FROM {M}.run_log "
     f"WHERE run_log.status = 'FAILED' AND run_log.start_ts >= current_timestamp() - INTERVAL 7 DAYS "
     f"GROUP BY run_log.task_key ORDER BY failed_runs DESC"),
    ("Did the source schema change for customers?",
     f"SELECT * FROM {M}.schema_changes('customers')"),
    ("What is downstream of bronze_orders?",
     f"SELECT * FROM {M}.downstream_of('bronze_orders') ORDER BY hops"),
    ("What did the RCA agent conclude for the latest failure?",
     f"SELECT rca_case.job_run_id, rca_case.failed_tasks, rca_case.root_cause_category, rca_case.status, rca_case.summary "
     f"FROM {M}.rca_case ORDER BY rca_case.created_ts DESC LIMIT 1"),
]
rules = [
    "This space answers questions about the rca_demo_customer_orders Lakeflow workflow and its PySpark framework "
    "(bronze, silver, gold layers for the customers and orders pipelines).",
    "run_log has one row per task attempt. status is SUCCEEDED or FAILED. A task can appear twice in one run when it was retried.",
    "To explain a failure: use latest_failure() or run_log.error_message for the real error, compare_with_last_success(run_id) "
    "for what changed, dq_result for data quality, schema_changes(pipeline) for source schema changes, and rca_case for the agent's saved report.",
    "Only state a root cause that the data shows. If the error message alone does not explain it, say what is missing.",
    "error_trace is long. Show it only when asked for the stack trace.",
]
col = lambda name, desc, **kw: {"column_name": name, "description": [desc], **kw}
tables = [
    {"identifier": f"{M}.config_history", "description": ["Every pipeline config change, for what-changed questions."]},
    {"identifier": f"{M}.dq_result", "description": ["Result of every data quality rule per run. passed=false means the rule found bad rows."],
     "column_configs": [col("action", "fail stops the task, warn only records it.", enable_format_assistance=True),
                        col("rule_name", "Name of the data quality rule.", enable_entity_matching=True)]},
    {"identifier": f"{M}.pipeline_config", "description": ["Current config per pipeline (columns, keys, derived columns, DQ rules) as JSON."]},
    {"identifier": f"{M}.pipeline_dependency", "description": ["Which task or source feeds which task."]},
    {"identifier": f"{M}.rca_case", "description": ["RCA reports written by the AI agent, automatically after a failure or from the app."],
     "column_configs": [col("report_md", "Full Markdown RCA report."),
                        col("root_cause_category", "Category such as data_quality, source_schema_change, code_bug.", enable_format_assistance=True)]},
    {"identifier": f"{M}.run_log", "description": ["One row per task attempt of the workflow, with row counts, duration and the real error on failure."],
     "column_configs": [col("error_message", "The real error message of a failed task.", synonyms=["error", "failure reason"]),
                        col("error_trace", "Full stack trace of a failed task."),
                        col("job_run_id", "Lakeflow job run id.", synonyms=["run id", "run"]),
                        col("status", "SUCCEEDED or FAILED.", enable_format_assistance=True),
                        col("task_key", "Task name, e.g. silver_orders.", synonyms=["task", "step"], enable_entity_matching=True)]},
    {"identifier": f"{M}.schema_snapshot", "description": ["Source columns of every landing batch (columns_json is a JSON array)."]},
]
for t in tables:
    if "column_configs" in t:
        t["column_configs"].sort(key=lambda c: c["column_name"])

qids = ids(len(questions))
eids = ids(len(examples) + 1)
space = {
    "version": 2,
    "config": {"sample_questions": [{"id": i, "question": [q]} for i, q in zip(qids, questions)]},
    "data_sources": {"tables": sorted(tables, key=lambda t: t["identifier"])},
    "instructions": {
        "text_instructions": [{"id": eids[-1], "content": rules}],
        "example_question_sqls": sorted([{"id": i, "question": [q], "sql": [s]} for i, (q, s) in zip(eids, examples)],
                                        key=lambda x: x["id"]),
    },
}
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline_rca_space.json")
json.dump(space, open(out, "w"), indent=2)
print(json.dumps(space))
