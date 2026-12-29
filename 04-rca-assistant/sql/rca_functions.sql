-- RCA functions in Unity Catalog. Genie and the AI Playground can call these as tools.
-- Run with the catalog `workspace` (change it if you use another catalog).

CREATE OR REPLACE FUNCTION workspace.rca_meta.latest_failure()
RETURNS TABLE (job_run_id STRING, task_key STRING, pipeline_name STRING, layer STRING,
               start_ts TIMESTAMP, error_class STRING, error_category STRING, error_message STRING)
COMMENT 'The failed tasks of the most recent workflow run that had a failure, with the real error message.'
RETURN
  SELECT r.job_run_id, r.task_key, r.pipeline_name, r.layer, r.start_ts, r.error_class, r.error_category,
         left(r.error_message, 2000)
  FROM workspace.rca_meta.run_log r
  WHERE r.status = 'FAILED'
    AND r.job_run_id = (SELECT max_by(f.job_run_id, f.start_ts) FROM workspace.rca_meta.run_log f WHERE f.status = 'FAILED');

CREATE OR REPLACE FUNCTION workspace.rca_meta.compare_with_last_success(run_id STRING COMMENT 'Job run id to compare')
RETURNS TABLE (task_key STRING, status STRING, rows_in BIGINT, last_success_rows_in BIGINT,
               rows_out BIGINT, last_success_rows_out BIGINT, duration_s DOUBLE, last_success_duration_s DOUBLE,
               parameters STRING, last_success_parameters STRING)
COMMENT 'Per task: this run next to the latest successful run of the same task (row counts, duration, parameters).'
RETURN
  WITH cur AS (SELECT * FROM workspace.rca_meta.run_log c WHERE c.job_run_id = run_id),
  t0 AS (SELECT min(cur.start_ts) AS ts FROM cur),
  prev AS (
    SELECT p.task_key, max_by(p.rows_in, p.start_ts) AS rows_in, max_by(p.rows_out, p.start_ts) AS rows_out,
           max_by(p.duration_s, p.start_ts) AS duration_s, max_by(p.parameters, p.start_ts) AS parameters
    FROM workspace.rca_meta.run_log p CROSS JOIN t0
    WHERE p.status = 'SUCCEEDED' AND p.job_run_id <> run_id AND p.start_ts < t0.ts
    GROUP BY p.task_key)
  SELECT cur.task_key, cur.status, cur.rows_in, prev.rows_in, cur.rows_out, prev.rows_out,
         cur.duration_s, prev.duration_s, cur.parameters, prev.parameters
  FROM cur LEFT JOIN prev ON cur.task_key = prev.task_key;

CREATE OR REPLACE FUNCTION workspace.rca_meta.schema_changes(pipeline STRING COMMENT 'Pipeline name, e.g. customers or orders')
RETURNS TABLE (pipeline_name STRING, captured_ts TIMESTAMP, previous_captured_ts TIMESTAMP,
               columns_added ARRAY<STRING>, columns_removed ARRAY<STRING>)
COMMENT 'Source schema changes between consecutive landing batches of a pipeline.'
RETURN
  WITH s AS (
    SELECT t.pipeline_name, t.captured_ts, from_json(t.columns_json, 'array<string>') AS cols,
           lag(from_json(t.columns_json, 'array<string>')) OVER (ORDER BY t.captured_ts) AS prev_cols,
           lag(t.captured_ts) OVER (ORDER BY t.captured_ts) AS prev_ts
    FROM workspace.rca_meta.schema_snapshot t WHERE t.pipeline_name = pipeline AND t.layer = 'landing')
  SELECT s.pipeline_name, s.captured_ts, s.prev_ts, array_except(s.cols, s.prev_cols), array_except(s.prev_cols, s.cols)
  FROM s WHERE s.prev_cols IS NOT NULL AND (size(array_except(s.cols, s.prev_cols)) > 0 OR size(array_except(s.prev_cols, s.cols)) > 0);

CREATE OR REPLACE FUNCTION workspace.rca_meta.downstream_of(node STRING COMMENT 'Task or source, e.g. silver_orders')
RETURNS TABLE (upstream STRING, downstream STRING, hops INT)
COMMENT 'Everything downstream of a task or source, up to 3 hops, from pipeline_dependency.'
RETURN
  SELECT d1.upstream, d1.downstream, 1 FROM workspace.rca_meta.pipeline_dependency d1 WHERE d1.upstream = node
  UNION ALL
  SELECT d2.upstream, d2.downstream, 2 FROM workspace.rca_meta.pipeline_dependency d1
    JOIN workspace.rca_meta.pipeline_dependency d2 ON d2.upstream = d1.downstream WHERE d1.upstream = node
  UNION ALL
  SELECT d3.upstream, d3.downstream, 3 FROM workspace.rca_meta.pipeline_dependency d1
    JOIN workspace.rca_meta.pipeline_dependency d2 ON d2.upstream = d1.downstream
    JOIN workspace.rca_meta.pipeline_dependency d3 ON d3.upstream = d2.downstream WHERE d1.upstream = node;
