from pathlib import Path
import sys
import uuid

import pytest

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))


def _nuevo_email(sufijo: str) -> str:
    """
    Genera un email único por test para evitar colisiones en la BD.
    """
    return f"test_{sufijo}_{uuid.uuid4().hex}@example.com"


def _registrar_usuario(client, email: str, password: str = "Pass12345"):
    """
    Usa POST /usuarios/registro para crear un usuario.
    Devuelve la Response (puede ser 200 o 400 si ya existe).
    """
    payload = {"email": email, "password": password}
    return client.post("/usuarios/registro", json=payload)


def _login_usuario(client, email: str, password: str = "Pass12345"):
    """
    Usa POST /usuarios/login con formulario OAuth2PasswordRequestForm.
    Devuelve la Response.
    """
    data = {"username": email, "password": password}
    return client.post("/usuarios/login", data=data)


# -------------------------------------------------------------------
# TESTS: Registro
# -------------------------------------------------------------------


def test_registro_usuario_ok(client):
    """
    Debe registrar un usuario nuevo y devolver datos básicos (sin password plano).
    """
    email = _nuevo_email("registro_ok")
    resp = _registrar_usuario(client, email)

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "id" in data
    assert data["email"] == email
    assert "hashed_password" not in data
    assert "password" not in data


def test_registro_usuario_duplicado(client):
    """
    Si se intenta registrar dos veces el mismo email,
    la segunda vez debe devolver 400 "El correo ya está registrado".
    """
    email = _nuevo_email("registro_duplicado")

    resp1 = _registrar_usuario(client, email)
    assert resp1.status_code == 200, resp1.text

    resp2 = _registrar_usuario(client, email)
    assert resp2.status_code == 400
    data2 = resp2.json()
    assert "ya está registrado" in data2["detail"]


def test_registro_password_too_short(client):
    """Registration with a password shorter than 8 characters must return 422."""
    email = _nuevo_email("registro_short_pw")
    resp = _registrar_usuario(client, email, "Short1")
    assert resp.status_code == 422, resp.text


def test_registro_password_min_length_accepted(client):
    """Registration with exactly 8 characters must succeed."""
    email = _nuevo_email("registro_min_pw")
    resp = _registrar_usuario(client, email, "Exactly8")
    assert resp.status_code == 200, resp.text


# -------------------------------------------------------------------
# TESTS: Login
# -------------------------------------------------------------------


def test_login_ok(client):
    """
    Debe autenticar correctamente y devolver un access_token JWT.
    """
    email = _nuevo_email("login_ok")
    password = "MiPassSegura123"

    resp_reg = _registrar_usuario(client, email, password)
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = _login_usuario(client, email, password)
    assert resp_login.status_code == 200, resp_login.text

    data = resp_login.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert isinstance(data["access_token"], str)
    assert len(data["access_token"]) > 10


def test_login_correo_no_registrado(client):
    """
    Si el correo no existe en la base, debe devolver 401 con mensaje genérico.
    """
    email = _nuevo_email("login_no_reg")
    resp_login = _login_usuario(client, email, "CualquierPass123")

    assert resp_login.status_code == 401
    data = resp_login.json()
    assert "Credenciales inválidas" in data["detail"]


def test_login_password_incorrecta(client):
    """
    Si la contraseña es incorrecta, debe devolver 401 con el mismo mensaje genérico
    (no distingue email incorrecto de password incorrecto).
    """
    email = _nuevo_email("login_pass_incorrecta")
    password_real = "PassCorrecta123"

    resp_reg = _registrar_usuario(client, email, password_real)
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = _login_usuario(client, email, "PassIncorrecta999")
    assert resp_login.status_code == 401
    data = resp_login.json()
    assert "Credenciales inválidas" in data["detail"]


def test_login_email_case_insensitive(client):
    """Login must accept the same email regardless of casing."""
    email = _nuevo_email("login_casefold")
    password = "PassCaseFold123"

    resp_reg = _registrar_usuario(client, email.upper(), password)
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = _login_usuario(client, email.lower(), password)
    assert resp_login.status_code == 200, resp_login.text


def test_login_password_trim_matches_registration(client):
    """Login trims surrounding password whitespace to match registration semantics."""
    email = _nuevo_email("login_trimmed_password")
    password = "PassTrim123"

    resp_reg = _registrar_usuario(client, email, f"  {password}  ")
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = _login_usuario(client, email, f"  {password}  ")
    assert resp_login.status_code == 200, resp_login.text


def test_registro_email_duplicado_case_insensitive(client):
    """Registration must reject the same email with different casing."""
    email = _nuevo_email("registro_casefold")

    resp1 = _registrar_usuario(client, email.upper())
    assert resp1.status_code == 200, resp1.text

    resp2 = _registrar_usuario(client, email.lower())
    assert resp2.status_code == 400, resp2.text
    data2 = resp2.json()
    assert "ya está registrado" in data2["detail"]


# -------------------------------------------------------------------
# TESTS: /usuarios/me
# -------------------------------------------------------------------


def test_me_ok(client):
    """
    Con un token válido, /usuarios/me debe devolver los datos del usuario actual.
    """
    email = _nuevo_email("me_ok")
    password = "PassParaMe123"

    resp_reg = _registrar_usuario(client, email, password)
    assert resp_reg.status_code == 200, resp_reg.text

    resp_login = _login_usuario(client, email, password)
    assert resp_login.status_code == 200, resp_login.text

    token = resp_login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    resp_me = client.get("/usuarios/me", headers=headers)
    assert resp_me.status_code == 200, resp_me.text

    data = resp_me.json()
    assert data["email"] == email
    assert "id" in data


def test_me_token_invalido(monkeypatch, client):
    """
    Si el token es inválido (verificar_token_jwt devuelve None),
    /usuarios/me debe responder 401 'Token inválido o expirado'.
    """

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


def test_me_usuario_no_encontrado(monkeypatch, client):
    """
    Si el token es válido pero apunta a un email que no existe en la BD,
    /usuarios/me debe responder 404 'Usuario no encontrado'.
    """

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


def test_login_inactive_user_returns_403():
    """Deactivated user must be rejected at login with 403."""
    from unittest.mock import MagicMock

    from fastapi import HTTPException

    from backend.routers.usuarios import hash_password, login

    password = "PassSegura123"

    mock_user = MagicMock()
    mock_user.is_active = False
    mock_user.email = "inactive@example.com"
    mock_user.hashed_password = hash_password(password)

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = mock_user

    mock_form = MagicMock()
    mock_form.username = "inactive@example.com"
    mock_form.password = password

    with pytest.raises(HTTPException) as exc_info:
        login(mock_form, mock_db)

    assert exc_info.value.status_code == 403
    assert "Usuario inactivo" in exc_info.value.detail
