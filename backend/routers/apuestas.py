# backend/routers/apuestas.py
from fastapi import APIRouter, HTTPException
import random

router = APIRouter(prefix="/apuestas", tags=["Apuestas"])

@router.get("/recomendar")
def recomendar_apuestas():
    # Respuesta simulada
    apuestas_simuladas = [
        {"partido": "Boca Juniors vs River Plate", "apuesta": "Más de 2.5 goles", "probabilidad": 0.72},
        {"partido": "Real Madrid vs Barcelona", "apuesta": "Ambos marcan", "probabilidad": 0.68},
        {"partido": "Liverpool vs Arsenal", "apuesta": "Liverpool gana", "probabilidad": 0.61},
    ]
    return random.sample(apuestas_simuladas, k=2)
