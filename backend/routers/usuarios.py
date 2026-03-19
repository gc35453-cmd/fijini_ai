# backend/routers/usuarios.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from passlib.context import CryptContext
from fastapi.security import OAuth2PasswordRequestForm
from backend import database, models, schemas
from backend.utils import crear_token_jwt
from backend.deps.auth import get_current_user

router = APIRouter(prefix="/usuarios", tags=["Usuarios"])
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# --- Utilidades internas ---
def hash_password(password: str) -> str:
    """
    Hashea una contraseña con bcrypt.
    Bcrypt no admite contraseñas de más de 72 bytes.
    """
    if not isinstance(password, str):
        password = str(password)

    password = password.strip()

    # 🔒 Rechazamos si excede el límite de bcrypt (evita truncado silencioso)
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contraseña supera el límite de 72 bytes de bcrypt. Usa una contraseña más corta.",
        )

    return pwd_context.hash(password)

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)


def normalize_login_email(value: str) -> str:
    return str(value).strip().lower()


def normalize_login_password(value: str) -> str:
    return str(value).strip()

# --- Rutas ---
@router.post("/registro", response_model=schemas.UsuarioResponse)
def registrar_usuario(usuario: schemas.UsuarioCreate, db: Session = Depends(database.get_db)):
    normalized_email = normalize_login_email(usuario.email)
    if db.query(models.Usuario).filter(func.lower(models.Usuario.email) == normalized_email).first():
        raise HTTPException(status_code=400, detail="El correo ya está registrado")
    
    nuevo_usuario = models.Usuario(
        email=normalized_email,
        hashed_password=hash_password(usuario.password)
    )
    db.add(nuevo_usuario)
    db.commit()
    db.refresh(nuevo_usuario)
    return nuevo_usuario

@router.post("/login", response_model=schemas.TokenResponse)
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(database.get_db)
):
    """
    Autentica al usuario usando OAuth2PasswordRequestForm.
    """
    normalized_email = normalize_login_email(form_data.username)
    normalized_password = normalize_login_password(form_data.password)
    db_user = (
        db.query(models.Usuario)
        .filter(func.lower(models.Usuario.email) == normalized_email)
        .first()
    )
    if not db_user or not verify_password(normalized_password, db_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credenciales inválidas")

    if not db_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Usuario inactivo",
        )

    # 🔑 Generar token con la función oficial de utils
    access_token = crear_token_jwt({"sub": db_user.email})

    return {"access_token": access_token, "token_type": "bearer"}


@router.get(
    "/me",
    response_model=schemas.UsuarioOut,
    summary="Leer Usuario Actual",
    tags=["Usuarios"],
)
def leer_usuario_actual(
    usuario: models.Usuario = Depends(get_current_user),
):
    """
    Devuelve la información del usuario actualmente autenticado.
    Requiere un token JWT válido obtenido desde `/usuarios/login`.
    """
    return usuario
