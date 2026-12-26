"""Agent Lens analyzes AI agent behavior, evaluates rules and helps improve workflows."""
from pathlib import Path

__version__ = "0.11.0rc1"

# Wheels bundle the examples and evaluation suite under the package.
DATA_ROOT = Path(__file__).resolve().parent / "_data"
if not DATA_ROOT.is_dir():
    DATA_ROOT = DATA_ROOT.parent.parent
