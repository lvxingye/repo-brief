# Co-Authored-By: Antigravity Agent
#
# **    May you do good and not evil.
# **    May you find forgiveness for yourself and forgive others.
# **    May you share freely, never taking more than you give.

"""repo_brief: Pure-stdlib review brief generator for kernel mailing lists and repos."""

from .config import Config, load_config
from .models import FetchBundle, SearchBundle

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "Config",
    "FetchBundle",
    "SearchBundle",
    "load_config",
]
