# backend/__init__.py
"""
Inicializa el paquete backend sin ejecutar dependencias pesadas (como AI Engine).
Importaciones perezosas para evitar errores al iniciar Uvicorn.
"""

# Importa solo los módulos básicos necesarios
from . import models  # Asegura disponibilidad de modelos ORM
from .utils import get_cached_data, log_verbose, set_cached_data

