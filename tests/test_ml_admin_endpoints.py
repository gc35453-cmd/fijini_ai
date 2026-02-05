from pathlib import Path
import sys
import os
import uuid

import pytest
from fastapi.testclient import TestClient

# Aseguramos que la raíz del proyecto esté en sys.path
BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.main import app  # noqa: E402
from backend.routers import ml_admin  # noqa: E402

client = TestClient(app)

def _nuevo_email(sufijo: str) -> str:
    return f"test_{sufijo}_{uuid.uuid4().hex}@example.com"


def _user_headers(sufijo: str) -> dict:
    email = _nuevo_email(sufijo)
    password = "Pass12345"

    resp_reg = client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _admin_headers() -> dict:
    email = _nuevo_email("ml_admin")
    password = "Pass12345"

    existing = os.getenv("ADMIN_EMAILS", "")
    os.environ["ADMIN_EMAILS"] = ",".join([v for v in [existing, email] if v])

    resp_reg = client.post("/usuarios/registro", json={"email": email, "password": password})
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = client.post("/usuarios/login", data={"username": email, "password": password})
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


_ADMIN_HEADERS = None
_USER_HEADERS = None


def admin_headers() -> dict:
    global _ADMIN_HEADERS
    if _ADMIN_HEADERS is None:
        _ADMIN_HEADERS = _admin_headers()
    return _ADMIN_HEADERS


def user_headers() -> dict:
    global _USER_HEADERS
    if _USER_HEADERS is None:
        _USER_HEADERS = _user_headers("ml_user")
    return _USER_HEADERS


# -------------------------------------------------------------------
# /ml/status
# -------------------------------------------------------------------


