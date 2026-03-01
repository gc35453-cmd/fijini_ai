from __future__ import annotations

import os

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Usuario
from backend.utils import verificar_token_jwt

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/usuarios/login")


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> Usuario:
    payload = verificar_token_jwt(token)

    # Algunos tests pueden simular que verificar_token_jwt devuelva None
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        )

    email = payload.get("sub")
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        )

    usuario = db.query(Usuario).filter(Usuario.email == email).first()
    if not usuario:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado",
        )

    if not usuario.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Usuario inactivo",
        )

    return usuario


def require_admin(usuario: Usuario = Depends(get_current_user)) -> Usuario:
    """Enforce admin access via the ADMIN_EMAILS environment variable.

    Design rationale: admin is determined by a comma-separated email allowlist
    in the environment rather than a database column.  This is intentional for
    the current single-team scale — it avoids migration complexity and keeps
    admin grants auditable in deployment config.  The allowlist is re-parsed on
    every request (no caching) which is acceptable for a small list.

    Limitation: changing admins requires an env redeploy.  If multi-tenant or
    runtime admin management is needed, migrate to a DB-backed role column.
    """
    raw = os.getenv("ADMIN_EMAILS", "")
    allowlist = {
        email.strip().lower()
        for email in raw.split(",")
        if isinstance(email, str) and email.strip()
    }

    if usuario.email.strip().lower() not in allowlist:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requiere permisos de administrador",
        )

    return usuario

