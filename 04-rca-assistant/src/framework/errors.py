"""Framework exceptions. Clear names and messages make root causes easy to find."""


class FrameworkError(Exception):
    """Base class for errors raised on purpose by the framework."""

    category = "framework"


class ConfigError(FrameworkError):
    category = "configuration"


class NoSourceFilesError(FrameworkError):
    """Raised when the landing folder for a load date is missing or empty."""

    category = "missing_source_data"


class DataQualityError(FrameworkError):
    """Raised when a data quality rule with action 'fail' does not pass."""

    category = "data_quality"
