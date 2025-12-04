# backend/routers/usuarios.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from passlib.context import CryptContext
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from backend import database, models, schemas
from backend.utils import verificar_token_jwt, crear_token_jwt

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="usuarios/login")
router = APIRouter(prefix="/usuarios", tags=["Usuarios"])
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# --- Utilidades internas ---
def hash_password(password: str) -> str:
    """
    Hashea una contraseña con bcrypt.
    Bcrypt no admite contraseñas de más de 72 bytes, por eso se trunca si es necesario.
    """
    if not isinstance(password, str):
        password = str(password)

    password = password.strip()

    # 🔧 Truncamos si excede el límite de bcrypt
    if len(password.encode("utf-8")) > 72:
        password = password[:72]

    return pwd_context.hash(password)

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

# --- Rutas ---
@router.post("/registro", response_model=schemas.UsuarioResponse)
def registrar_usuario(usuario: schemas.UsuarioCreate, db: Session = Depends(database.get_db)):
    if db.query(models.Usuario).filter(models.Usuario.email == usuario.email).first():
        raise HTTPException(status_code=400, detail="El correo ya está registrado")
    
    nuevo_usuario = models.Usuario(
        email=usuario.email,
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
    db_user = db.query(models.Usuario).filter(models.Usuario.email == form_data.username).first()
    if not db_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Correo no registrado")

    if not verify_password(form_data.password, db_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Contraseña incorrecta")

    # 🔑 Generar token con la función oficial de utils
    access_token = crear_token_jwt({"sub": db_user.email})

    return {"access_token": access_token, "token_type": "bearer"}

# Dependencia que obtiene el usuario actual desde el token
def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(database.get_db)
):
    """
    Extrae el usuario actual desde el token Bearer enviado en el header Authorization.
    """
    # Puede lanzar HTTPException (401) si el token está corrupto/expirado
    payload = verificar_token_jwt(token)

    # En los tests se simula que verificar_token_jwt devuelva None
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

    usuario = db.query(models.Usuario).filter(models.Usuario.email == email).first()
    if not usuario:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado",
        )

    return usuario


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
