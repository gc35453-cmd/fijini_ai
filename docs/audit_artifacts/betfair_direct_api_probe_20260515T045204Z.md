# Betfair Direct API — Probe Report

- generated_at_utc: `2026-05-15T04:52:04Z`
- params: `{'hours_ahead': 48, 'target_market_types': ['MATCH_ODDS', 'OVER_UNDER_25'], 'max_market_book_sample': 10, 'liquidity_threshold': 100.0}`

## 1. Resumen ejecutivo

- Verdict: **BETFAIR_DIRECT_READY_FOR_SHADOW**
- Reason: Login OK, 10 markets sampled, back/lay sizes present, 9 markets with size ≥ 100.
- Latency: login=1259.7ms · listCompetitions=498.3ms · listMarketCatalogue=2862.4ms · listMarketBook=1147.9ms

## 2. Veredicto

**BETFAIR_DIRECT_READY_FOR_SHADOW** — Login OK, 10 markets sampled, back/lay sizes present, 9 markets with size ≥ 100.

## 3. Configuración (sin secretos)

```json
{
  "has_app_key": true,
  "has_username": true,
  "has_password": true,
  "has_cert_path": true,
  "has_key_path": true,
  "cert_file_exists": true,
  "key_file_exists": true,
  "cert_file_basename": "betfair.crt",
  "key_file_basename": "betfair.key"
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
  "login_ok": true,
  "auth_mode": "cert",
  "latency_ms": 1259.7
}
```

## 5. Competitions mapping

```json
{
  "competitions_total": 152,
  "competitions_mapped_to_internal_leagues": 8,
  "mapped_league_ids": [
    39,
    61,
    71,
    78,
    88,
    94,
    135,
    140
  ],
  "missing_expected_leagues": [
    203
  ],
  "latency_ms": 498.3,
  "mapped_competition_ids": [
    13,
    55,
    59,
    81,
    99,
    117,
    9404054,
    10932509
  ]
}
```

## 6. Market catalogue summary

```json
{
  "catalogues_n": 46,
  "events_n": 23,
  "markets_by_type": {
    "MATCH_ODDS": 23,
    "OVER_UNDER_25": 23
  },
  "earliest_market_start": "2026-05-15T19:00:00Z",
  "latest_market_start": "2026-05-17T00:00:00Z",
  "latency_ms": 2862.4,
  "errors": []
}
```

## 7. Market book / liquidity summary

```json
{
  "sampled_markets_n": 10,
  "price_data_used": [
    "EX_BEST_OFFERS"
  ],
  "runners_total": 24,
  "runners_with_back_price": 24,
  "runners_with_back_size": 24,
  "runners_with_lay_price": 24,
  "runners_with_lay_size": 24,
  "runners_with_last_price_traded": 15,
  "runners_with_total_matched": 0,
  "market_total_matched_sum": 537.81,
  "back_size_stats": {
    "min": 23.97,
    "median": 126.19,
    "max": 1353.43,
    "n": 24
  },
  "lay_size_stats": {
    "min": 15.56,
    "median": 103.54,
    "max": 597.66,
    "n": 24
  },
  "liquid_runners_n": 16,
  "liquid_markets_n": 9,
  "liquid_markets_rate": 0.9,
  "liquidity_threshold": 100.0,
  "latency_ms": 1147.9,
  "errors": [
    {
      "price_data": [
        "EX_BEST_OFFERS",
        "EX_TRADED_VOL",
        "EX_LTP"
      ],
      "error_class": "APIError",
      "sanitized_error": "SportsAPING/v1.0/listMarketBook \nParams: {'marketIds': ['1.257775600', '1.257775603', '1.257768216', '1.257768213', '1.257775348', '1.257775358', '1.257771410', '1.257771404', '1.258002223', '1.258011022'], 'priceProjection': {'priceData': ['EX_BEST_OFFERS', 'EX_TRADED_VOL', 'EX_LTP'], 'exBestOffersOverrides': {}, 'virtualise': True, 'rolloverStakes': False}} \nException: None \nError: {'code': -32602, 'message': 'DSC-0018'} \nFull Response: {'jsonrpc': '2.0', 'error': {'code': -32602, 'message': 'DSC-0018'}, 'id': 1}"
    },
    {
      "price_data": [
        "EX_BEST_OFFERS",
        "EX_LTP"
      ],
      "error_class": "APIError",
      "sanitized_error": "SportsAPING/v1.0/listMarketBook \nParams: {'marketIds': ['1.257775600', '1.257775603', '1.257768216', '1.257768213', '1.257775348', '1.257775358', '1.257771410', '1.257771404', '1.258002223', '1.258011022'], 'priceProjection': {'priceData': ['EX_BEST_OFFERS', 'EX_LTP'], 'exBestOffersOverrides': {}, 'virtualise': True, 'rolloverStakes': False}} \nException: None \nError: {'code': -32602, 'message': 'DSC-0018'} \nFull Response: {'jsonrpc': '2.0', 'error': {'code': -32602, 'message': 'DSC-0018'}, 'id': 1}"
    }
  ]
}
```

## 8. Latency

```json
{
  "login_ms": 1259.7,
  "list_competitions_ms": 498.3,
  "list_market_catalogue_ms": 2862.4,
  "list_market_book_ms": 1147.9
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

Credenciales y feed OK. Implementar Opportunity Scanner real-time en modo SHADOW usando este cliente Betfair como executable. Mantener guardrails de Fase 6c (edge 6–10%, max_odds 6.0, anti-concentración) y acumular ≥200 settled bets antes de evaluar SEMI_AUTO.
