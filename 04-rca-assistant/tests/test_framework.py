import csv
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from framework import config, sample_data  # noqa: E402
from framework.errors import ConfigError  # noqa: E402
from rca_agent.agent import _field, _section  # noqa: E402
from rca_agent.tools import error_signature  # noqa: E402

CONFIG = os.path.join(os.path.dirname(__file__), "..", "config", "pipelines.json")


def pipelines():
    with open(CONFIG) as f:
        return json.load(f)["pipelines"]


def test_shipped_configs_are_valid():
    for cfg in pipelines():
        assert config.validate(cfg)["pipeline_name"]


def test_primary_key_must_be_a_column():
    cfg = dict(pipelines()[0], primary_keys=["nope"])
    with pytest.raises(ConfigError, match="primary key 'nope'"):
        config.validate(cfg)


def test_config_hash_ignores_key_order():
    cfg = pipelines()[0]
    assert config.config_hash(cfg) == config.config_hash(dict(reversed(list(cfg.items()))))


def test_error_signature_groups_similar_errors():
    a = error_signature("[UNRESOLVED_COLUMN] A column `email` cannot be resolved at /Volumes/x/y/1.csv line 12")
    b = error_signature("[UNRESOLVED_COLUMN] A column `phone` cannot be resolved at /Volumes/a/b/9.csv line 40")
    assert a == b


@pytest.mark.parametrize("scenario", sample_data.SCENARIOS)
def test_sample_scenarios(tmp_path, scenario):
    out = sample_data.write_landing(str(tmp_path), "2026-12-28", scenario)
    cust = tmp_path / "customers" / "load_date=2026-12-28" / "customers_2026-12-28.csv"
    if scenario == "missing_files":
        assert not cust.exists()
        return
    header = next(csv.reader(open(cust)))
    assert ("email_address" in header) == (scenario == "schema_change")
    orders = list(csv.DictReader(open(tmp_path / "orders" / "load_date=2026-12-28" / "orders_2026-12-28.csv")))
    ids = [o["order_id"] for o in orders]
    assert (len(ids) != len(set(ids))) == (scenario == "duplicate_keys")
    assert any(o["quantity"] == "0" for o in orders) == (scenario == "zero_quantity")
    assert out["orders"] == len(orders)


def test_report_parsing():
    md = "## Summary\nsilver_orders failed.\n## Root cause\n**Status:** Confirmed\n**Category:** data_quality\nx\n## Evidence\n- a"
    assert _field(md, "Status") == "Confirmed"
    assert _field(md, "Category") == "data_quality"
    assert _section(md, "Summary") == "silver_orders failed."
