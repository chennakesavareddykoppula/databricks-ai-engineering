"""MLflow tracing for the agent (Databricks managed MLflow). Every answer becomes a trace with the
model calls and tool calls as spans, in the experiment RCA_MLFLOW_EXPERIMENT. Tracing never breaks
the agent: if MLflow is missing or not reachable, the agent runs without it."""

import contextlib
import os

try:
    import mlflow
except ImportError:  # tracing is optional
    mlflow = None

EXPERIMENT = os.getenv("RCA_MLFLOW_EXPERIMENT", "/Shared/rca-assistant-traces")
_state = {"ready": False}


def setup() -> bool:
    if mlflow is None:
        return False
    if not _state["ready"]:
        try:
            mlflow.set_tracking_uri("databricks")
            mlflow.set_experiment(EXPERIMENT)
            mlflow.openai.autolog()
            _state["ready"] = True
        except Exception as e:  # noqa: BLE001
            print(f"MLflow tracing is off: {type(e).__name__}: {e}")
    return _state["ready"]


def trace(name: str, span_type: str = "AGENT"):
    """Decorator: record the call as a trace (or a span inside one)."""
    def deco(fn):
        def wrapper(*args, **kwargs):
            if not setup():
                return fn(*args, **kwargs)
            return mlflow.trace(name=name, span_type=span_type)(fn)(*args, **kwargs)
        wrapper.__name__ = fn.__name__
        wrapper.__doc__ = fn.__doc__
        return wrapper
    return deco


@contextlib.contextmanager
def tool_span(name: str, args: dict):
    if not _state["ready"]:
        yield None
        return
    with mlflow.start_span(name=name, span_type="TOOL") as span:
        span.set_inputs(args)
        yield span


def tag(**tags):
    if _state["ready"]:
        with contextlib.suppress(Exception):
            mlflow.update_current_trace(tags={k: str(v) for k, v in tags.items()})
