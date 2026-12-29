# Databricks notebook source
# MAGIC %md
# MAGIC # 08 Databricks-native RCA: UC functions, Genie space, MLflow traces
# MAGIC - Registers the RCA SQL functions in `sql/rca_functions.sql` (Genie and the Playground can call them).
# MAGIC - Creates or updates the **Pipeline RCA** Genie space from `genie/pipeline_rca_space.json`.
# MAGIC - Creates the MLflow experiment for agent traces.
# MAGIC - Gives the `rca-assistant` app access to all three and adds the Genie space as an app resource.
# MAGIC
# MAGIC Run after `07_deploy`. Safe to rerun. Redeploy the app afterwards (last cell).

# COMMAND ----------

# MAGIC %run ./_bootstrap

# COMMAND ----------

import json
from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
root = os.path.dirname(os.getcwd())  # .../04-rca-assistant

sql_text = open(f"{root}/sql/rca_functions.sql").read()
sql_text = "\n".join(l for l in sql_text.splitlines() if not l.startswith("--"))
for stmt in [s.strip() for s in sql_text.split(";") if s.strip()]:
    spark.sql(stmt.replace("workspace.", f"{settings.catalog}."))
    print("OK", stmt.split("(")[0])

# COMMAND ----------

space = json.load(open(f"{root}/genie/pipeline_rca_space.json"))
if settings.catalog != "workspace":
    space = json.loads(json.dumps(space).replace("workspace.rca_meta", f"{settings.catalog}.rca_meta"))
TITLE = "Pipeline RCA"
warehouse_id = next(iter(w.warehouses.list())).id
me = w.current_user.me().user_name
parent = f"/Workspace/Users/{me}/genie_spaces"
w.workspace.mkdirs(parent)

existing = [s for s in (w.api_client.do("GET", "/api/2.0/genie/spaces").get("spaces") or []) if s.get("title") == TITLE]
body = {"warehouse_id": warehouse_id, "serialized_space": json.dumps(space), "title": TITLE,
        "description": "Ask why the rca_demo_customer_orders workflow failed: errors, run comparisons, "
                       "data quality, schema changes, dependencies and saved RCA reports."}
if existing:
    space_id = existing[0]["space_id"]
    w.api_client.do("PATCH", f"/api/2.0/genie/spaces/{space_id}", body=body)
    print("Updated Genie space", space_id)
else:
    space_id = w.api_client.do("POST", "/api/2.0/genie/spaces", body={**body, "parent_path": parent})["space_id"]
    print("Created Genie space", space_id)

# COMMAND ----------

import mlflow

EXPERIMENT = "/Shared/rca-assistant-traces"
exp = mlflow.get_experiment_by_name(EXPERIMENT) or mlflow.get_experiment(mlflow.create_experiment(EXPERIMENT))
print("MLflow experiment", exp.experiment_id)

# COMMAND ----------

APP = "rca-assistant"
app = w.api_client.do("GET", f"/api/2.0/apps/{APP}")
sp = app["service_principal_client_id"]

for fn in ["latest_failure", "compare_with_last_success", "schema_changes", "downstream_of"]:
    spark.sql(f"GRANT EXECUTE ON FUNCTION {settings.catalog}.rca_meta.{fn} TO `{sp}`")
print("OK EXECUTE on RCA functions")

w.api_client.do("PATCH", f"/api/2.0/permissions/experiments/{exp.experiment_id}",
                body={"access_control_list": [{"service_principal_name": sp, "permission_level": "CAN_EDIT"}]})
print("OK CAN_EDIT on the experiment")

resources = [r for r in app.get("resources", []) if r.get("name") != "genie-space"]
resources.append({"name": "genie-space", "genie_space": {"name": TITLE, "space_id": space_id, "permission": "CAN_RUN"}})
w.api_client.do("PATCH", f"/api/2.0/apps/{APP}", body={"name": APP, "resources": resources})
print("OK app resource genie-space (CAN_RUN)")

# COMMAND ----------

from databricks.sdk.service.apps import AppDeployment

if w.apps.get(APP).compute_status.state.value != "ACTIVE":
    print("Starting the app (Free Edition stops apps after 24 hours)...")
    w.apps.start_and_wait(APP)

dep = w.apps.deploy_and_wait(APP, app_deployment=AppDeployment(source_code_path=root))
print("Deployment:", dep.status.state, dep.status.message)