def test_ml_status_ok(monkeypatch):
    """
    /ml/status debe devolver ok=True cuando load_model no falla.
    """

    def fake_load_model():
        # No hace nada, solo simula que se pudo cargar
        return "modelo_fake"

    monkeypatch.setattr(ml_admin, "load_model", fake_load_model)

    resp = client.get("/ml/status", headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["ok"] is True
    assert data["model"] == "loaded"
    assert data["path"] == ml_admin.MODEL_PATH


def test_ml_status_error(monkeypatch):
    """
    /ml/status debe devolver ok=False cuando load_model lanza excepción.
    """

    def fake_load_model():
        raise RuntimeError("no se pudo cargar")

    monkeypatch.setattr(ml_admin, "load_model", fake_load_model)

    resp = client.get("/ml/status", headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["ok"] is False
    assert data["model"] == "not_loaded"
    assert "no se pudo cargar" in data["error"]
    assert data["path"] == ml_admin.MODEL_PATH


# -------------------------------------------------------------------
# /ml/predict
# -------------------------------------------------------------------


def test_ml_predict_ok(monkeypatch):
    """
    /ml/predict debe devolver probabilidades cuando el modelo responde bien.
    """

    def fake_predict_proba_from_dict(features: dict):
        assert isinstance(features, dict)
        return {"local": 0.5, "empate": 0.25, "visitante": 0.25}

    monkeypatch.setattr(ml_admin, "predict_proba_from_dict", fake_predict_proba_from_dict)

    payload = {
        "goles_local": 1.5,
        "goles_visitante": 0.8,
    }

    resp = client.post("/ml/predict", json=payload, headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["ok"] is True
    assert data["probabilidades"] == {
        "local": 0.5,
        "empate": 0.25,
        "visitante": 0.25,
    }


def test_ml_predict_error(monkeypatch):
    """
    /ml/predict debe devolver 400 si predict_proba_from_dict lanza excepción.
    """

    def fake_predict_proba_from_dict(features: dict):
        raise ValueError("features inválidos")

    monkeypatch.setattr(ml_admin, "predict_proba_from_dict", fake_predict_proba_from_dict)

    resp = client.post("/ml/predict", json={"foo": "bar"}, headers=admin_headers())
    assert resp.status_code == 400

    data = resp.json()
    assert "Error de predicción: features inválidos" in data["detail"]


# -------------------------------------------------------------------
# /ml/generate-dataset
# -------------------------------------------------------------------


def _fake_run(returncode=0, stdout="OK", stderr=""):
    """
    Helper para simular subprocess.run.
    """
    class R:
        pass

    r = R()
    r.returncode = returncode
    r.stdout = stdout
    r.stderr = stderr
    return r


def test_generate_dataset_ok(monkeypatch):
    """
    /ml/generate-dataset debe devolver ok=True si el script sale con código 0.
    """

    def fake_run(cmd, check, capture_output, text):
        # Verificamos que llame al script correcto
        assert "scripts/generate_dataset.py" in cmd
        return _fake_run(returncode=0, stdout="dataset generado")

    monkeypatch.setattr(ml_admin.subprocess, "run", fake_run)

    resp = client.post("/ml/generate-dataset", headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["ok"] is True
    assert "dataset generado" in data["stdout"]


def test_generate_dataset_error(monkeypatch):
    """
    /ml/generate-dataset debe devolver 500 si el script devuelve código != 0.
    """

    def fake_run(cmd, check, capture_output, text):
        return _fake_run(returncode=1, stderr="falló el dataset")

    monkeypatch.setattr(ml_admin.subprocess, "run", fake_run)

    resp = client.post("/ml/generate-dataset", headers=admin_headers())
    assert resp.status_code == 500

    data = resp.json()
    assert "falló el dataset" in data["detail"]


# -------------------------------------------------------------------
# /ml/train
# -------------------------------------------------------------------


def test_train_model_ok(monkeypatch):
    """
    /ml/train debe devolver ok=True si el script de entrenamiento sale 0.
    """

    def fake_run(cmd, check, capture_output, text):
        assert "scripts/train_model.py" in cmd
        return _fake_run(returncode=0, stdout="modelo entrenado")

    monkeypatch.setattr(ml_admin.subprocess, "run", fake_run)

    resp = client.post("/ml/train", headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["ok"] is True
    assert "modelo entrenado" in data["stdout"]
    assert data["model_path"] == ml_admin.MODEL_PATH


def test_train_model_error(monkeypatch):
    """
    /ml/train debe devolver 500 si el script devuelve código != 0.
    """

    def fake_run(cmd, check, capture_output, text):
        return _fake_run(returncode=1, stderr="falló el entrenamiento")

    monkeypatch.setattr(ml_admin.subprocess, "run", fake_run)

    resp = client.post("/ml/train", headers=admin_headers())
    assert resp.status_code == 500

    data = resp.json()
    assert "falló el entrenamiento" in data["detail"]


# -------------------------------------------------------------------
# /ml/reload
# -------------------------------------------------------------------


def test_reload_model_ok(monkeypatch):
    """
    /ml/reload debe devolver ok=True y reloaded=True si load_model no falla.
    """

    def fake_load_model():
        # No hace nada, solo simula recarga
        return "reloaded"

    monkeypatch.setattr(ml_admin, "load_model", fake_load_model)

    resp = client.post("/ml/reload", headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["ok"] is True
    assert data["reloaded"] is True
    assert data["path"] == ml_admin.MODEL_PATH


# -------------------------------------------------------------------
# /ml/metrics
# -------------------------------------------------------------------


def test_ml_metrics_sin_log(tmp_path, monkeypatch):
    """
    /ml/metrics debe devolver ok=False si el archivo de log no existe.
    """
    fake_log = tmp_path / "no_existe.log"
    # Aseguramos que no exista
    if fake_log.exists():
        fake_log.unlink()

    monkeypatch.setattr(ml_admin, "TRAIN_LOG", str(fake_log))

    resp = client.get("/ml/metrics", headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["ok"] is False
    assert "Aún no hay entrenamiento registrado" in data["message"]


def test_ml_metrics_ok(tmp_path, monkeypatch):
    """
    /ml/metrics debe devolver las últimas ~100 líneas del log si existe.
    """
    fake_log = tmp_path / "training_log.txt"
    # Creamos 150 líneas
    lines = [f"linea {i}" for i in range(150)]
    fake_log.write_text("\n".join(lines), encoding="utf-8")

    monkeypatch.setattr(ml_admin, "TRAIN_LOG", str(fake_log))

    resp = client.get("/ml/metrics", headers=admin_headers())
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert data["ok"] is True
    assert "lines" in data
    assert len(data["lines"]) == 100  # últimas 100
    # Debe empezar en la línea 50 y terminar en la 149
    assert data["lines"][0] == "linea 50"
    assert data["lines"][-1] == "linea 149"


def test_ml_train_requiere_auth():
    resp = client.post("/ml/train")
    assert resp.status_code == 401, resp.text


def test_ml_train_requiere_admin():
    resp = client.post("/ml/train", headers=user_headers())
    assert resp.status_code == 403, resp.text
