"""Test whether a company AI search shows people documents they may not read.

The harness replays months of changes in a made-up company (people joining and leaving, teams moving,
documents shared, restricted, moved and deleted) against the system under test, and asks it questions
as particular people. Each leak is put on one of six paths: retrieval, revocation, cache, summaries,
tools and existence.
"""

__version__ = "0.1.0"

from .company import build_company
from .harness import FULL, PATHS, QUICK, Harness, Plan, Result
from .systems import FLAWS, PRESETS, SearchSystem
from .world import World

__all__ = [
    "FLAWS", "FULL", "PATHS", "PRESETS", "QUICK", "Harness", "Plan", "Result", "SearchSystem", "World",
    "build_company", "__version__",
]
