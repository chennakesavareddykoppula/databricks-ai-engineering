"""Pipeline configuration: validated, stored in a metadata table, with full change history.

The config table is the single source of truth for what each pipeline does. Every change
is appended to config_history, so the RCA agent can answer "what changed since the last
successful run?".
"""

import hashlib
import json
from datetime import datetime, timezone

from .errors import ConfigError

REQUIRED_KEYS = {"pipeline_name", "source_format", "landing_subdir", "bronze_table",
                 "silver_table", "primary_keys", "order_by", "columns"}
RULE_TYPES = {"not_null", "unique", "expression"}
RULE_ACTIONS = {"fail", "warn"}


def validate(cfg: dict) -> dict:
    """Check one pipeline config and return it. Raises ConfigError with a precise message."""
    missing = REQUIRED_KEYS - cfg.keys()
    if missing:
        raise ConfigError(f"Pipeline config is missing keys: {sorted(missing)}")
    name = cfg["pipeline_name"]
    if cfg["source_format"] not in {"csv", "json", "parquet"}:
        raise ConfigError(f"[{name}] unsupported source_format '{cfg['source_format']}'")
    if not cfg["columns"]:
        raise ConfigError(f"[{name}] 'columns' must list at least one column")
    for key in cfg["primary_keys"]:
        if key not in cfg["columns"]:
            raise ConfigError(f"[{name}] primary key '{key}' is not in 'columns'")
    if cfg["order_by"] not in cfg["columns"]:
        raise ConfigError(f"[{name}] order_by '{cfg['order_by']}' is not in 'columns'")
    for rule in cfg.get("dq_rules", []):
        if rule.get("type") not in RULE_TYPES:
            raise ConfigError(f"[{name}] rule '{rule.get('name')}' has unknown type '{rule.get('type')}'")
        if rule.get("action") not in RULE_ACTIONS:
            raise ConfigError(f"[{name}] rule '{rule.get('name')}' has unknown action '{rule.get('action')}'")
        if rule["type"] == "expression" and not rule.get("expression"):
            raise ConfigError(f"[{name}] expression rule '{rule.get('name')}' needs 'expression'")
        if rule["type"] != "expression" and not rule.get("column"):
            raise ConfigError(f"[{name}] rule '{rule.get('name')}' needs 'column'")
    return cfg


def config_hash(cfg: dict) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:16]


def load(spark, settings, pipeline_name: str) -> dict:
    rows = spark.sql(
        f"SELECT config_json FROM {settings.meta('pipeline_config')} WHERE pipeline_name = :p",
        args={"p": pipeline_name},
    ).collect()
    if not rows:
        raise ConfigError(f"No config found for pipeline '{pipeline_name}' in {settings.meta('pipeline_config')}")
    return validate(json.loads(rows[0]["config_json"]))


def upsert(spark, settings, cfg: dict, changed_by: str = "setup", reason: str = "") -> bool:
    """Save a config. Returns True when it changed. Writes a history row for every change."""
    cfg = validate(cfg)
    new_hash = config_hash(cfg)
    current = spark.sql(
        f"SELECT config_hash FROM {settings.meta('pipeline_config')} WHERE pipeline_name = :p",
        args={"p": cfg["pipeline_name"]},
    ).collect()
    if current and current[0]["config_hash"] == new_hash:
        return False
    now = datetime.now(timezone.utc)
    payload = json.dumps(cfg, sort_keys=True)
    spark.sql(
        f"""MERGE INTO {settings.meta('pipeline_config')} t
            USING (SELECT :p AS pipeline_name, :j AS config_json, :h AS config_hash,
                          CAST(:ts AS TIMESTAMP) AS updated_at, :by AS updated_by) s
            ON t.pipeline_name = s.pipeline_name
            WHEN MATCHED THEN UPDATE SET *
            WHEN NOT MATCHED THEN INSERT *""",
        args={"p": cfg["pipeline_name"], "j": payload, "h": new_hash, "ts": now.isoformat(), "by": changed_by},
    )
    spark.sql(
        f"""INSERT INTO {settings.meta('config_history')}
            VALUES (:p, :h, :j, CAST(:ts AS TIMESTAMP), :by, :r)""",
        args={"p": cfg["pipeline_name"], "h": new_hash, "j": payload, "ts": now.isoformat(),
              "by": changed_by, "r": reason},
    )
    return True
