# Databricks notebook source
# MAGIC %md
# MAGIC # 07 Deploy the workflow and the app
# MAGIC Creates or updates the Lakeflow job `rca_demo_customer_orders` and the Databricks App
# MAGIC `rca-assistant`, and gives the app's service principal the access it needs. Safe to rerun.

# COMMAND ----------

# MAGIC %run ./_bootstrap

# COMMAND ----------

import json
from databricks.sdk import WorkspaceClient
from databricks.sdk.service import jobs

w = WorkspaceClient()
here = os.getcwd()  # .../04-rca-assistant/notebooks
nb = lambda name: f"{here}/{name}"
JOB_NAME = "rca_demo_customer_orders"


def notebook_task(key, notebook, deps=(), params=None, run_if=None):
    base = {"catalog": settings.catalog, "load_date": "{{job.parameters.load_date}}",
            "job_run_id": "{{job.run_id}}", "task_key": "{{task.name}}"}
    base.update(params or {})
    return jobs.Task(
        task_key=key,
        notebook_task=jobs.NotebookTask(notebook_path=nb(notebook), base_parameters=base),
        depends_on=[jobs.TaskDependency(task_key=d) for d in deps],
        run_if=run_if,
        timeout_seconds=1800,
    )


tasks = [
    notebook_task("bronze_customers", "01_bronze_ingest", params={"pipeline_name": "customers"}),
    notebook_task("bronze_orders", "01_bronze_ingest", params={"pipeline_name": "orders"}),
    notebook_task("silver_customers", "02_silver_transform", ["bronze_customers"], {"pipeline_name": "customers"}),
    notebook_task("silver_orders", "02_silver_transform", ["bronze_orders"], {"pipeline_name": "orders"}),
    notebook_task("gold_customer_sales", "03_gold_customer_sales", ["silver_customers", "silver_orders"]),
    notebook_task("rca_on_failure", "05_rca_on_failure",
                  ["bronze_customers", "bronze_orders", "silver_customers", "silver_orders", "gold_customer_sales"],
                  run_if=jobs.RunIf.AT_LEAST_ONE_FAILED),
]
settings_kwargs = dict(
    name=JOB_NAME,
    tasks=tasks,
    parameters=[jobs.JobParameterDefinition(name="load_date", default="today")],
    max_concurrent_runs=1,
    tags={"project": "rca-assistant"},
)
existing = list(w.jobs.list(name=JOB_NAME))
if existing:
    job_id = existing[0].job_id
    w.jobs.reset(job_id, new_settings=jobs.JobSettings(**settings_kwargs))
    print(f"Updated job {job_id}")
else:
    job_id = w.jobs.create(**settings_kwargs).job_id
    print(f"Created job {job_id}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## The app
# MAGIC The app runs from this folder (`04-rca-assistant`), using `app.yaml`.

# COMMAND ----------

from databricks.sdk.service import apps

APP_NAME = "rca-assistant"
app_root = os.path.dirname(here)
warehouse = next(iter(w.warehouses.list()))
resources = [
    apps.AppResource(name="sql-warehouse", sql_warehouse=apps.AppResourceSqlWarehouse(
        id=warehouse.id, permission=apps.AppResourceSqlWarehouseSqlWarehousePermission.CAN_USE)),
    apps.AppResource(name="rca-job", job=apps.AppResourceJob(
        id=str(job_id), permission=apps.AppResourceJobJobPermission.CAN_MANAGE_RUN)),
]
try:
    app = w.apps.get(APP_NAME)
    w.apps.update(APP_NAME, app=apps.App(name=APP_NAME, resources=resources,
                                          description="Ask why a workflow failed"))
    print("App exists, resources updated")
except Exception:
    app = w.apps.create_and_wait(app=apps.App(name=APP_NAME, resources=resources,
                                               description="Ask why a workflow failed"))
    print("App created")
app = w.apps.get(APP_NAME)
sp = app.service_principal_client_id
print("App service principal:", sp)

# COMMAND ----------

grants = [
    f"GRANT USE CATALOG ON CATALOG {settings.catalog} TO `{sp}`",
    f"GRANT USE SCHEMA, SELECT ON SCHEMA {settings.meta_schema} TO `{sp}`",
    f"GRANT MODIFY ON TABLE {settings.meta('rca_case')} TO `{sp}`",
    f"GRANT USE SCHEMA, SELECT ON SCHEMA {settings.silver_schema} TO `{sp}`",
    f"GRANT USE SCHEMA, SELECT ON SCHEMA {settings.gold_schema} TO `{sp}`",
    f"GRANT USE CATALOG ON CATALOG system TO `{sp}`",
    f"GRANT USE SCHEMA ON SCHEMA system.ai TO `{sp}`",
]
for g in grants:
    try:
        spark.sql(g)
        print("OK  ", g)
    except Exception as e:
        print("SKIP", g, "->", str(e)[:150])

# Let the app call the model through Unity Gateway (EXECUTE on the system.ai model service).
for model in ["system.ai.gpt-oss-120b", "system.ai.llama-4-maverick", "system.ai.qwen35-122b-a10b"]:
    try:
        w.api_client.do("PATCH", f"/api/2.1/unity-catalog/permissions/model_service/{model}",
                        body={"changes": [{"principal": sp, "add": ["EXECUTE"]}]})
        print("OK   EXECUTE on", model)
    except Exception as e:
        print("SKIP EXECUTE on", model, "->", str(e)[:150], "(it may already be granted to all users)")

# MLflow experiment for agent traces; the app may write traces to it.
import mlflow

EXPERIMENT = "/Shared/rca-assistant-traces"
exp = mlflow.get_experiment_by_name(EXPERIMENT) or mlflow.get_experiment(mlflow.create_experiment(EXPERIMENT))
try:
    w.api_client.do("PATCH", f"/api/2.0/permissions/experiments/{exp.experiment_id}",
                    body={"access_control_list": [{"service_principal_name": sp, "permission_level": "CAN_EDIT"}]})
    print("OK   CAN_EDIT on MLflow experiment", EXPERIMENT)
except Exception as e:
    print("SKIP experiment permission ->", str(e)[:200])

# Read access to notebooks so the agent can show code.
from databricks.sdk.service.workspace import WorkspaceObjectAccessControlRequest, WorkspaceObjectPermissionLevel
try:
    obj = w.workspace.get_status(app_root)
    w.workspace.update_permissions("directories", str(obj.object_id), access_control_list=[
        WorkspaceObjectAccessControlRequest(service_principal_name=sp,
                                            permission_level=WorkspaceObjectPermissionLevel.CAN_READ)])
    print("OK   CAN_READ on", app_root)
except Exception as e:
    print("SKIP workspace permission ->", str(e)[:200])

# COMMAND ----------

if w.apps.get(APP_NAME).compute_status.state.value != "ACTIVE":
    w.apps.start_and_wait(APP_NAME)
dep = w.apps.deploy_and_wait(APP_NAME, app_deployment=apps.AppDeployment(source_code_path=app_root))
print("Deployment:", dep.status.state, dep.status.message)
print("Open the app:", w.apps.get(APP_NAME).url)
