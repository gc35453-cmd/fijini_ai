# 🤖 Fijini.ai - Inteligencia Artificial para Predicción Deportiva

[![Version](https://img.shields.io/badge/version-1.0.0-blue.svg)](https://github.com/tu-usuario/fijini-ai)
[![Python](https://img.shields.io/badge/python-3.9+-green.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.104+-teal.svg)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/license-MIT-orange.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-passing-brightgreen.svg)]()

> **Fijini.ai** es una inteligencia artificial predictiva diseñada para analizar partidos de fútbol, evaluar cuotas de apuestas y tomar decisiones óptimas de inversión deportiva de manera autónoma, precisa y autoaprendente.

---

## 📋 Tabla de Contenidos

- [Características](#-características)
- [Arquitectura](#-arquitectura)
- [Instalación](#-instalación)
- [Uso](#-uso)
- [API Endpoints](#-api-endpoints)
- [Testing](#-testing)
- [Roadmap](#-roadmap)
- [Contribución](#-contribución)

---

## ✨ Características

### ✅ Implementadas (v1.0)

- **Análisis IA simulado** con cálculo de probabilidades
- **Gestión de usuarios** con autenticación segura (bcrypt)
- **Persistencia automática** en SQLite
- **Historial completo** con filtros y paginación
- **Exportación** en CSV y JSON
- **Estadísticas globales** del sistema
- **API REST completa** con FastAPI
- **Documentación automática** con Swagger/OpenAPI

### 🚧 Próximamente (v2.0)

- Motor de IA real con modelos ML (XGBoost, Redes Neuronales)
- Integración con API-Football / SofaScore
- Scraper automatizado de estadísticas
- Bot de apuestas automáticas
- Dashboard web interactivo
- Backtesting de estrategias

---

## 🏗️ Arquitectura

```
Fijini_ai_web/
├── backend/
│   ├── __init__.py
│   ├── main.py              # Punto de entrada FastAPI
│   ├── ai_engine.py         # Motor de análisis IA
│   ├── database.py          # Configuración SQLAlchemy
│   ├── models.py            # Modelos ORM
│   ├── schemas.py           # Schemas Pydantic
│   ├── utils.py             # Utilidades
│   └── routers/
│       ├── usuarios.py      # Autenticación
│       ├── partidos.py      # Análisis de partidos
│       ├── apuestas.py      # Recomendaciones
│       ├── estadisticas.py  # Datos históricos
│       ├── analisis.py      # Gestión de análisis
│       └── system.py        # Health check
├── database/
│   └── fijini.db            # Base de datos SQLite
├── tests/
│   └── test_analisis.py     # Suite de tests
├── scripts/
│   ├── init_db.py           # Inicialización DB
│   └── update_db.py         # Migraciones
├── requirements.txt
└── README.md
```

---

## 🚀 Instalación

### Requisitos Previos

- Python 3.9 o superior
- pip (gestor de paquetes)
- Git

### Paso 1: Clonar el Repositorio

```bash
git clone https://github.com/tu-usuario/fijini-ai.git
cd fijini-ai
```

### Paso 2: Crear Entorno Virtual

```bash
python -m venv venv

# Windows
venv\Scripts\activate

# Linux/Mac
source venv/bin/activate
```

### Paso 3: Instalar Dependencias

```bash
pip install -r requirements.txt
```

### Paso 4: Inicializar Base de Datos

```bash
python scripts/init_db.py
```

### Paso 5: Ejecutar el Servidor

```bash
uvicorn backend.main:app --reload
```

El servidor estará disponible en: `http://localhost:8000`

---

## 💻 Uso

### Documentación Interactiva

Accede a la documentación automática en:

- **Swagger UI**: `http://localhost:8000/docs`
- **ReDoc**: `http://localhost:8000/redoc`

### Ejemplos Rápidos

#### 1. Registrar Usuario

```bash
curl -X POST "http://localhost:8000/usuarios/registro" \
  -H "Content-Type: application/json" \
  -d '{
    "username": "tu_usuario",
    "password": "tu_contraseña",
    "email": "tu@email.com"
  }'
```

#### 2. Analizar un Partido

```bash
curl -X POST "http://localhost:8000/partidos/analizar" \
  -H "Content-Type: application/json" \
  -d '{
    "equipo_local": "Real Madrid",
    "equipo_visitante": "Barcelona",
    "liga": "La Liga",
    "fecha": "2025-11-05T20:00:00"
  }'
```

**Respuesta:**
```json
{
  "id": 1,
  "equipo_local": "Real Madrid",
  "equipo_visitante": "Barcelona",
  "probabilidad_local": 0.45,
  "probabilidad_empate": 0.30,
  "probabilidad_visitante": 0.25,
  "confianza": 0.78,
  "kelly_stake": 0.05,
  "recomendacion": "Apostar a victoria local"
}
```

#### 3. Consultar Historial

```bash
curl "http://localhost:8000/analisis/historial?equipo=Barcelona&page=1&page_size=10"
```

#### 4. Exportar Análisis

```bash
# CSV
curl "http://localhost:8000/analisis/exportar?formato=csv" -o analisis.csv

# JSON
curl "http://localhost:8000/analisis/exportar?formato=json" > analisis.json
```

---

## 📡 API Endpoints

### 🏥 Sistema

| Método | Endpoint | Descripción |
|--------|----------|-------------|
| `GET` | `/system/health` | Estado del sistema |
| `GET` | `/system/info` | Información general |
| `GET` | `/system/db/tables` | Lista de tablas |

### 👤 Usuarios

| Método | Endpoint | Descripción |
|--------|----------|-------------|
| `POST` | `/usuarios/registro` | Crear usuario |
| `POST` | `/usuarios/login` | Autenticación |

### ⚽ Partidos

| Método | Endpoint | Descripción |
|--------|----------|-------------|
| `POST` | `/partidos/analizar` | Analizar partido |
| `GET` | `/partidos/{id}` | Detalle de partido |

### 📊 Análisis

| Método | Endpoint | Descripción |
|--------|----------|-------------|
| `GET` | `/analisis/historial` | Lista paginada |
| `GET` | `/analisis/{id}` | Detalle completo |
| `DELETE` | `/analisis/{id}` | Eliminar análisis |
| `DELETE` | `/analisis/bulk` | Eliminación masiva |
| `GET` | `/analisis/exportar` | Exportar CSV/JSON |
| `GET` | `/analisis/stats/resumen` | Estadísticas globales |

### 🎯 Apuestas

| Método | Endpoint | Descripción |
|--------|----------|-------------|
| `GET` | `/apuestas/recomendar` | Obtener recomendaciones |

### 📈 Estadísticas

| Método | Endpoint | Descripción |
|--------|----------|-------------|
| `POST` | `/estadisticas/partidos` | Guardar estadísticas |
| `GET` | `/estadisticas/partidos` | Listar estadísticas |

---

## 🧪 Testing

### Ejecutar Tests Completos

```bash
pytest tests/ -v
```

### Tests por Módulo

```bash
# Solo tests de análisis
pytest tests/test_analisis.py -v

# Con cobertura
pytest tests/ --cov=backend --cov-report=html
```

### Tests Individuales

```bash
# Test específico
pytest tests/test_analisis.py::test_obtener_analisis_detalle_existente -v
```

---

## 📊 Estadísticas del Proyecto

```
📁 Archivos:     25+
📝 Líneas:       5000+
🧪 Tests:        30+
📡 Endpoints:    20+
💾 Tablas DB:    8
```

---

## 🗺️ Roadmap

### ✅ Fase 1: Backend Estable (COMPLETADO)

- [x] API REST modular
- [x] Base de datos funcional
- [x] IA simulada operativa
- [x] Sistema de autenticación
- [x] Tests unitarios

### 🔄 Fase 2: IA Real (En Planificación)

- [ ] Integración API-Football
- [ ] Entrenamiento modelos ML
- [ ] Pipeline de datos históricos
- [ ] Feature engineering
- [ ] Backtesting framework

### 🚀 Fase 3: Automatización (Futuro)

- [ ] Bot de apuestas automáticas
- [ ] Integración casas de apuestas
- [ ] Sistema de notificaciones
- [ ] Gestión de bankroll

### 🌐 Fase 4: Plataforma Web (Futuro)

- [ ] Dashboard interactivo
- [ ] Visualizaciones en tiempo real
- [ ] Panel de control de usuario
- [ ] Modo multijugador

---

## 🔧 Configuración Avanzada

### Variables de Entorno

Crea un archivo `.env`:

```env
DATABASE_URL=sqlite:///./database/fijini.db
SECRET_KEY=tu_clave_secreta_aqui
API_FOOTBALL_KEY=tu_api_key
DEBUG=True
```

### Configuración de Producción

```bash
# Instalar dependencias de producción
pip install gunicorn

# Ejecutar con Gunicorn
gunicorn backend.main:app -w 4 -k uvicorn.workers.UvicornWorker
```

---

## 🤝 Contribución

¡Las contribuciones son bienvenidas! Por favor:

1. Fork el proyecto
2. Crea una rama (`git checkout -b feature/nueva-funcionalidad`)
3. Commit tus cambios (`git commit -m 'Agregar nueva funcionalidad'`)
4. Push a la rama (`git push origin feature/nueva-funcionalidad`)
5. Abre un Pull Request

---

## 📄 Licencia

Este proyecto está bajo la Licencia MIT. Ver archivo `LICENSE` para más detalles.

---

## 👨‍💻 Autor

**Tu Nombre**
- GitHub: [@tu-usuario](https://github.com/tu-usuario)
- Email: tu@email.com

---

## 🙏 Agradecimientos

- [FastAPI](https://fastapi.tiangolo.com/) - Framework web
- [SQLAlchemy](https://www.sqlalchemy.org/) - ORM
- [API-Football](https://www.api-football.com/) - Datos deportivos

---

## 📞 Soporte

¿Problemas o preguntas?

- 📧 Email: soporte@fijini.ai
- 💬 Discord: [Únete a la comunidad](#)
- 📚 Wiki: [Documentación completa](#)

---

<div align="center">

**⚡ Desarrollado con FastAPI y ❤️**

[Reportar Bug](https://github.com/tu-usuario/fijini-ai/issues) · [Solicitar Feature](https://github.com/tu-usuario/fijini-ai/issues) · [Documentación](https://docs.fijini.ai)

</div>