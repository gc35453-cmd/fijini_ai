# Betfair Direct API — Probe Report

- generated_at_utc: `2026-05-15T04:51:17Z`
- params: `{'hours_ahead': 48, 'target_market_types': ['MATCH_ODDS', 'OVER_UNDER_25'], 'max_market_book_sample': 10, 'liquidity_threshold': 100.0}`

## 1. Resumen ejecutivo

- Verdict: **BETFAIR_DIRECT_NOT_CONFIGURED**
- Reason: Missing one or more required env vars (APP_KEY/USERNAME/PASSWORD).
- Latency: login=Nonems · listCompetitions=Nonems · listMarketCatalogue=Nonems · listMarketBook=Nonems

## 2. Veredicto

**BETFAIR_DIRECT_NOT_CONFIGURED** — Missing one or more required env vars (APP_KEY/USERNAME/PASSWORD).

## 3. Configuración (sin secretos)

```json
{
  "has_app_key": false,
  "has_username": false,
  "has_password": false,
  "has_cert_path": false,
  "has_key_path": false,
  "cert_file_exists": false,
  "key_file_exists": false,
  "cert_file_basename": null,
  "key_file_basename": null
}
```

### App key type

```json
{
  "app_key_type": "unknown",
  "delayed_or_live_requires_manual_confirmation": true,
  "note": "Betfair API no expone tipo de app key; revisar manualmente en developer-console."
}
```

## 4. Login

```json
{
  "login_ok": false,
  "auth_mode": null,
  "error_class": "MissingCredentials",
  "sanitized_error": "BETFAIR_APP_KEY/USERNAME/PASSWORD not all configured",
  "latency_ms": null
}
```

## 5. Competitions mapping

```json
{}
```

## 6. Market catalogue summary

```json
{}
```

## 7. Market book / liquidity summary

```json
null
```

## 8. Latency

```json
{
  "login_ms": null,
  "list_competitions_ms": null,
  "list_market_catalogue_ms": null,
  "list_market_book_ms": null
}
```

## 9. Limitaciones

- Probe es read-only: no llama placeOrders/cancelOrders/replaceOrders/updateOrders.
- No se persiste ninguna odd en database/avenor.db.
- Tipo de app key (delayed vs live) NO se infiere — verificar manualmente en Betfair developer console.
- Liquidez se mide sobre back/lay top-of-book; profundidad real puede variar antes del kickoff.
- Sample limitado a 10 mercados para minimizar carga sobre la API.
- Ventana default 48h; ajustable via --hours-ahead.
- Si el login falla, todos los pasos posteriores se omiten.
- Secretos (app_key, username, password, contenido de certs) NUNCA se loguean.
- Paths de cert/key se reportan sólo como basename — el directorio queda oculto.

## 10. Recomendación siguiente

Credenciales no configuradas. Definir BETFAIR_APP_KEY/USERNAME/PASSWORD (y cert/key si aplica) en el entorno. Reintentar probe.
