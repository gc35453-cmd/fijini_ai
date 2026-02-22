# Frontend Bundle Note

Fecha de medición: 2026-02-22

## Contexto

Se aplicaron dos cambios para reducir el chunk principal del frontend:

1. Code splitting por rutas con `React.lazy` + `Suspense` en `frontend/src/router/router.tsx`.
2. `manualChunks` en `frontend/vite.config.ts` para separar vendors (`react`, `react-router`, `recharts`, `axios`, UI libs).

## Comando usado

```bash
cd frontend && npm run build
```

## Resultado antes vs después

| Métrica | Antes | Después |
|---|---:|---:|
| Chunk JS principal | `dist/assets/index-DfHEI21c.js` = **802.84 kB** | `dist/assets/index-DkbdPs77.js` = **11.75 kB** |
| Gzip chunk principal | **225.72 kB** | **4.36 kB** |
| Warning `> 500 kB` | Sí | No |

## Chunks relevantes generados después

- `charting-vendor` = 374.81 kB (gzip 103.43 kB)
- `react-vendor` = 142.23 kB (gzip 45.63 kB)
- `router-vendor` = 65.05 kB (gzip 22.19 kB)
- `http-vendor` = 36.28 kB (gzip 14.69 kB)
- `ui-vendor` = 14.86 kB (gzip 3.45 kB)

El peso total no desaparece; se distribuye en chunks cacheables y cargados bajo demanda por ruta.
