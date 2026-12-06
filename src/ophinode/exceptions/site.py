class InvalidConfigurationError(Exception):
    pass

class RootPathUndefinedError(InvalidConfigurationError):
    pass

class NoCurrentPageError(Exception):
    pass

class ExportPathCollisionError(Exception):
    pass

class DependencyCycleError(Exception):
    pass

class UnknownDependencyGroupError(ValueError):
    pass

class InvalidExportPathError(ValueError):
    """An exported file would be written outside the export root."""
    pass

class LayoutUndefinedError(InvalidConfigurationError):
    """No layout could be found for a page."""
    pass

class WorkerExceptionError(RuntimeError):
    """Stands in for an exception that could not leave a worker process.

    Its message names the type and message of the original exception,
    and its cause holds the traceback from the worker.
    """
    pass
