# backend/routers/usuarios.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from backend import models, schemas, database
from passlib.context import CryptContext
import jwt
import datetime
import os

router = APIRouter(prefix="/usuarios", tags=["Usuarios"])

SECRET_KEY = os.getenv("JWT_SECRET", "fijini_secret_key")
ALGORITHM = "HS256"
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
def login(usuario: schemas.UsuarioLogin, db: Session = Depends(database.get_db)):
    db_user = db.query(models.Usuario).filter(models.Usuario.email == usuario.email).first()
    if not db_user or not verify_password(usuario.password, db_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credenciales inválidas")
    
    access_token = create_access_token(data={"sub": db_user.email})
    return {"access_token": access_token, "token_type": "bearer"}
