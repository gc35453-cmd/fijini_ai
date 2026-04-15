# Avenor.ai - Architecture Roadmap V2

## 1. Visión Técnica: El "Qué" (Desglose de Funcionalidades)
Avenor.ai se encuentra en una transición evolutiva desde un sistema cuantitativo directo (V1) a un **Sistema Multi-Agente Deliberativo (V2)** enriquecido con una capa cognitiva local. 

El núcleo estadístico y de ML (XGBoost/LightGBM) seguirá calculando EVs, edges prematch y controlará el sizing (Kelly), pero la etapa V2 madura el diseño arquitectónico introduciendo inteligencia situacional, resiliencia estocástica y escalabilidad operativa mediante:

- **Evidence Store (Almacén de Evidencia Estructurada):** Motor de base de datos dedicada a la ingestión pre-pipeline de factores "soft" (lesiones críticas, suspensiones, clima, cambios de entrenador o alta motivación).
- **Scout Async Fetchers:** Framework de extracción concurrente especializado en obtener datos desde APIs externas de capa gratuita y scraping de RSS.
- **Capa Cognitiva Merv Autónoma:** Reemplazo escalonado de Gemini-Flash por Modelos LLM Locales (GGUF, ej. Qwen2.5-3B) parametrizados con gramáticas GBNF deterministas, que toman como "ground truth" a la Evidence Store sin requerir conectividad de red para inferir.
- **Analyst & Ops Reporting (Batch Analytics):** Un módulo autónomo centrado en observabilidad. Detecta degradación estadística a lo largo del tiempo (Calibration/ECE Drift vs baseline), analiza la evolución del CLV tras cierre y resume balances (drawdown y peak bankroll).
- **Domain Tuning (LoRA):** El estado final. Fine-tuning de los LLMs locales alimentándolos con el log histórico de Merv, XGBoost y `paper_bets`, logrando un modelo experto capaz de dar explicaciones humanas del raciocinio y auditar.

---

## 2. Justificación Estratégica: El "Por Qué" (Business & Tech Case)

Como Lead Architect, defino la adopción de estas arquitecturas no como un "feature ad-hoc", sino como un pilar necesario para la fase operativa real:

1. **Incremento Estructural del "Edge" Predictivo:** Nuestro modelo primario mastica números en bruto (xG, posesión, corners), lo cual modela perfectamente el comportamiento promedio dictado en cuotas. Históricamente falla en escenarios altamente anómalos o coyunturales (ej. rotación de plantilla post-Champions). La capa *Evidence Store + Context Agent* asiste únicamente en la fase de `EscalationGate` deteniendo el "Kelly Sizing" frente a incertidumbres, actuando como el mejor escudo de mitigación de riesgo dinámico (Risk Mitigation Shield).
2. **Soberanía e Inmunidad de Costes Operativos (Zero-Cost):** Basar el razonamiento cualitativo en APIs cerradas comerciales viola el concepto fundacional "free-tier/hobbyist" del pipeline de Avenor. Merv v1+ asienta el modelo con inferencia en CPU/RAM o GPU local de forma gratuita, evadiendo limitantes y dependencias del Vendor Lock-in a la vez que protege la IP de datos.
3. **Observabilidad Preventiva:** El ecosistema de apuestas presenta una degradación contínua donde el "Edge" desaparece a medida que las casas de apuestas se ajustan. El sistema *Analyst & Ops* interviene inyectando perfiles de CLV (Closing Line Value). Evalúa en bloque las métricas ECE/Brier y alerta preventivamente si los algoritmos principales sufren ceguera de mercado.
4. **Mantenibilidad y Clean Architecture:** Segregar el contexto/Web-surfing en `Scout Fetchers` independientes permite abstraer fallos de red en lugar de integrarlos directamente dentro de los propios cálculos del *Consensus Engine*.

---

## 3. Execution Blueprint: El "Cómo" (Plan de Implementación y Diseño de Módulos)

El abordaje arquitectónico exige separar las responsabilidades. Así se estructurarán y mapearán los nuevos clústeres al árbol del proyecto:

### Fase 1: Evidence Store y Scout Framework
**Patrón de diseño:** Tareas Batch asíncronas con persistencia SQLite separada del CRUD core.
*Objetivo:* Traer la información clave antes de que despierte el pipeline de pronósticos diarios.

- `backend/services/evidence_store/`
  - `[NUEVO] init_evidence.py`: Script responsable de esquematizar la DB inyectando o migrando las tablas `evidence_facts` y `evidence_raw` con timestamps de TTL estrictos (`expires_at`).
  - `[NUEVO] provider_protocol.py`: Define el contrato y la interface Base a cumplir por todos los Scrapers.
- `backend/agents/scout/`
  - `[NUEVO] fetcher_injuries.py`: Extrae asíncronamente bajas médicas de Transfermarkt/RSS o endpoints preestablecidos.
  - `[NUEVO] fetcher_weather.py`: Wrapper para recuperar el clima del día de partido vía un provider gratuito (OpenWeatherMap).
  - `[NUEVO] scout_orchestrator.py`: Invocado temprano por APScheduler. Usa `asyncio.gather` para mandar los fetchers a volar en paralelo imponiendo un `timeout` agresivo para asegurar rapidez. 

### Fase 2: Robustecer Merv y Acoplar RAG (ContextAgent)
**Patrón de diseño:** Prompt Injection in-memory/Stateless Data retrieval.
*Objetivo:* El Agente Cognitivo lee la Evidence Store en lugar de consultar Google (Gemini).

- `backend/agents/`
  - `[MODIFICADO] context_agent.py`: La lógica de ruteo y fallback actual se altera. El framework consultará contra la *Evidence Store*. Si existen hechos (facts) reportados para un partido (fixture_id), forza el flujo vía *MervLocalProvider* para procesarlos.
  - `[MODIFICADO] merv_local_provider.py`: Ampliación del input prompt, pasándole no solo información superficial, sino inyectando listas JSON de evidencias recuperadas para que sus ajustes `probability_adjustment` se ciñan a esta data.

### Fase 3: Observabilidad Avanzada (Analyst & Ops Ops)
**Patrón de diseño:** Extracción-Transformación-Plasmado (Pipeline pasivo). Generadores estáticos sin uso de LLM para máxima velocidad.

- `scripts/ops/`
  - `[NUEVO] batch_clv_tracker.py`: Job periódico post-liquidación. Escaneará apuestas de recientes `papertrade_value_signals`, las contrastará con la base histórica cerrada (línea Pinnacle en Kickoff) y consolidará métricas de performance vs baseline. 
  - `[NUEVO] generate_performance_digest.py`: Motor de templates basado en Jinja2 para rendir un volcado en MarkDown o CLI amigable. Extrae las métricas calculadas y evalúa "Status Drift".
- `backend/templates/`
  - `[NUEVO] daily_digest.md.j2`: Plantilla que esquematiza los reportes de Analyst/Ops de manera visual. Los outputs se colocarán automáticamente dentro del directorio `docs/audit_artifacts/`.
