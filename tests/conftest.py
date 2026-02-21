# tests/conftest.py
import os
import sys
from pathlib import Path

# Ensure the project root is on sys.path so "import backend" always works,
# regardless of how/where pytest is invoked.
_PROJECT_ROOT = str(Path(__file__).resolve().parents[1])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


def pytest_configure():
    # Cargar .env si existe (opcional)
    try:
        from dotenv import load_dotenv
        root = Path(__file__).resolve().parents[1]
        load_dotenv(root / ".env", override=False)
    except Exception:
        pass

    # Garantizar variables mínimas para que el import no explote
    os.environ.setdefault("SECRET_KEY", "test-secret-key")
    os.environ.setdefault("ML_ENABLED", "true")
