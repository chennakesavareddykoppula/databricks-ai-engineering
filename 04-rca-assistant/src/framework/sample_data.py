"""Write small, invented CSV files into the landing volume, and break them on purpose.

Scenarios (each one has a known root cause, so it doubles as a test case for the agent):

- healthy:          clean customers and orders files
- schema_change:    the source renames customers.email to email_address
- duplicate_keys:   the orders file contains the same order_id twice with different amounts
- missing_files:    no files are delivered for the load date (bronze finds nothing)
- zero_quantity:    an order with quantity 0 makes unit_price = amount / quantity divide by zero
"""

import csv
import os
import random
import shutil
from datetime import datetime, timedelta

COUNTRIES = ["US", "IN", "DE", "GB", "CA", "AU"]
FIRST = ["Asha", "Ben", "Chen", "Dara", "Eli", "Farah", "Gus", "Hana", "Ivan", "Jade"]
LAST = ["Rao", "Smith", "Li", "Okafor", "Novak", "Haddad", "Berg", "Sato", "Petrov", "Moreau"]

SCENARIOS = ["healthy", "schema_change", "duplicate_keys", "missing_files", "zero_quantity"]


def _customers(n: int, ts: datetime, rng: random.Random) -> list[dict]:
    rows = []
    for i in range(1, n + 1):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        rows.append({
            "customer_id": i,
            "name": f"{first} {last}",
            "email": f"{first.lower()}.{last.lower()}{i}@example.com",
            "country": rng.choice(COUNTRIES),
            "updated_at": (ts - timedelta(minutes=rng.randint(0, 600))).strftime("%Y-%m-%d %H:%M:%S"),
        })
    return rows


def _orders(n: int, customers: int, ts: datetime, rng: random.Random) -> list[dict]:
    rows = []
    for i in range(1, n + 1):
        qty = rng.randint(1, 5)
        rows.append({
            "order_id": 1000 + i,
            "customer_id": rng.randint(1, customers),
            "quantity": qty,
            "amount": f"{qty * rng.uniform(5, 120):.2f}",
            "order_ts": (ts - timedelta(minutes=rng.randint(0, 1400))).strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": ts.strftime("%Y-%m-%d %H:%M:%S"),
        })
    return rows


def _write(path: str, rows: list[dict]):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def write_landing(landing_root: str, load_date: str, scenario: str = "healthy", seed: int = 7) -> dict:
    """(Re)write the landing files for one load date. Returns what was written."""
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown scenario '{scenario}'. Choose one of {SCENARIOS}")
    rng = random.Random(f"{seed}-{load_date}")
    ts = datetime.strptime(load_date, "%Y-%m-%d") + timedelta(hours=23)

    cust_dir = f"{landing_root}/customers/load_date={load_date}"
    ord_dir = f"{landing_root}/orders/load_date={load_date}"
    for d in (cust_dir, ord_dir):
        if os.path.isdir(d):
            shutil.rmtree(d)

    if scenario == "missing_files":
        return {"scenario": scenario, "customers": 0, "orders": 0, "note": "no files delivered"}

    customers = _customers(40, ts, rng)
    orders = _orders(120, 40, ts, rng)

    if scenario == "schema_change":
        for row in customers:
            row["email_address"] = row.pop("email")
    if scenario == "duplicate_keys":
        dupe = dict(orders[10])
        dupe["amount"] = f"{float(dupe['amount']) * 3:.2f}"
        orders.append(dupe)
        dupe2 = dict(orders[25])
        dupe2["amount"] = "0.01"
        orders.append(dupe2)
    if scenario == "zero_quantity":
        orders[5]["quantity"] = 0

    _write(f"{cust_dir}/customers_{load_date}.csv", customers)
    _write(f"{ord_dir}/orders_{load_date}.csv", orders)
    return {"scenario": scenario, "customers": len(customers), "orders": len(orders)}
