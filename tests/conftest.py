# tests/conftest.py
import os
from pathlib import Path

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
    os.environ.setdefault("ML_ENABLED", "false")
