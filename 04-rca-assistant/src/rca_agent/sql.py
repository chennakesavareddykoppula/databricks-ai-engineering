"""Run parameterized SQL from a notebook (Spark) or from an app (SQL warehouse).

Only named parameters (:name) are used, so values never become part of the SQL text.
"""

from datetime import date, datetime
from decimal import Decimal


def _clean(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


class SparkSql:
    def __init__(self, spark):
        self.spark = spark

    def query(self, sql: str, params: dict | None = None, limit: int = 200) -> list[dict]:
        rows = self.spark.sql(sql, args=params or {}).limit(limit).collect()
        return [{k: _clean(v) for k, v in r.asDict().items()} for r in rows]

    def execute(self, sql: str, params: dict | None = None) -> None:
        self.spark.sql(sql, args=params or {})


class WarehouseSql:
    def __init__(self, workspace_client, warehouse_id: str):
        self.w = workspace_client
        self.warehouse_id = warehouse_id

    def _run(self, sql: str, params: dict | None):
        from databricks.sdk.service.sql import StatementParameterListItem, StatementState

        items = [StatementParameterListItem(name=k, value=None if v is None else str(v))
                 for k, v in (params or {}).items()]
        resp = self.w.statement_execution.execute_statement(
            statement=sql, warehouse_id=self.warehouse_id, parameters=items, wait_timeout="50s"
        )
        while resp.status.state in (StatementState.PENDING, StatementState.RUNNING):
            resp = self.w.statement_execution.get_statement(resp.statement_id)
        if resp.status.state != StatementState.SUCCEEDED:
            raise RuntimeError(f"SQL failed: {resp.status.error.message if resp.status.error else resp.status.state}")
        return resp

    def query(self, sql: str, params: dict | None = None, limit: int = 200) -> list[dict]:
        resp = self._run(sql, params)
        cols = [c.name for c in resp.manifest.schema.columns]
        data = (resp.result.data_array or []) if resp.result else []
        return [dict(zip(cols, row)) for row in data[:limit]]

    def execute(self, sql: str, params: dict | None = None) -> None:
        self._run(sql, params)
