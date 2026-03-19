#!/usr/bin/env python
"""Generate docs/AUDITORIA_TECNICA.md — deterministic projection of codebase state.

Uses Python's ast module to extract constants, function signatures, class
definitions, FastAPI routes, environment variables, and CREATE TABLE statements
directly from the source code.  Static sections (diagrams, formulas, vulnerability
matrix) are embedded as templates that reference extracted symbols.

Usage::

    .venv/bin/python scripts/generate_audit_doc.py
"""
from __future__ import annotations

import ast
import json
import os
import re
import textwrap
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND = PROJECT_ROOT / "backend"
SCRIPTS = PROJECT_ROOT / "scripts"
FRONTEND = PROJECT_ROOT / "frontend"
OUTPUT = PROJECT_ROOT / "docs" / "AUDITORIA_TECNICA.md"

# =========================================================================
# AST EXTRACTORS
# =========================================================================

def _parse_file(filepath: Path) -> ast.Module:
    return ast.parse(filepath.read_text(encoding="utf-8"), filename=str(filepath))


def _unparse_node(node: ast.expr) -> str:
    """Best-effort source representation of an AST expression."""
    try:
        return ast.unparse(node)
    except Exception:
        return "..."


def _is_upper_name(name: str) -> bool:
    return name == name.upper() and not name.startswith("_") and len(name) > 1


# --- Constants -----------------------------------------------------------

def extract_constants(filepath: Path) -> Dict[str, Any]:
    """Extract UPPER_CASE module-level constants with their literal values."""
    tree = _parse_file(filepath)
    result: Dict[str, Any] = {}
    for node in ast.iter_child_nodes(tree):
        targets: list[str] = []
        value_node: Optional[ast.expr] = None

        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value_node = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
            value_node = node.value

        for name in targets:
            if not _is_upper_name(name):
                continue
            if value_node is None:
                result[name] = "<no value>"
                continue
            try:
                result[name] = ast.literal_eval(value_node)
            except (ValueError, TypeError):
                result[name] = _unparse_node(value_node)
    return result


# --- Functions -----------------------------------------------------------

class FuncSig:
    __slots__ = ("name", "params", "returns", "docstring", "decorators", "is_async")

    def __init__(self, name: str, params: str, returns: str,
                 docstring: str, decorators: List[str], is_async: bool):
        self.name = name
        self.params = params
        self.returns = returns
        self.docstring = docstring
        self.decorators = decorators
        self.is_async = is_async

    def signature_str(self) -> str:
        prefix = "async " if self.is_async else ""
        ret = f" -> {self.returns}" if self.returns else ""
        return f"{prefix}def {self.name}({self.params}){ret}"


def _format_arg(arg: ast.arg) -> str:
    ann = f": {_unparse_node(arg.annotation)}" if arg.annotation else ""
    return f"{arg.arg}{ann}"


def _extract_func(node: ast.FunctionDef | ast.AsyncFunctionDef) -> FuncSig:
    args = node.args
    # Build param list
    parts: list[str] = []
    n_defaults = len(args.defaults)
    n_pos = len(args.args)
    for i, a in enumerate(args.args):
        s = _format_arg(a)
        default_idx = i - (n_pos - n_defaults)
        if default_idx >= 0:
            s += f"={_unparse_node(args.defaults[default_idx])}"
        parts.append(s)
    if args.vararg:
        parts.append(f"*{_format_arg(args.vararg)}")
    elif args.kwonlyargs:
        parts.append("*")
    for i, kw in enumerate(args.kwonlyargs):
        s = _format_arg(kw)
        if i < len(args.kw_defaults) and args.kw_defaults[i] is not None:
            s += f"={_unparse_node(args.kw_defaults[i])}"
        parts.append(s)
    if args.kwarg:
        parts.append(f"**{_format_arg(args.kwarg)}")

    returns = _unparse_node(node.returns) if node.returns else ""
    docstring = ""
    if (node.body and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)):
        docstring = node.body[0].value.value.strip().split("\n")[0]

    decorators = [_unparse_node(d) for d in node.decorator_list]
    is_async = isinstance(node, ast.AsyncFunctionDef)
    return FuncSig(node.name, ", ".join(parts), returns, docstring, decorators, is_async)


def extract_functions(filepath: Path, names: Optional[set[str]] = None) -> List[FuncSig]:
    """Extract function signatures, optionally filtering by name set."""
    tree = _parse_file(filepath)
    result: List[FuncSig] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if names and node.name not in names:
                continue
            result.append(_extract_func(node))
    return result


# --- Classes (SQLAlchemy + Pydantic) -------------------------------------

class ClassInfo:
    __slots__ = ("name", "bases", "tablename", "fields", "methods")

    def __init__(self, name: str, bases: List[str], tablename: str,
                 fields: List[Tuple[str, str, str]], methods: List[str]):
        self.name = name
        self.bases = bases
        self.tablename = tablename
        self.fields = fields  # (name, type_or_col, extras)
        self.methods = methods


def extract_classes(filepath: Path, names: Optional[set[str]] = None) -> List[ClassInfo]:
    tree = _parse_file(filepath)
    result: List[ClassInfo] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        if names and node.name not in names:
            continue
        bases = [_unparse_node(b) for b in node.bases]
        tablename = ""
        fields: List[Tuple[str, str, str]] = []
        methods: List[str] = []

        for item in node.body:
            # __tablename__
            if (isinstance(item, ast.Assign) and item.targets
                    and isinstance(item.targets[0], ast.Name)
                    and item.targets[0].id == "__tablename__"):
                try:
                    tablename = ast.literal_eval(item.value)
                except Exception:
                    tablename = _unparse_node(item.value)

            # Column(...) assignments
            if isinstance(item, ast.Assign) and item.targets:
                tgt = item.targets[0]
                if isinstance(tgt, ast.Name) and isinstance(item.value, ast.Call):
                    func_name = _unparse_node(item.value.func)
                    if func_name == "Column":
                        col_args = ", ".join(_unparse_node(a) for a in item.value.args)
                        col_kw = ", ".join(
                            f"{k.arg}={_unparse_node(k.value)}" for k in item.value.keywords
                        )
                        extras = f"{col_args}, {col_kw}" if col_kw else col_args
                        fields.append((tgt.id, "Column", extras))
                    elif func_name == "relationship":
                        rel_args = ", ".join(_unparse_node(a) for a in item.value.args)
                        fields.append((tgt.id, "relationship", rel_args))

            # Pydantic annotated fields
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                fname = item.target.id
                ftype = _unparse_node(item.annotation)
                extras = ""
                if item.value:
                    extras = _unparse_node(item.value)
                fields.append((fname, ftype, extras))

            # Methods
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.append(item.name)

        result.append(ClassInfo(node.name, bases, tablename, fields, methods))
    return result


