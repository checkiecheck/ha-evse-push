"""Make the repo root importable (custom_components package) for tests."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
