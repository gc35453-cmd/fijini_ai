from pathlib import Path
import sys
import uuid

import pytest
from fastapi.testclient import TestClient

# Aseguramos que la raíz del proyecto (C:\Fijini_ai_web) esté en sys.path
BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.main import app  # noqa: E402

client = TestClient(app)


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


def _nuevo_email(sufijo: str) -> str:
    """
    Genera un email único por test para evitar colisiones en la BD.
    """
    return f"test_{sufijo}_{uuid.uuid4().hex}@example.com"


def _registrar_usuario(email: str, password: str = "Pass12345"):
    """
    Usa POST /usuarios/registro para crear un usuario.
    Devuelve la Response (puede ser 200 o 400 si ya existe).
    """
    payload = {"email": email, "password": password}
    return client.post("/usuarios/registro", json=payload)


def _login_usuario(email: str, password: str = "Pass12345"):
    """
    Usa POST /usuarios/login con formulario OAuth2PasswordRequestForm.
    Devuelve la Response.
    """
    data = {"username": email, "password": password}
    return client.post("/usuarios/login", data=data)


# -------------------------------------------------------------------
# TESTS: Registro
# -------------------------------------------------------------------


def test_registro_usuario_ok():
    """
    Debe registrar un usuario nuevo y devolver datos básicos (sin password plano).
    """
    email = _nuevo_email("registro_ok")
    resp = _registrar_usuario(email)

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "id" in data
    assert data["email"] == email
    # No debe exponer hashed_password ni password
    assert "hashed_password" not in data
    assert "password" not in data


def test_registro_usuario_duplicado():
    """
    Si se intenta registrar dos veces el mismo email,
    la segunda vez debe devolver 400 "El correo ya está registrado".
    """
    email = _nuevo_email("registro_duplicado")

    # Primer intento (debería ser 200)
    resp1 = _registrar_usuario(email)
    assert resp1.status_code == 200, resp1.text

    # Segundo intento: mismo email → 400
    resp2 = _registrar_usuario(email)
    assert resp2.status_code == 400
    data2 = resp2.json()
    assert "ya está registrado" in data2["detail"]


# -------------------------------------------------------------------
# TESTS: Login
# -------------------------------------------------------------------


def test_login_ok():
    """
    Debe autenticar correctamente y devolver un access_token JWT.
    """
    email = _nuevo_email("login_ok")
    password = "MiPassSegura123"

    # Registramos primero
    resp_reg = _registrar_usuario(email, password)
    assert resp_reg.status_code == 200, resp_reg.text

    # Luego login
    resp_login = _login_usuario(email, password)
    assert resp_login.status_code == 200, resp_login.text

    data = resp_login.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert isinstance(data["access_token"], str)
    assert len(data["access_token"]) > 10


def test_login_correo_no_registrado():
    """
    Si el correo no existe en la base, debe devolver 401 con mensaje genérico.
    """
    email = _nuevo_email("login_no_reg")
    resp_login = _login_usuario(email, "CualquierPass123")

    assert resp_login.status_code == 401
    data = resp_login.json()
    assert "Credenciales inválidas" in data["detail"]


def test_login_password_incorrecta():
    """
    Si la contraseña es incorrecta, debe devolver 401 con el mismo mensaje genérico
    (no distingue email incorrecto de password incorrecto).
    """
    email = _nuevo_email("login_pass_incorrecta")
    password_real = "PassCorrecta123"

    # Registramos con una contraseña
    resp_reg = _registrar_usuario(email, password_real)
    assert resp_reg.status_code == 200, resp_reg.text

    # Intentamos login con otra
    resp_login = _login_usuario(email, "PassIncorrecta999")
    assert resp_login.status_code == 401
    data = resp_login.json()
    assert "Credenciales inválidas" in data["detail"]


# -------------------------------------------------------------------
# TESTS: /usuarios/me
# -------------------------------------------------------------------


def test_me_ok():
    """
    Con un token válido, /usuarios/me debe devolver los datos del usuario actual.
    """
    email = _nuevo_email("me_ok")
    password = "PassParaMe123"

    # Registramos y logueamos
    resp_reg = _registrar_usuario(email, password)
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = _login_usuario(email, password)
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    resp_me = client.get("/usuarios/me", headers=headers)
    assert resp_me.status_code == 200, resp_me.text

    data = resp_me.json()
    assert data["email"] == email
    assert "id" in data


def test_me_token_invalido(monkeypatch):
    """
    Si el token es inválido (verificar_token_jwt devuelve None),
    /usuarios/me debe responder 401 'Token inválido o expirado'.
    """

    # Forzamos que verificar_token_jwt devuelva None
    def fake_verificar_token_jwt(token: str):
        return None

    monkeypatch.setattr(
        "backend.deps.auth.verificar_token_jwt",
        fake_verificar_token_jwt,
    )

    headers = {"Authorization": "Bearer token_invalido"}
    resp_me = client.get("/usuarios/me", headers=headers)

    assert resp_me.status_code == 401
    data = resp_me.json()
    assert "Token inválido o expirado" in data["detail"]


def test_me_usuario_no_encontrado(monkeypatch):
    """
    Si el token es válido pero apunta a un email que no existe en la BD,
    /usuarios/me debe responder 404 'Usuario no encontrado'.
    """

    # Simulamos un token decodificado con un 'sub' que no existe
    def fake_verificar_token_jwt(token: str):
        return {"sub": "usuario_inexistente@example.com"}

    monkeypatch.setattr(
        "backend.deps.auth.verificar_token_jwt",
        fake_verificar_token_jwt,
    )

    headers = {"Authorization": "Bearer token_valido_pero_sin_usuario"}
    resp_me = client.get("/usuarios/me", headers=headers)

    assert resp_me.status_code == 404
    data = resp_me.json()
    assert "Usuario no encontrado" in data["detail"]
