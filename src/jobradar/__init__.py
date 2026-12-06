"""Job Radar: remote job ads in, skill gaps out."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("job-radar")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0.0.0+unknown"
