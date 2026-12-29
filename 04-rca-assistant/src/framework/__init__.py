"""A small, metadata-driven PySpark framework: landing files -> bronze -> silver -> gold.

Every task writes what it did to metadata tables (run_log, schema_snapshot, dq_result),
so the RCA agent can explain failures from facts instead of guesses.
"""

from .settings import Settings
from .errors import FrameworkError, NoSourceFilesError, DataQualityError, ConfigError

__all__ = [
    "Settings",
    "FrameworkError",
    "NoSourceFilesError",
    "DataQualityError",
    "ConfigError",
]
