"""pulseiq-agents: the AI framework service for Dhruv and NovaDhruv."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("pulseiq-agents")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0.0.0"
