"""Pytest configuration for the Commio backend.

Ensures the backend directory is importable (matching how ``main.py`` imports
``agents.*`` and ``utils.*``) without requiring an editable install.
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
