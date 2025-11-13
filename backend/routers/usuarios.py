# backend/routers/usuarios.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from passlib.context import CryptContext
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from backend import database, models, schemas
from backend.utils import verificar_token_jwt
import jwt, datetime, os

SECRET_KEY = os.getenv("SECRET_KEY", "fijini_secret_key")
ALGORITHM = os.getenv("ALGORITHM", "HS256")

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

def create_access_token(data: dict, expires_delta: int = 60):
    to_encode = data.copy()
    expire = datetime.datetime.utcnow() + datetime.timedelta(minutes=expires_delta)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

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
    Swagger (Authorize) y clientes externos envían los datos como formulario.
    """
    # Buscar el usuario por email (Swagger usa 'username')
    db_user = db.query(models.Usuario).filter(models.Usuario.email == form_data.username).first()
    if not db_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Correo no registrado")

    # Verificar contraseña
    if not verify_password(form_data.password, db_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Contraseña incorrecta")

    # Generar token
    access_token = create_access_token(data={"sub": db_user.email})
    return {"access_token": access_token, "token_type": "bearer"}

# Dependencia que obtiene el usuario actual desde el token
def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(database.get_db)
):
    """
    Extrae el usuario actual desde el token Bearer enviado en el header Authorization.
    """
    payload = verificar_token_jwt(token)
    usuario = db.query(models.Usuario).filter(models.Usuario.email == payload["sub"]).first()
    if not usuario:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o usuario no encontrado",
        )
    return usuario

@router.get("/me", response_model=schemas.UsuarioOut, summary="Leer Usuario Actual", tags=["Usuarios"])
def leer_usuario_actual(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(database.get_db)
):
    """
    Devuelve la información del usuario actualmente autenticado.
    Requiere un token JWT válido obtenido desde `/usuarios/login`.
    """
    payload = verificar_token_jwt(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        )

    email = payload.get("sub")
    usuario = db.query(models.Usuario).filter(models.Usuario.email == email).first()

    if not usuario:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado",
        )

    return usuario