# --- FastAPI Routes -------------------------------------------------------

class RouteInfo:
    __slots__ = ("method", "path", "func_name", "params", "summary")

    def __init__(self, method: str, path: str, func_name: str,
                 params: str, summary: str):
        self.method = method
        self.path = path
        self.func_name = func_name
        self.params = params
        self.summary = summary


def _extract_router_prefix(tree: ast.Module) -> str:
    """Find router = APIRouter(prefix=...) and extract prefix."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "router" and isinstance(node.value, ast.Call):
                    for kw in node.value.keywords:
                        if kw.arg == "prefix":
                            try:
                                return ast.literal_eval(kw.value)
                            except Exception:
                                pass
    return ""


def extract_routes(filepath: Path) -> List[RouteInfo]:
    tree = _parse_file(filepath)
    prefix = _extract_router_prefix(tree)
    result: List[RouteInfo] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call):
                continue
            func = dec.func
            if not isinstance(func, ast.Attribute):
                continue
            method = func.attr.upper()
            if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue
            path = ""
            if dec.args:
                try:
                    path = ast.literal_eval(dec.args[0])
                except Exception:
                    path = _unparse_node(dec.args[0])
            summary = ""
            for kw in dec.keywords:
                if kw.arg == "summary":
                    try:
                        summary = ast.literal_eval(kw.value)
                    except Exception:
                        pass
            # Build param summary (skip self, request, db, current_user)
            skip = {"self", "request", "db", "current_user", "usuario", "admin"}
            sig = _extract_func(node)
            params_parts = []
            for p in sig.params.split(", "):
                pname = p.split(":")[0].split("=")[0].strip()
                if pname and pname not in skip:
                    params_parts.append(p.strip())
            result.append(RouteInfo(
                method, f"{prefix}{path}", node.name,
                ", ".join(params_parts), summary,
            ))
    return result


# --- Environment Variables ------------------------------------------------

class EnvVar:
    __slots__ = ("key", "default", "filepath")

    def __init__(self, key: str, default: str, filepath: str):
        self.key = key
        self.default = default
        self.filepath = filepath


_ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


def _is_env_call(func: ast.expr) -> bool:
    """Check if call is os.getenv() or os.environ.get()."""
    if not isinstance(func, ast.Attribute):
        return False
    # os.getenv(...)
    if (func.attr == "getenv"
            and isinstance(func.value, ast.Name)
            and func.value.id == "os"):
        return True
    # os.environ.get(...)
    if (func.attr == "get"
            and isinstance(func.value, ast.Attribute)
            and func.value.attr == "environ"
            and isinstance(func.value.value, ast.Name)
            and func.value.value.id == "os"):
        return True
    return False


def extract_env_vars(filepaths: List[Path]) -> List[EnvVar]:
    seen: Dict[str, EnvVar] = {}
    for fp in filepaths:
        try:
            tree = _parse_file(fp)
        except SyntaxError:
            continue
        rel = str(fp.relative_to(PROJECT_ROOT))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not _is_env_call(node.func) or not node.args:
                continue
            try:
                key = ast.literal_eval(node.args[0])
            except Exception:
                continue
            if not isinstance(key, str) or not _ENV_KEY_RE.match(key):
                continue
            default = ""
            if len(node.args) > 1:
                try:
                    default = str(ast.literal_eval(node.args[1]))
                except Exception:
                    default = _unparse_node(node.args[1])
            if key not in seen:
                seen[key] = EnvVar(key, default, rel)
    return sorted(seen.values(), key=lambda e: e.key)


# --- CREATE TABLE strings -------------------------------------------------

_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s*\(",
    re.IGNORECASE,
)
_CREATE_INDEX_RE = re.compile(
    r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)",
    re.IGNORECASE,
)


def extract_create_tables(filepath: Path) -> List[str]:
    """Extract raw CREATE TABLE / CREATE INDEX SQL strings from conn.execute() calls."""
    tree = _parse_file(filepath)
    sqls: List[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        val = node.value.strip()
        if _CREATE_TABLE_RE.search(val) or _CREATE_INDEX_RE.search(val):
            sqls.append(textwrap.dedent(val).strip())
    return sqls


# --- Project tree ---------------------------------------------------------

def build_project_tree() -> str:
    """Build a filtered directory tree."""
    skip_dirs = {
        ".venv", "node_modules", "__pycache__", ".git", ".cocoindex_code",
        ".mypy_cache", ".pytest_cache", "dist", "build", ".tox", "htmlcov",
    }
    skip_exts = {".pyc", ".pyo", ".db", ".joblib", ".sqlite3"}
    lines: List[str] = []

    def _walk(dirpath: Path, prefix: str = "", depth: int = 0) -> None:
        if depth > 3:
            return
        entries = sorted(dirpath.iterdir(), key=lambda p: (not p.is_dir(), p.name))
        dirs = [e for e in entries if e.is_dir() and e.name not in skip_dirs]
        files = [e for e in entries if e.is_file() and e.suffix not in skip_exts]
        items: list[tuple[str, bool]] = [(d.name + "/", True) for d in dirs]
        if depth < 3:
            items += [(f.name, False) for f in files[:15]]
            if len(files) > 15:
                items.append((f"... +{len(files)-15} more", False))
        for i, (name, is_dir) in enumerate(items):
            connector = "├── " if i < len(items) - 1 else "└── "
            lines.append(f"{prefix}{connector}{name}")
            if is_dir:
                ext = "│   " if i < len(items) - 1 else "    "
                child = dirpath / name.rstrip("/")
                _walk(child, prefix + ext, depth + 1)

    lines.append("Avenor_ai_web/")
    _walk(PROJECT_ROOT, "", 0)
    return "\n".join(lines)


# --- Stack from requirements.txt + package.json --------------------------

def _parse_requirements() -> List[Tuple[str, str]]:
    req_file = PROJECT_ROOT / "requirements.txt"
    if not req_file.exists():
        return []
    deps: List[Tuple[str, str]] = []
    for line in req_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("="):
            continue
        m = re.match(r"([a-zA-Z0-9_-]+)\s*([><=!~]+.*)?", line)
        if m:
            deps.append((m.group(1), (m.group(2) or "").strip()))
    return deps


def _parse_package_json() -> Dict[str, str]:
    pj = FRONTEND / "package.json"
    if not pj.exists():
        return {}
    data = json.loads(pj.read_text())
    return {**data.get("dependencies", {}), **data.get("devDependencies", {})}


# =========================================================================
# RENDERERS
# =========================================================================

def render_section_1() -> str:
    return textwrap.dedent("""\
    ## 1. Resumen del Proyecto

    **Avenor.ai** es una plataforma de value betting que combina modelos de machine learning
    calibrados (XGBoost/LightGBM, 119 features) con un sistema multi-agente deliberativo
    para identificar apuestas con expectativa positiva en futbol europeo.

    - **Filosofia:** "Picks claros. Rendimiento visible. Ruido tecnico afuera."
    - **Proposito:** Detectar edge (ventaja) sobre las probabilidades implicitas del mercado,
      dimensionar apuestas via Kelly fraccionario, y validar rendimiento en paper-trading.
    - **Ligas:** Premier League (39), Bundesliga (78), La Liga (140), Serie A (135), Eredivisie (88)
    - **Mercados:** Match Winner (1), Over/Under 2.5 (5), BTTS (8), Corners (45, solo referencia)
    - **Bookmaker ejecucion:** 1xBet (11) | **Referencia sharp:** Pinnacle (4)
    """)


def render_section_2() -> str:
    return textwrap.dedent("""\
    ## 2. Arquitectura General

    ### 2.1 Diagrama de Componentes

    ```mermaid
    graph TD
        FE["React 18 + Vite<br/>:5173"] -->|HTTP/JSON| API["FastAPI<br/>:8000"]
        API --> ORM["SQLAlchemy ORM<br/>(usuarios, partidos,<br/>apuestas, analisis_ia)"]
        API --> RAW["Raw sqlite3<br/>(odds, signals, bets,<br/>pipeline, agents)"]
        ORM --> DB[("avenor.db<br/>SQLite + WAL")]
        RAW --> DB
        API -->|"odds, fixtures, stats"| APIF["API-Football v3"]
        API -->|"search grounding"| GEMINI["Gemini 2.5 Flash"]
        API -->|"debate cache"| REDIS[("Redis")]
        APIF -.->|"free_tier fallback"| FDO["football-data.org"]
        APIF -.->|"free_tier fallback"| ODDS["The Odds API"]
    ```

    ### 2.2 Flujo de Datos (Pipeline Diario)

    ```mermaid
    flowchart LR
        A[sync-odds] --> B[compute-signals]
        B --> C[pick]
        C --> D[sync-results]
        D --> E[ingest-stats]
        E --> F[settle]
        F --> G[check-calibration]
        A -->|"odds_snapshots"| DB[("avenor.db")]
        B -->|"prematch_value_signals"| DB
        C -->|"paper_bets"| DB
        D -->|"fixtures_results"| DB
        E -->|"fixture_statistics"| DB
    ```

    ### 2.3 Sistema Multi-Agente

    ```mermaid
    flowchart TD
        subgraph R1A["Round 1a (asyncio.gather)"]
            FA[FormAgent<br/>B3 XGBoost]
            TA[TacticalAgent<br/>xG/stats]
            MA[MarketAgent<br/>odds devig]
            HA[HistoricalAgent<br/>H2H]
        end
        R1A --> LOG["_log_predictions()<br/>agent_predictions_log"]
        LOG --> EG{"EscalationGate<br/>edge>10% OR anomaly<br/>OR market_shock"}
        EG -->|"escalated"| CA["ContextAgent<br/>Gemini 2.5 Flash<br/>+ Google Search"]
        EG -->|"no escalation"| CE
        CA -->|"adj capped ±0.05"| CE["ConsensusEngine<br/>W_i * Kelly"]
        CE --> OUT["ConsensusResult<br/>o NoBetSignal"]
    ```

    ### 2.4 Patrones Arquitectonicos

    | Patron | Descripcion |
    |--------|-------------|
    | Dual-layer DB | ORM (SQLAlchemy) para CRUD, raw sqlite3 para papertrade (savepoints, batch inserts) |
    | Multi-agent deliberativo | 4 agentes cuantitativos + 1 LLM, consenso ponderado multiplicativo |
    | Event-driven cache invalidation | 3-sigma odds shock → Redis cache flush → re-evaluacion forzada |
    | Hybrid ML training | Base model (todas ligas) + fine-tune por liga |
    | Provider abstraction | `unified_data_source.py` proxy entre api_football y free_tier |
    """)


def render_section_3() -> str:
    py_deps = _parse_requirements()
    npm_deps = _parse_package_json()

    lines = ["## 3. Stack Tecnologico\n"]
    lines.append("### Backend (Python 3.12)\n")
    lines.append("| Dependencia | Version | Proposito |")
    lines.append("|-------------|---------|-----------|")

    purpose_map = {
        "fastapi": "Web framework async",
        "uvicorn": "ASGI server",
        "sqlalchemy": "ORM",
        "pydantic": "Validacion de datos / schemas",
        "xgboost": "Modelo ML primario",
        "lightgbm": "Modelo ML ensemble",
        "scikit-learn": "Calibracion, metricas, pipelines",
        "optuna": "Hyperparameter tuning",
        "numpy": "Operaciones numericas",
        "pandas": "DataFrames para feature engineering",
        "requests": "HTTP client (API-Football)",
        "pyjwt": "JWT auth tokens",
        "bcrypt": "Password hashing",
        "apscheduler": "Pipeline scheduler",
        "redis": "Cache client (agentes)",
        "google-generativeai": "Gemini API (ContextAgent)",
        "python-dotenv": "Carga .env",
        "tqdm": "Progress bars (scripts)",
        "shap": "Feature importance",
        "joblib": "Model serialization",
        "fakeredis": "Redis mock (tests)",
    }
    for name, ver in py_deps:
        p = purpose_map.get(name.lower(), "")
        if p:
            lines.append(f"| {name} | {ver} | {p} |")

    lines.append("\n### Frontend\n")
    lines.append("| Dependencia | Version | Proposito |")
    lines.append("|-------------|---------|-----------|")
    npm_purpose = {
        "react": "UI library",
        "react-dom": "React DOM renderer",
        "react-router-dom": "Client-side routing",
        "axios": "HTTP client",
        "tailwindcss": "Utility-first CSS",
        "vite": "Build tool + dev server",
        "typescript": "Type safety",
        "recharts": "Charts",
        "d3": "Data visualization",
        "framer-motion": "Animations",
        "lucide-react": "Icon library",
        "clsx": "Classname utility",
        "tailwind-merge": "Tailwind class dedup",
        "@playwright/test": "E2E testing",
    }
    for name, ver in sorted(npm_deps.items()):
        p = npm_purpose.get(name, "")
        if p:
            lines.append(f"| {name} | {ver} | {p} |")

    lines.append("\n### APIs Externas\n")
    lines.append("| Servicio | Uso | Rate Limit |")
    lines.append("|----------|-----|------------|")
    lines.append("| API-Football v3 | Fixtures, resultados, odds, estadisticas | 30 req/min (Pro), 7500/dia |")
    lines.append("| Google Gemini 2.5 Flash | ContextAgent (Round 2) + Google Search Grounding | Tier-based |")
    lines.append("| football-data.org | Fixtures/resultados (free_tier fallback) | 10 req/min |")
    lines.append("| The Odds API | Odds (free_tier fallback) | 500 req/mes |")

    return "\n".join(lines) + "\n"


def render_section_4(all_constants: Dict[str, Dict[str, Any]]) -> str:
    lines = ["## 4. Modelos y Logica Core\n"]

    # 4.1 Constants table
    lines.append("### 4.1 Constantes del Sistema (extraidas por AST)\n")
    lines.append("| Modulo | Constante | Valor | Contexto |")
    lines.append("|--------|-----------|-------|----------|")

    context_map = {
        "BETA": "Peso de confianza en combinacion de agentes",
        "GAMMA": "Peso de acuerdo entre agentes",
        "DELTA": "Escalado del bonus de acuerdo",
        "AGREEMENT_THRESHOLD": "Tolerancia para considerar agentes en acuerdo",
        "KELLY_DIVISOR": "Kelly fraccionario (1/4) para consenso",
        "MAX_KELLY": "Cap maximo de stake (5%) en consenso",
        "MAX_DISAGREEMENT": "Spread maximo antes de abortar",
        "MIN_TRACK_SCORE": "Score minimo para participar en consenso",
        "DISAGREEMENT_TRACK_FLOOR": "Score minimo para check de desacuerdo",
        "DEFAULT_EDGE_THRESHOLD": "Interim edge para escalar a Round 2",
        "SIGMA_THRESHOLD": "Desviaciones estandar para shock de odds",
        "MIN_OBSERVATIONS": "Minimo de datos para deteccion de anomalias",
        "MAX_WINDOW_SIZE": "Ventana rolling para deteccion 3-sigma",
        "DEFAULT_CALIBRATION_ECE_THRESHOLD": "ECE maximo antes de alertar drift",
        "DEFAULT_CALIBRATION_BRIER_THRESHOLD": "Brier maximo antes de alertar drift",
        "DEFAULT_CALIBRATION_MIN_SAMPLES": "Muestras minimas para evaluar calibracion",
        "DEFAULT_CALIBRATION_LOOKBACK_DAYS": "Ventana temporal para calibracion",
        "DEFAULT_MIN_EDGE": "Edge minimo para picks (papertrade)",
        "DEFAULT_KELLY_FRACTION": "Kelly fraccionario (1/8) para papertrade",
        "MAX_STAKE_FRACTION": "Cap maximo de stake (3%) en papertrade",
        "DEFAULT_MIN_EV": "EV minimo para picks",
        "TARGET_BOOKMAKER_ID": "Bookmaker de ejecucion (1xBet)",
        "REF_BOOKMAKER_ID": "Bookmaker de referencia sharp (Pinnacle)",
        "TARGET_MARKET_IDS": "Mercados del pipeline",
        "ANOMALY_DIVERGENCE_THRESHOLD": "Divergencia vs baseline para anomaly flag",
        "LEAGUE_BASELINE_PROBS": "Probabilidades base por liga (Match Winner)",
        "MARKET_BASELINES": "Probabilidades base por mercado (O/U, BTTS)",
        "CONTEXT_ADJ_HARD_CAP": "Cap absoluto del ajuste del ContextAgent",
    }

    for module, consts in sorted(all_constants.items()):
        mod_short = module.replace("backend/", "").replace("scripts/", "s/").replace(".py", "")
        for name, val in sorted(consts.items()):
            ctx = context_map.get(name, "")
            if isinstance(val, set):
                val_str = repr(sorted(val, key=str))
                val_str = "{" + val_str[1:-1] + "}"  # list brackets → set braces
            elif not isinstance(val, str):
                val_str = repr(val)
            else:
                val_str = val
            if len(str(val_str)) > 80:
                val_str = str(val_str)[:77] + "..."
            lines.append(f"| `{mod_short}` | `{name}` | `{val_str}` | {ctx} |")

    # 4.2 Formulas
    lines.append("\n### 4.2 Formulas de Negocio\n")
    lines.append(textwrap.dedent("""\
    #### Devig (normalizacion proporcional)
    Referencia: `compute_prematch_value_signals.py` bloque de calculo ref probs, `MarketAgent.analyze_async()`
    ```
    overround = sum(1/odds_i for i in selections)
    p_devigged_i = (1/odds_i) / overround
    ```

    #### Edge con bookmaker de referencia (Pinnacle)
    Referencia: `compute_prematch_value_signals.py` calculo de edge
    ```
    fair_odds = 1 / p_ref_devigged
    edge = odd_exec / fair_odds - 1
    ```

    #### Edge sin referencia (model-based)
    ```
    fair_odds = 1 / model_prob
    edge = odd_exec / fair_odds - 1
    ```

    #### Expected Value
    ```
    EV = model_prob * odd_exec - 1
    ```

    #### Kelly Criterion (papertrade) — `kelly_fraction()` en `papertrade_value_signals.py`
    ```
    full_kelly = (p * b - q) / b      donde b = odds - 1, q = 1 - p
    stake = min(full_kelly * 0.125, 0.03)   # 1/8 Kelly, cap 3%
    ```

    #### Kelly Criterion (consensus) — `_kelly_fraction()` en `consensus.py`
    ```
    raw = ((b * p) - q) / b
    stake = min(max(0, raw) * 0.25, 0.05)   # 1/4 Kelly, cap 5%
    ```

    #### Consensus Weight — `_compute_weight()` en `consensus.py`
    ```
    W_i = track_score_ev * (BETA * confidence + GAMMA * agreement_bonus)
    ```

    #### Agreement Bonus — `_compute_agreement_bonus()` en `consensus.py`
    ```
    agreement_bonus = 1 + DELTA * (agreeing_peers / max(1, n - 1))
    donde agreeing_peers = count(|p_i - p_j| <= AGREEMENT_THRESHOLD)
    ```

    #### Brier Score — `compute_calibration_metrics()` en `pipeline_alerts_service.py`
    ```
    brier = sum((p_i - o_i)^2) / n
    ```

    #### Expected Calibration Error (ECE) — misma funcion, 10 buckets
    ```
    ECE = sum((n_b / n) * |mean_pred_b - obs_rate_b|)
    ```

    #### Anomaly Detection 3-sigma — `MarketStreamService` en `market_stream_service.py`
    ```
    z = |delta - mean| / std       (rolling window)
    shock si z >= SIGMA_THRESHOLD
    ```

    #### Exp-Decay Goal Diff — `build_exp_decay_goal_diff()` en `b3/features.py`
    ```
    lambda = ln(2) / half_life_matches     (default half_life=5)
    result = sum(exp(-lambda * i) * diff_i) / sum(exp(-lambda * i))
    ```

    #### Ensemble — `WeightedAverageEnsemble.predict_proba()` en `b3/ensemble.py`
    ```
    P(X) = sum(w_i * model_i.predict_proba(X))    con w normalizado
    ```

    #### Market Agent Confidence — `MarketAgent.analyze_async()`
    ```
    confidence = min(1.0, 0.4 + n_bookmakers * 0.1)
    ```

    #### ContextAgent Hard Cap — `orchestrator.py` constante `CONTEXT_ADJ_HARD_CAP`
    ```
    adj_effective = probability_adjustment * confidence
    clamped a [-0.05, +0.05]
    ```
    """))

    # 4.4 Kelly divergence note
    lines.append("### 4.3 Nota: Divergencia en Regimenes Kelly\n")
    lines.append(textwrap.dedent("""\
    El sistema opera dos regimenes de Kelly distintos por diseno:

    | Componente | Fraccion | Cap | Racional |
    |------------|----------|-----|----------|
    | **Papertrade pipeline** | 1/8 Kelly | 3% | Conservador — fase de validacion del modelo. Minimiza drawdown durante paper-betting donde el objetivo es medir calibracion, no maximizar retorno. |
    | **Consensus engine** | 1/4 Kelly | 5% | Recomendacion operativa — post-filtro multi-agente. La confianza es mayor tras 4 agentes cuantitativos + escalation gate + posible validacion LLM. |

    Esta divergencia es intencional: el papertrade es el banco de pruebas con tolerancia baja al riesgo;
    el consensus es la recomendacion para el usuario final con mayor confianza epistémica.
    Ambos comparten la misma formula base `(p*b - q) / b` pero difieren en el multiplicador fraccionario y cap.
    """))

    return "\n".join(lines)


def render_section_5() -> str:
    return textwrap.dedent("""\
    ## 5. Flujos de Ejecucion / Pipelines

    ### 5.1 Pipeline Diario (7 pasos)

    ```mermaid
    flowchart TD
        S1["1. sync-odds<br/>Descarga odds 1xBet + Pinnacle"] --> S2["2. compute-signals<br/>Feature vectors B3, calcula edge"]
        S2 --> S3["3. pick<br/>Filtra edge > min, aplica Kelly"]
        S3 --> S4["4. sync-results<br/>Descarga resultados FT"]
        S4 --> S5["5. ingest-stats<br/>xG, shots, possession"]
        S5 --> S6["6. settle<br/>Liquida paper_bets vs resultados"]
        S6 --> S7["7. check-calibration<br/>ECE/Brier drift, recalibra"]
    ```

    **Ejecucion:** `scripts/daily_pipeline.py` (API-driven) o `pipeline_runs_service.py` (APScheduler).
    Loop por liga configurada en `PIPELINE_LEAGUE_IDS`.

    ### 5.2 Flujo Multi-Agente (detalle)

    1. **Cache check** — Redis key `debate:v{ver}:{fixture}:{market}:{odds_hash}`
    2. **Round 1a** — `asyncio.gather(FormAgent, TacticalAgent, MarketAgent, HistoricalAgent)`
    3. **Prediction logging** — `_log_predictions()` → `agent_predictions_log` (upsert)
    4. **EscalationGate** — `interim_edge > 0.10 OR anomaly_flag OR market_shock`
    5. **Round 2 (condicional)** — `ContextAgent` (Gemini 2.5 Flash + Google Search)
       - `skip_context=True` bloquea esta ronda (para backtesting/Optuna)
       - Ajuste capped a ±0.05 tras ponderar por confidence
    6. **ConsensusEngine** — Weighted average + Kelly sizing
       - Abort si spread > 0.25 o total_weight == 0
    7. **Cache store** — TTL dinamico segun tiempo al kickoff

    ### 5.3 Optuna Pipeline

    ```mermaid
    flowchart LR
        BP["backfill_predictions.py<br/>Pobla agent_predictions_log"] --> OPT["optimize_consensus.py<br/>Optuna TPE sampler"]
        OPT -->|"vectorized NumPy<br/>~128 trials/s"| BEST["Best params:<br/>BETA, GAMMA, DELTA,<br/>AGREEMENT_THRESHOLD,<br/>KELLY_DIVISOR"]
    ```

    ### 5.4 Scheduler (APScheduler)

    - `BackgroundScheduler()` en daemon thread
    - Locks: `_SCHEDULER_LOCK`, `_WORKER_LOCK`, `_WORKER_STATE_LOCK`
    - Un solo worker thread activo a la vez
    - Control via `POST /pipeline/scheduler/start|stop`
    """)


def render_section_6(orm_classes: List[ClassInfo], raw_sqls: Dict[str, List[str]]) -> str:
    lines = ["## 6. Diseno de Datos\n"]

    # 6.1 ORM Models
    lines.append("### 6.1 ORM Models (SQLAlchemy Declarative Base)\n")
    for cls in orm_classes:
        lines.append(f"#### `{cls.name}` (tabla: `{cls.tablename}`)\n")
        lines.append("| Campo | Definicion |")
        lines.append("|-------|------------|")
        for fname, ftype, extras in cls.fields:
            if ftype == "Column":
                lines.append(f"| `{fname}` | `Column({extras})` |")
            elif ftype == "relationship":
                lines.append(f"| `{fname}` | `relationship({extras})` |")
        lines.append("")

    # 6.2 Raw tables (DBML-style)
    lines.append("### 6.2 Raw Tables (sqlite3)\n")
    lines.append("Esquemas extraidos de `conn.execute(CREATE TABLE ...)` via AST.\n")

    for module, sqls in sorted(raw_sqls.items()):
        mod_short = module.replace("backend/", "").replace("scripts/", "s/")
        for sql in sqls:
            # Extract table name
            m = _CREATE_TABLE_RE.search(sql)
            if m:
                tname = m.group(1)
                lines.append(f"#### `{tname}` (fuente: `{mod_short}`)\n")
                lines.append("```sql")
                lines.append(sql)
                lines.append("```\n")
            elif _CREATE_INDEX_RE.search(sql):
                lines.append(f"```sql\n{sql}\n```\n")

    # 6.3 Cache strategies
    lines.append("### 6.3 Estrategias de Cache\n")
    lines.append(textwrap.dedent("""\
    #### Redis (agentes) — `backend/agents/cache.py`

    - **Key:** `debate:v{SYS_VERSION}:{fixture_id}:{market_id}:{odds_hash_8char}`
    - **TTL:** `max(60, min(14400, int(minutes_to_kickoff * 60)))` — 1 min cerca del kickoff, 4h lejos
    - **Invalidacion:** Automatica por odds hash (cambio de odds = key nueva) + explicita via `invalidate_fixture_cache()` (scan + delete pattern `debate:v*:{fixture_id}:*`)
    - **Fallback:** Si Redis no disponible, cache_get/set retornan silenciosamente (no errores)

    #### API Cache (SQLite) — `backend/services/api_cache_sqlite.py`

    - **Key:** `SHA256(provider|path|sorted_params_json)`
    - **TTL:** Configurable via `API_FOOTBALL_CACHE_TTL_FT_SECONDS` (default 86400) y `API_FOOTBALL_CACHE_TTL_LIVE_SECONDS` (default 60)
    - **Tabla:** `api_cache(cache_key PK, provider, path, params_json, response_json, status_code, expires_at_utc)`

    #### Model Registry — `backend/services/papertrade_b2_model_registry.py`

    - **Cache:** In-memory dict `_cache: Dict[(market_id, league_id), bundle]`
    - **Fallback chain:** league-specific B3 → base B3 v3 → B3 v1 → B2 v1
    """))

    return "\n".join(lines)


def render_section_7() -> str:
    return textwrap.dedent("""\
    ## 7. Frontend / Interfaces

    ### 7.1 Rutas

    | Ruta | Componente | Guard | Proposito |
    |------|-----------|-------|-----------|
    | `/` | LandingPage | PublicOnly | Marketing / overview |
    | `/login` | LoginPage | PublicOnly | Autenticacion |
    | `/registro` | RegisterPage | PublicOnly | Registro |
    | `/app/picks` | PicksPage | Protected | **Pagina principal** — picks del dia |
    | `/app/historial` | ApuestasHistorialPage | Protected | Historial de apuestas |
    | `/app/rendimiento` | PerformancePage | Protected | P&L, ROI, win rate |
    | `/app/cuenta` | AccountPage | Protected | Tema, timezone, formato odds |
    | `/admin` | AdminHomePage | Admin | Hub backoffice |
    | `/admin/partidos` | PartidosListPage | Admin | Calendario de partidos |
    | `/admin/papertrade` | PapertradePage | Admin | Pipeline + operaciones |
    | `/admin/radar` | MarketValueSignalsPage | Admin | Explorador de señales |
    | `/admin/analisis` | AnalisisHistorialPage | Admin | Historial de analisis |
    | `/admin/system` | SystemInfoPage | Admin | Salud del sistema |

    ### 7.2 State Management

    | Mecanismo | Alcance | Uso |
    |-----------|---------|-----|
    | `authStore` (`useSyncExternalStore`) | Global | Token JWT, usuario, sesion |
    | `useState` | Local por componente | Formularios, filtros, loading, data |
    | `localStorage` | Persistente | Token, bankroll, favorites, admin cache, tema |

    ### 7.3 Patron de API Clients

    - `apiClient` (Axios) con interceptors: token inject (request) + 401 auto-logout (response)
    - Clientes tipados por dominio: `auth.ts`, `partidos.ts`, `apuestas.ts`, `papertrade.ts`, `market.ts`, `pipeline.ts`, `system.ts`

    ### 7.4 Diseño

    - **Dark mode** primario con glassmorphism (backdrop-blur, semi-transparencias)
    - Color primario: emerald (HSL 156 60% 50%)
    - Responsive: mobile-first, breakpoints lg/xl
    - Lazy loading + code splitting por ruta (React.lazy + Suspense)
    """)


def render_section_8(all_routes: Dict[str, List[RouteInfo]]) -> str:
    lines = ["## 8. API / Endpoints\n"]
    lines.append("Extraidos automaticamente de `@router.{method}()` decorators via AST.\n")

    for module, routes in sorted(all_routes.items()):
        mod_short = module.replace("backend/routers/", "").replace(".py", "")
        lines.append(f"### {mod_short}\n")
        lines.append("| Metodo | Ruta | Funcion | Params |")
        lines.append("|--------|------|---------|--------|")
        for r in routes:
            params_short = r.params[:60] + "..." if len(r.params) > 60 else r.params
            lines.append(f"| {r.method} | `{r.path}` | `{r.func_name}` | {params_short} |")
        lines.append("")

    return "\n".join(lines)


def render_section_9(env_vars: List[EnvVar]) -> str:
    lines = ["## 9. Variables de Entorno\n"]
    lines.append("Extraidas automaticamente de llamadas `os.getenv()` / `os.environ.get()` via AST.\n")
    lines.append("| Variable | Default | Fuente |")
    lines.append("|----------|---------|--------|")

    for ev in env_vars:
        default = f"`{ev.default}`" if ev.default else "—"
        lines.append(f"| `{ev.key}` | {default} | `{ev.filepath}` |")

    return "\n".join(lines) + "\n"


def render_section_10() -> str:
    return textwrap.dedent("""\
    ## 10. Comandos y Setup

    ### Backend
    ```bash
    .venv/bin/python -m uvicorn backend.main:app --reload         # Dev server
    .venv/bin/python -m pytest tests/ -x -q --tb=short            # Tests (456+)
    .venv/bin/python -m backend.ml.train_b3_models --hybrid --leagues 78,39,140,135,88  # Train
    .venv/bin/python -m backend.ml.tune_b3_models --cv-folds 5    # Optuna
    ```

    ### Frontend
    ```bash
    cd frontend && npm run dev      # Vite dev server (:5173)
    cd frontend && npm run build    # Production build
    cd frontend && npm run test     # Logic tests
    ```

    ### Pipeline Manual
    ```bash
    .venv/bin/python scripts/fetch_historical_odds.py --all-leagues --season 2025 --force
    for lid in 39 135 140 78 88; do
        PYTHONPATH=. .venv/bin/python scripts/compute_prematch_value_signals.py \\
            --snapshot-date $(date -u +%Y-%m-%d) --league-id $lid
    done
    ```

    ### Ingesta
    ```bash
    .venv/bin/python scripts/ingest_fixtures_results.py --season 2025 --league-id 39
    .venv/bin/python scripts/ingest_fixture_statistics.py --season 2025 --league-id 78
    .venv/bin/python scripts/ingest_prematch_odds.py --snapshot-date YYYY-MM-DD --league-id 78
    ```

    ### Optuna
    ```bash
    .venv/bin/python scripts/backfill_predictions.py --league-id 78
    .venv/bin/python scripts/optimize_consensus.py --n-trials 500 --market-id 1
    ```
    """)


def render_section_11() -> str:
    tree = build_project_tree()
    return f"## 11. Estructura del Proyecto\n\n```\n{tree}\n```\n"


def render_section_12() -> str:
    return textwrap.dedent("""\
    ## 12. Vulnerabilidades y Deuda Tecnica

    Clasificacion por severidad basada en impacto de seguridad y rendimiento.

    | Severidad | Criterio |
    |-----------|----------|
    | **Critica** | Vulnerabilidad de seguridad explotable, perdida de datos |
    | **Alta** | Riesgo de seguridad latente, fragilidad de infraestructura |
    | **Media** | Mantenibilidad comprometida, inconsistencias arquitectonicas |
    | **Baja** | Cleanup, naming, dependencias no usadas |

    ### Findings

    | ID | Severidad | Categoria | Simbolo / Path | Descripcion |
    |----|-----------|-----------|----------------|-------------|
    | V-01 | Critica | Seguridad | `authStore.ts` → `localStorage.setItem("access_token")` | JWT en localStorage expuesto a XSS. Sin HttpOnly cookie. Cualquier script inyectado puede exfiltrar el token. |
    | V-02 | Critica | Seguridad | `authStore.ts` — ausencia de refresh token | Token expira sin mecanismo de renovacion. Sesion muere silenciosamente; usuario redirigido a login sin aviso. |
    | V-03 | Alta | Fragilidad | `useAdminStatus.ts` → `GET /pipeline/scheduler` como probe | Admin detection acoplada a endpoint de scheduler. Falla si scheduler deshabilitado o endpoint cambia. Deberia existir `GET /auth/admin-status`. |
    | V-04 | Alta | Codigo muerto | `frontend/src/context/AuthContext.tsx` | AuthContext deprecated; `authStore` via `useSyncExternalStore` es la implementacion real. Archivo entero es dead code. |
    | V-05 | Resuelta | Consolidacion | `odds_snapshots` (SSOT) | `odds_prematch` eliminada. UNIQUE constraint rediseñado sin `captured_at_utc`. `odds_hash` detecta line movement y previene duplicados logicos. |
    | V-06 | Media | Mantenibilidad | `PapertradePage.tsx` (949 lineas), `SettingsPage.tsx` (595) | Componentes monoliticos > 500 lineas. Dificil de testear, mantener y razonar. |
    | V-07 | Media | Mantenibilidad | Patron `fetch+loading+error` en 8+ paginas | Copy-paste de `useState` + `useEffect` + `AbortController` sin hook centralizado `useFetch()`. |
    | V-08 | Media | UX | `ApuestasRecomendarPage.tsx` → `alert()` | `alert()` nativo bloquea thread UI y rompe flujo. Deberia usar toast/snackbar. |
    | V-09 | Media | Type Safety | 33 usos de `any`/`unknown` en frontend | Reduce garantias del type system. API responses sin tipos estrictos. |
    | V-10 | Media | Resiliencia | Ausencia de Error Boundaries en lazy routes | Runtime error en route crashea toda la app. React.lazy sin ErrorBoundary wrapper. |
    | V-11 | Media | Rigidez | `_validate_operational_snapshot_date()` en `compute_prematch_value_signals.py` | Requiere `snapshot_date == hoy UTC`. Impide usar odds capturadas ayer para fixtures de manana. Workaround actual: `--force` re-fetch. |
    | V-12 | Baja | Cleanup | `@heroicons/react` en `package.json` | Dependencia no usada; `lucide-react` es la libreria de iconos primaria. |
    | V-13 | Baja | Cleanup | `useApi.ts` (7 lineas) | Hook trivial que solo retorna `apiClient`. Zero valor agregado. |
    | V-14 | Baja | Cleanup | 8 redirect routes legacy en `router.tsx` | Backward compat para rutas viejas (`/dashboard`, `/picks`, etc.). Documentar fecha de remocion. |
    | V-15 | Baja | DX | `ingest_prematch_odds.py` sin `load_dotenv()` | Requiere `source .env` manual antes de ejecutar, a diferencia de otros scripts que cargan dotenv. |
    """)


# =========================================================================
# MAIN
# =========================================================================

def main() -> None:
    print("Generating docs/AUDITORIA_TECNICA.md ...")

    # --- Extract constants ---
    const_targets = {
        "backend/agents/consensus.py": BACKEND / "agents" / "consensus.py",
        "backend/agents/escalation.py": BACKEND / "agents" / "escalation.py",
        "backend/agents/market_agent.py": BACKEND / "agents" / "market_agent.py",
        "backend/services/market_stream_service.py": BACKEND / "services" / "market_stream_service.py",
        "backend/services/pipeline_alerts_service.py": BACKEND / "services" / "pipeline_alerts_service.py",
        "backend/papertrade_scope.py": BACKEND / "papertrade_scope.py",
    }
    # Add papertrade_value_signals if exists
    pvs = SCRIPTS / "papertrade_value_signals.py"
    if pvs.exists():
        const_targets["scripts/papertrade_value_signals.py"] = pvs

    all_constants: Dict[str, Dict[str, Any]] = {}
    for label, fp in const_targets.items():
        if fp.exists():
            consts = extract_constants(fp)
            if consts:
                all_constants[label] = consts
                print(f"  Constants: {label} → {len(consts)} extracted")

    # --- Extract ORM classes ---
    orm_classes: List[ClassInfo] = []
    models_file = BACKEND / "models.py"
    if models_file.exists():
        orm_classes = extract_classes(
            models_file,
            names={"Partido", "Usuario", "Apuesta", "AnalisisIA"},
        )
        print(f"  ORM classes: {len(orm_classes)} extracted")

    # --- Extract CREATE TABLE SQL ---
    sql_targets = {
        "backend/services/odds_snapshots_service.py": BACKEND / "services" / "odds_snapshots_service.py",
        "backend/services/fixture_statistics_service.py": BACKEND / "services" / "fixture_statistics_service.py",
        "backend/services/api_cache_sqlite.py": BACKEND / "services" / "api_cache_sqlite.py",
        "backend/agents/orchestrator.py": BACKEND / "agents" / "orchestrator.py",
        "backend/database.py": BACKEND / "database.py",
        "scripts/compute_prematch_value_signals.py": SCRIPTS / "compute_prematch_value_signals.py",
    }
    raw_sqls: Dict[str, List[str]] = {}
    for label, fp in sql_targets.items():
        if fp.exists():
            sqls = extract_create_tables(fp)
            if sqls:
                raw_sqls[label] = sqls
                print(f"  SQL schemas: {label} → {len(sqls)} statements")

    # --- Extract routes ---
    all_routes: Dict[str, List[RouteInfo]] = {}
    routers_dir = BACKEND / "routers"
    if routers_dir.is_dir():
        for rf in sorted(routers_dir.glob("*.py")):
            if rf.name.startswith("__"):
                continue
            routes = extract_routes(rf)
            if routes:
                label = str(rf.relative_to(PROJECT_ROOT))
                all_routes[label] = routes
                print(f"  Routes: {rf.name} → {len(routes)} endpoints")

    # --- Extract env vars ---
    py_files = list(BACKEND.rglob("*.py")) + list(SCRIPTS.rglob("*.py"))
    py_files.append(PROJECT_ROOT / "backend" / "main.py")
    env_vars = extract_env_vars(py_files)
    print(f"  Env vars: {len(env_vars)} unique keys")

    # --- Render all sections ---
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    header = textwrap.dedent(f"""\
    # Avenor.ai — Auditoria Tecnica

    > Documento generado automaticamente por `scripts/generate_audit_doc.py` via AST.
    > Ultima generacion: {now_utc}
    > Proyeccion determinista del estado del codigo fuente.

    ---

    """)

    sections = [
        header,
        render_section_1(),
        render_section_2(),
        render_section_3(),
        render_section_4(all_constants),
        render_section_5(),
        render_section_6(orm_classes, raw_sqls),
        render_section_7(),
        render_section_8(all_routes),
        render_section_9(env_vars),
        render_section_10(),
        render_section_11(),
        render_section_12(),
    ]

    content = "\n---\n\n".join(sections)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(content, encoding="utf-8")

    line_count = content.count("\n") + 1
    print(f"\nDone: {OUTPUT} ({line_count} lines)")


if __name__ == "__main__":
    main()
