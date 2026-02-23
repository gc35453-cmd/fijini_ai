# Endpoint Consumers (Frontend)

Este documento lista los endpoints consumidos por el frontend y dónde se usan.

## Auth
- POST `/usuarios/login` — `frontend/src/store/authStore.ts`
- GET `/usuarios/me` — `frontend/src/store/authStore.ts`, `frontend/src/features/me/MePage.tsx`
- POST `/usuarios/registro` — `frontend/src/api/auth.ts`, `frontend/src/features/auth/RegisterPage.tsx`

## System
- GET `/system/info` — `frontend/src/api/system.ts`, `frontend/src/features/debug/DebugPage.tsx`
- GET `/system/health` — `frontend/src/api/system.ts`, `frontend/src/features/debug/DebugPage.tsx`
- GET `/system/db/tables` — `frontend/src/api/system.ts`, `frontend/src/features/debug/DebugPage.tsx`

## ML
- GET `/ml/status` — `frontend/src/api/mlAdmin.ts`, `frontend/src/features/debug/DebugPage.tsx`
- GET `/ml/metrics` — `frontend/src/api/mlAdmin.ts`, `frontend/src/features/debug/DebugPage.tsx`
- POST `/ml/predict` — `frontend/src/features/debug/DebugPage.tsx`
- POST `/ml/generate-dataset` — `frontend/src/api/mlAdmin.ts`
- POST `/ml/train` — `frontend/src/api/mlAdmin.ts`
- POST `/ml/reload` — `frontend/src/api/mlAdmin.ts`

## Analisis
- GET `/analisis/historial` — `frontend/src/api/analisis.ts`, `frontend/src/features/debug/DebugPage.tsx`
- GET `/analisis/{analisis_id}` — `frontend/src/api/analisis.ts`, `frontend/src/features/debug/DebugPage.tsx`
- DELETE `/analisis/{analisis_id}` — `frontend/src/api/analisis.ts`
- DELETE `/analisis/bulk` — `frontend/src/api/analisis.ts`
- GET `/analisis/stats/resumen` — `frontend/src/api/analisis.ts`, `frontend/src/features/debug/DebugPage.tsx`
- GET `/analisis/exportar` — `frontend/src/api/analisis.ts`, `frontend/src/features/debug/DebugPage.tsx`

## Apuestas
- POST `/apuestas` — `frontend/src/api/apuestas.ts`
- GET `/apuestas/historial` — `frontend/src/api/apuestas.ts`, `frontend/src/features/debug/DebugPage.tsx`
- GET `/apuestas/{apuesta_id}` — `frontend/src/api/apuestas.ts`, `frontend/src/features/debug/DebugPage.tsx`
- PATCH `/apuestas/{apuesta_id}` — `frontend/src/api/apuestas.ts`
- GET `/apuestas/recomendar` — `frontend/src/api/apuestas.ts`, `frontend/src/features/debug/DebugPage.tsx`
- GET `/apuestas/recomendar/categorizadas` — `frontend/src/api/apuestas.ts`, `frontend/src/features/apuestas/ApuestasRecomendarPage.tsx`, `frontend/src/features/debug/DebugPage.tsx`

## Partidos
- GET `/partidos` — `frontend/src/features/partidos/PartidosListPage.tsx`
- GET `/partidos/ligas` — `frontend/src/features/partidos/PartidosListPage.tsx`
- GET `/partidos/{partido_id}` — `frontend/src/features/partidos/PartidoDetallePage.tsx`
- GET `/partidos/{partido_id}/recomendaciones` — `frontend/src/features/partidos/PartidoDetallePage.tsx`
- GET `/partidos-admin/partidos` — `frontend/src/api/partidos.ts`, `frontend/src/features/debug/DebugPage.tsx`
- POST `/partidos-admin/partidos` — `frontend/src/api/partidos.ts`
- GET `/partidos-admin/partidos/{id}` — `frontend/src/api/partidos.ts`, `frontend/src/features/debug/DebugPage.tsx`
- POST `/partidos/analizar` — `frontend/src/api/partidos.ts`

## Papertrade / Pipeline técnico
- GET `/papertrade/summary` — `frontend/src/api/papertrade.ts`, `frontend/src/features/papertrade/PapertradePage.tsx`
- GET `/papertrade/bets` — `frontend/src/api/papertrade.ts`, `frontend/src/features/papertrade/PapertradePage.tsx`
- POST `/papertrade/pick` — `frontend/src/api/papertrade.ts`, `frontend/src/features/papertrade/PapertradePage.tsx`
- POST `/papertrade/settle` — `frontend/src/api/papertrade.ts`, `frontend/src/features/papertrade/PapertradePage.tsx`
- GET `/papertrade/calibration-report` — `frontend/src/features/papertrade/PapertradePage.tsx`
- POST `/pipeline/runs` — `frontend/src/api/pipeline.ts`, `frontend/src/features/papertrade/PapertradePage.tsx`
- GET `/pipeline/runs` — `frontend/src/api/pipeline.ts`, `frontend/src/features/papertrade/PapertradePage.tsx`
- GET `/pipeline/runs/{run_id}` — `frontend/src/api/pipeline.ts`, `frontend/src/features/papertrade/PapertradePage.tsx`
- GET `/pipeline/observability` — `frontend/src/api/pipeline.ts`, `frontend/src/features/papertrade/PapertradePage.tsx`
- GET `/pipeline/scheduler` — `frontend/src/api/pipeline.ts`, `frontend/src/features/papertrade/PapertradePage.tsx`

## Misc
- GET `/` — `frontend/src/features/debug/DebugPage.tsx`
- GET `/health` — `frontend/src/features/debug/DebugPage.tsx`
