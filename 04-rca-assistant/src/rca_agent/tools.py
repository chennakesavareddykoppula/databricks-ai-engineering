"""Read-only investigation tools (plus one write: save_rca).

Each tool returns small, JSON-friendly dicts so the model sees facts, not raw dumps.
The tool set follows patterns from open-source RCA agents:
- HolmesGPT (Apache 2.0): narrow, typed toolsets and trimmed tool output.
- rca-agent (design only, no code reused): collect evidence before asking the model.
"""

import base64
import json
import re
import uuid
from datetime import datetime, timezone

MAX_TRACE = 3500


def _trim(text, limit=MAX_TRACE):
    if not text:
        return text
    return text if len(text) <= limit else "...(trimmed)...\n" + text[-limit:]


def _ts(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat() if ms else None


def error_signature(message: str | None) -> str | None:
    """Normalize an error so similar failures match: drop numbers, ids, paths and quotes."""
    if not message:
        return None
    sig = message.splitlines()[0]
    sig = re.sub(r"/[\w./=-]+", "<path>", sig)
    sig = re.sub(r"'[^']*'|`[^`]*`", "<name>", sig)
    sig = re.sub(r"\b[0-9a-f]{8,}\b|\d+", "<n>", sig)
    return sig[:200]


class RcaTools:
    def __init__(self, workspace_client, sql, settings, job_name: str = "rca_demo_customer_orders"):
        self.w = workspace_client
        self.sql = sql
        self.s = settings
        self.job_name = job_name
        self._job_id = None

    # ------------------------------------------------------------------ jobs
    def job_id(self) -> int:
        if self._job_id is None:
            jobs = list(self.w.jobs.list(name=self.job_name))
            if not jobs:
                raise ValueError(f"Job '{self.job_name}' not found")
            self._job_id = jobs[0].job_id
        return self._job_id

    def list_recent_runs(self, limit: int = 10) -> list[dict]:
        """Most recent runs of the workflow with their result and duration."""
        runs = self.w.jobs.list_runs(job_id=self.job_id(), limit=min(limit, 25), expand_tasks=True)
        out = []
        for r in list(runs)[:limit]:
            state = r.state
            failed = [t.task_key for t in (r.tasks or [])
                      if t.state and t.state.result_state and t.state.result_state.value not in ("SUCCESS",)
                      and t.task_key != "rca_on_failure"]
            out.append({
                "run_id": r.run_id,
                "start": _ts(r.start_time),
                "duration_s": round((r.run_duration or 0) / 1000, 1),
                "lifecycle": state.life_cycle_state.value if state and state.life_cycle_state else None,
                "result": state.result_state.value if state and state.result_state else None,
                "not_successful_tasks": failed,
                "url": r.run_page_url,
            })
        return out

    def get_run_details(self, run_id: int) -> dict:
        """Tasks of one run with state, and the real error message and stack trace of failed tasks."""
        run = self.w.jobs.get_run(int(run_id))
        tasks = []
        for t in run.tasks or []:
            item = {
                "task_key": t.task_key,
                "result": t.state.result_state.value if t.state and t.state.result_state else None,
                "state_message": (t.state.state_message or "")[:500] if t.state else None,
                "depends_on": [d.task_key for d in (t.depends_on or [])],
                "start": _ts(t.start_time),
                "duration_s": round((t.execution_duration or 0) / 1000, 1),
                "task_run_id": t.run_id,
            }
            if item["result"] == "FAILED":
                try:
                    out = self.w.jobs.get_run_output(t.run_id)
                    item["error"] = (out.error or "")[:1500]
                    item["error_trace"] = _trim(out.error_trace)
                    item["error_signature"] = error_signature(out.error)
                except Exception as e:  # output can be unavailable for very old runs
                    item["error"] = f"(could not read run output: {e})"
            tasks.append(item)
        log = self.sql.query(
            f"""SELECT task_key, pipeline_name, layer, status, duration_s, rows_in, rows_out, rows_rejected,
                       parameters, error_class, error_category, error_message
                FROM {self.s.meta('run_log')} WHERE job_run_id = :r ORDER BY start_ts""",
            {"r": str(run_id)},
        )
        return {
            "run_id": run.run_id,
            "result": run.state.result_state.value if run.state and run.state.result_state else None,
            "start": _ts(run.start_time),
            "job_parameters": {p.name: p.value for p in (run.job_parameters or [])},
            "tasks": tasks,
            "framework_run_log": log,
            "url": run.run_page_url,
        }

    def compare_with_last_success(self, run_id: int) -> dict:
        """What differs between this run and the last successful run: rows, durations, schema, config."""
        run = self.w.jobs.get_run(int(run_id))
        previous = None
        for r in self.w.jobs.list_runs(job_id=self.job_id(), completed_only=True, limit=25):
            if r.start_time < run.start_time and r.state and r.state.result_state \
                    and r.state.result_state.value == "SUCCESS":
                previous = r
                break
        if previous is None:
            return {"note": "No earlier successful run found, so there is nothing to compare with."}

        def task_stats(rid):
            return {row["task_key"]: row for row in self.sql.query(
                f"""SELECT task_key, status, duration_s, rows_in, rows_out FROM {self.s.meta('run_log')}
                    WHERE job_run_id = :r""", {"r": str(rid)})}

        now, before = task_stats(run_id), task_stats(previous.run_id)
        task_diff = []
        for key in sorted(set(now) | set(before)):
            a, b = now.get(key, {}), before.get(key, {})
            task_diff.append({
                "task_key": key,
                "status_now": a.get("status", "not run"), "status_last_success": b.get("status"),
                "rows_in_now": a.get("rows_in"), "rows_in_last_success": b.get("rows_in"),
                "duration_now": a.get("duration_s"), "duration_last_success": b.get("duration_s"),
            })

        schema_changes = self.sql.query(
            f"""WITH s AS (
                  SELECT pipeline_name, batch_id, schema_hash, columns_json FROM {self.s.meta('schema_snapshot')}
                  WHERE batch_id IN (:now, :before))
                SELECT n.pipeline_name, b.columns_json AS columns_last_success, n.columns_json AS columns_now
                FROM s n JOIN s b ON n.pipeline_name = b.pipeline_name
                WHERE n.batch_id = :now AND b.batch_id = :before AND n.schema_hash <> b.schema_hash""",
            {"now": str(run_id), "before": str(previous.run_id)},
        )
        for c in schema_changes:
            old, new = set(json.loads(c["columns_last_success"])), set(json.loads(c["columns_now"]))
            c["columns_removed"], c["columns_added"] = sorted(old - new), sorted(new - old)

        config_changes = self.sql.query(
            f"""SELECT pipeline_name, changed_at, changed_by, reason FROM {self.s.meta('config_history')}
                WHERE changed_at > CAST(:t AS TIMESTAMP) ORDER BY changed_at""",
            {"t": _ts(previous.start_time)},
        )
        params_now = {p.name: p.value for p in (run.job_parameters or [])}
        params_before = {p.name: p.value for p in (previous.job_parameters or [])}
        return {
            "last_success_run_id": previous.run_id,
            "last_success_start": _ts(previous.start_time),
            "parameter_changes": {k: {"now": params_now.get(k), "last_success": params_before.get(k)}
                                  for k in set(params_now) | set(params_before)
                                  if params_now.get(k) != params_before.get(k)},
            "task_comparison": task_diff,
            "source_schema_changes": schema_changes,
            "config_changes_since_last_success": config_changes,
        }

    # -------------------------------------------------------------- metadata
    def get_dq_results(self, run_id: int) -> list[dict]:
        """Data quality rule results for a run (failed rules first)."""
        return self.sql.query(
            f"""SELECT pipeline_name, rule_name, rule_type, action, rows_checked, rows_failed, passed, sample
                FROM {self.s.meta('dq_result')} WHERE job_run_id = :r ORDER BY passed, pipeline_name""",
            {"r": str(run_id)},
        )

    def get_schema_history(self, pipeline_name: str, limit: int = 5) -> list[dict]:
        """Source columns of the last batches for one pipeline, newest first."""
        return self.sql.query(
            f"""SELECT batch_id, captured_ts, schema_hash, columns_json FROM {self.s.meta('schema_snapshot')}
                WHERE pipeline_name = :p ORDER BY captured_ts DESC""",
            {"p": pipeline_name}, limit=limit,
        )

    def get_pipeline_config(self, pipeline_name: str) -> dict:
        """Current framework config for one pipeline (columns, keys, derived columns, DQ rules)."""
        rows = self.sql.query(
            f"SELECT config_json, updated_at, updated_by FROM {self.s.meta('pipeline_config')} WHERE pipeline_name = :p",
            {"p": pipeline_name},
        )
        if not rows:
            return {"error": f"No config for '{pipeline_name}'"}
        return {"config": json.loads(rows[0]["config_json"]), "updated_at": rows[0]["updated_at"],
                "updated_by": rows[0]["updated_by"]}

    def get_dependencies(self, name: str) -> dict:
        """Upstream and downstream tasks or sources of a task or pipeline."""
        up = self.sql.query(f"SELECT upstream, dependency_type FROM {self.s.meta('pipeline_dependency')} WHERE downstream = :n", {"n": name})
        down = self.sql.query(f"SELECT downstream, dependency_type FROM {self.s.meta('pipeline_dependency')} WHERE upstream = :n", {"n": name})
        return {"name": name, "upstream": up, "downstream": down}

    # ------------------------------------------------------------------ code
    def get_task_code(self, task_key: str) -> dict:
        """Source of the notebook a task runs, plus the framework module it calls."""
        job = self.w.jobs.get(self.job_id())
        task = next((t for t in job.settings.tasks if t.task_key == task_key), None)
        if task is None or task.notebook_task is None:
            return {"error": f"Task '{task_key}' not found or is not a notebook task"}
        path = task.notebook_task.notebook_path
        result = {"task_key": task_key, "notebook_path": path,
                  "notebook_source": self._export(path, notebook=True)}
        module = {"bronze": "bronze", "silver": "silver", "gold": "gold"}.get(task_key.split("_")[0])
        if module:
            root = path.rsplit("/notebooks/", 1)[0]
            result["framework_module"] = f"src/framework/{module}.py"
            result["framework_source"] = self._export(f"{root}/src/framework/{module}.py", notebook=False)
        return result

    def _export(self, path: str, notebook: bool) -> str:
        from databricks.sdk.service.workspace import ExportFormat
        try:
            if notebook:
                data = self.w.workspace.export(path, format=ExportFormat.SOURCE).content
                return _trim(base64.b64decode(data).decode(), 8000)
            with self.w.workspace.download(path) as f:
                return _trim(f.read().decode(), 8000)
        except Exception as e:
            return f"(could not read {path}: {e})"

    # ---------------------------------------------------------------- memory
    def search_past_rcas(self, text: str, limit: int = 3) -> list[dict]:
        """Earlier RCA reports whose summary or failed tasks mention the given words."""
        words = [w for w in re.findall(r"[A-Za-z_]{4,}", text.lower())][:6] or [text.lower()]
        cond = " OR ".join(f"lower(summary) LIKE :w{i} OR lower(failed_tasks) LIKE :w{i}" for i in range(len(words)))
        params = {f"w{i}": f"%{w}%" for i, w in enumerate(words)}
        return self.sql.query(
            f"""SELECT job_run_id, created_ts, failed_tasks, root_cause_category, status, summary, confirmed_cause
                FROM {self.s.meta('rca_case')} WHERE {cond} ORDER BY created_ts DESC""",
            params, limit=limit,
        )

    def save_rca(self, job_run_id: str, failed_tasks: str, category: str, status: str, summary: str,
                 report_md: str, model: str, source: str) -> str:
        case_id = str(uuid.uuid4())
        self.sql.execute(
            f"""INSERT INTO {self.s.meta('rca_case')}
                VALUES (:id, :run, current_timestamp(), :src, :tasks, :cat, :status, :summary, :report, :model, NULL, NULL)""",
            {"id": case_id, "run": str(job_run_id), "src": source, "tasks": failed_tasks, "cat": category,
             "status": status, "summary": summary[:1000], "report": report_md, "model": model},
        )
        return case_id

    def recent_rcas(self, limit: int = 20) -> list[dict]:
        return self.sql.query(
            f"""SELECT case_id, job_run_id, created_ts, source, failed_tasks, root_cause_category, status, summary, report_md
                FROM {self.s.meta('rca_case')} ORDER BY created_ts DESC""", limit=limit)


# Tool specs the model sees (OpenAI function-calling format).
TOOL_SPECS = [
    {"name": "list_recent_runs", "description": "List recent runs of the workflow with result and failed tasks.",
     "parameters": {"type": "object", "properties": {"limit": {"type": "integer", "default": 10}}}},
    {"name": "get_run_details", "description": "Get tasks, states, real error messages and stack traces for one job run, plus the framework run log.",
     "parameters": {"type": "object", "properties": {"run_id": {"type": "integer"}}, "required": ["run_id"]}},
    {"name": "compare_with_last_success", "description": "Compare a run with the last successful run: row counts, durations, source schema changes, config and parameter changes.",
     "parameters": {"type": "object", "properties": {"run_id": {"type": "integer"}}, "required": ["run_id"]}},
    {"name": "get_dq_results", "description": "Data quality rule results for a run.",
     "parameters": {"type": "object", "properties": {"run_id": {"type": "integer"}}, "required": ["run_id"]}},
    {"name": "get_schema_history", "description": "Source columns of recent batches for a pipeline (customers or orders).",
     "parameters": {"type": "object", "properties": {"pipeline_name": {"type": "string"}}, "required": ["pipeline_name"]}},
    {"name": "get_pipeline_config", "description": "Framework config of a pipeline: columns and types, keys, derived columns, DQ rules.",
     "parameters": {"type": "object", "properties": {"pipeline_name": {"type": "string"}}, "required": ["pipeline_name"]}},
    {"name": "get_dependencies", "description": "Upstream and downstream of a task such as silver_orders.",
     "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "get_task_code", "description": "Source code of the notebook and framework module that a task runs. Use before suggesting a code fix.",
     "parameters": {"type": "object", "properties": {"task_key": {"type": "string"}}, "required": ["task_key"]}},
    {"name": "search_past_rcas", "description": "Search earlier RCA reports for similar failures.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
]
