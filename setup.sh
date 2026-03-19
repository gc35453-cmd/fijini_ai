#!/bin/bash

# =============================================================================
# 🚀 Avenor.ai - Script de Instalación Automática
# =============================================================================
# Este script configura el entorno completo de Avenor.ai
# Uso: bash setup.sh [opciones]
# Opciones:
#   --dev       : Configuración para desarrollo
#   --prod      : Configuración para producción
#   --test      : Solo ejecutar tests
#   --no-tests  : Instalar sin ejecutar tests
# =============================================================================

set -e  # Detener en caso de error

# Colores para output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # Sin color

# Funciones de logging
log_info() {
    echo -e "${BLUE}ℹ️  $1${NC}"
}

log_success() {
    echo -e "${GREEN}✅ $1${NC}"
}

log_warning() {
    echo -e "${YELLOW}⚠️  $1${NC}"
}

log_error() {
    echo -e "${RED}❌ $1${NC}"
}

# Banner
echo -e "${BLUE}"
cat << "EOF"
  _____ _  _ _       _            _ 
 |  ___(_)(_|_)_ __ (_)      __ _(_)
 | |_  | || | | '_ \| |     / _` | |
 |  _| | || | | | | | |  _ | (_| | |
 |_|   |_|/ |_|_| |_|_| (_) \__,_|_|
        |__/                         
     Instalación Automática v1.0
EOF
echo -e "${NC}"

# =============================================================================
# Detectar modo de instalación
# =============================================================================

MODE="dev"
if [ "$1" == "--prod" ]; then
    MODE="prod"
    log_info "Modo: PRODUCCIÓN"
elif [ "$1" == "--test" ]; then
    MODE="test"
    log_info "Modo: TESTING ÚNICAMENTE"
else
    log_info "Modo: DESARROLLO"
fi

# =============================================================================
# Verificar requisitos
# =============================================================================

log_info "Verificando requisitos del sistema..."

# Python
if ! command -v python3 &> /dev/null; then
    log_error "Python 3 no está instalado"
    exit 1
fi

PYTHON_VERSION=$(python3 --version | cut -d' ' -f2 | cut -d'.' -f1,2)
log_success "Python $PYTHON_VERSION detectado"

# pip
if ! command -v pip3 &> /dev/null; then
    log_error "pip no está instalado"
    exit 1
fi
log_success "pip detectado"

# Git (opcional)
if command -v git &> /dev/null; then
    log_success "Git detectado"
else
    log_warning "Git no detectado (opcional)"
fi

# =============================================================================
# Crear estructura de carpetas
# =============================================================================

log_info "Creando estructura de carpetas..."

mkdir -p backend/routers
mkdir -p database
mkdir -p scripts
mkdir -p tests
mkdir -p logs

log_success "Estructura de carpetas creada"

# =============================================================================
# Configurar entorno virtual
# =============================================================================

if [ "$MODE" != "test" ]; then
    log_info "Configurando entorno virtual..."

    if [ -d "venv" ]; then
        log_warning "Entorno virtual existente detectado"
        read -p "¿Desea recrearlo? (s/N): " -n 1 -r
        echo
        if [[ $REPLY =~ ^[Ss]$ ]]; then
            rm -rf venv
            python3 -m venv venv
        fi
    else
        python3 -m venv venv
    fi

    # Activar entorno virtual
    if [ -f "venv/bin/activate" ]; then
        source venv/bin/activate
    elif [ -f "venv/Scripts/activate" ]; then
        source venv/Scripts/activate
    else
        log_error "No se pudo activar el entorno virtual"
        exit 1
    fi

    log_success "Entorno virtual configurado"

    # =============================================================================
    # Instalar dependencias
    # =============================================================================

    log_info "Instalando dependencias..."

    if [ "$MODE" == "prod" ]; then
        pip install --upgrade pip
        pip install -r requirements.txt --no-cache-dir
    else
        pip install --upgrade pip
        pip install -r requirements.txt
        pip install pytest pytest-cov black flake8 # Herramientas de desarrollo
    fi

    log_success "Dependencias instaladas"
fi

# =============================================================================
# Configurar variables de entorno
# =============================================================================

if [ ! -f ".env" ] && [ "$MODE" != "test" ]; then
    log_info "Creando archivo .env..."
    
    cat > .env << EOF
# Avenor.ai - Configuración
DATABASE_URL=sqlite:///./database/avenor.db
SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
DEBUG=$([ "$MODE" == "dev" ] && echo "True" || echo "False")
API_FOOTBALL_KEY=your_api_key_here

# Configuración del servidor
HOST=0.0.0.0
PORT=8000
EOF

    log_success "Archivo .env creado"
else
    log_warning "Archivo .env ya existe (no se sobrescribió)"
fi

# =============================================================================
# Inicializar base de datos
# =============================================================================

if [ "$MODE" != "test" ]; then
    log_info "Inicializando base de datos..."

    if [ -f "scripts/init_db.py" ]; then
        python scripts/init_db.py
        log_success "Base de datos inicializada"
    else
        log_warning "Script init_db.py no encontrado"
    fi
fi

# =============================================================================
# Ejecutar tests
# =============================================================================

if [ "$MODE" == "test" ] || [ "$MODE" == "dev" ]; then
    log_info "Ejecutando tests..."
    
    if [ -d "tests" ]; then
        pytest tests/ -v --tb=short
        log_success "Tests completados"
    else
        log_warning "Directorio tests/ no encontrado"
    fi
fi

# =============================================================================
# Crear script de inicio
# =============================================================================

if [ "$MODE" != "test" ]; then
    log_info "Creando script de inicio..."

    cat > start.sh << 'EOF'
#!/bin/bash
source venv/bin/activate 2>/dev/null || source venv/Scripts/activate
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
EOF

    chmod +x start.sh
    log_success "Script start.sh creado"
fi

# =============================================================================
# Resumen final
# =============================================================================

echo ""
echo -e "${GREEN}╔═══════════════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║                 ✅ INSTALACIÓN COMPLETADA                 ║${NC}"
echo -e "${GREEN}╚═══════════════════════════════════════════════════════════╝${NC}"
echo ""

if [ "$MODE" != "test" ]; then
    echo -e "${BLUE}📌 Próximos pasos:${NC}"
    echo ""
    echo "1️⃣  Activar entorno virtual:"
    echo "   source venv/bin/activate"
    echo ""
    echo "2️⃣  Iniciar servidor:"
    echo "   ./start.sh"
    echo "   O manualmente:"
    echo "   uvicorn backend.main:app --reload"
    echo ""
    echo "3️⃣  Acceder a la documentación:"
    echo "   http://localhost:8000/docs"
    echo ""
    echo "4️⃣  Verificar estado del sistema:"
    echo "   curl http://localhost:8000/system/health"
    echo ""
fi

if [ "$MODE" == "dev" ]; then
    echo -e "${YELLOW}🔧 Herramientas de desarrollo instaladas:${NC}"
    echo "   - pytest (testing)"
    echo "   - black (formateo)"
    echo "   - flake8 (linting)"
    echo ""
fi

echo -e "${GREEN}🎉 ¡Avenor.ai está listo!${NC}"
echo ""

# =============================================================================
# Información adicional
# =============================================================================

if [ "$MODE" == "prod" ]; then
    log_warning "RECORDATORIO PARA PRODUCCIÓN:"
    echo "   1. Cambiar SECRET_KEY en .env"
    echo "   2. Configurar API_FOOTBALL_KEY"
    echo "   3. Revisar configuración de firewall"
    echo "   4. Configurar HTTPS/SSL"
    echo "   5. Implementar backup de base de datos"
fi

exit 0