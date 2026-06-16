# Opportunity Scanner — Spec técnica (Fase 6a)

Estado: **SPEC ONLY**. No implementar. No tocar producción, scheduler, papertrade, bankroll actual ni DB con writes.
Autor: handoff Fase 6a.
Fecha: 2026-05-14.
Predecesores: Fases 1–5 (B3 + StrategyGate + isotonic + fairprob direct + stacking + multinomial stacking + Goals Poisson + xG Poisson) — ninguna produjo edge robusto sobre Pinnacle fair.

---

## A. Nuevo concepto

**Antes:**
modelo propio → fair_prob → pick.

Implícito: Avenor pretendía batir a Pinnacle con un modelo construido in-house. Fases 1–5 demostraron que no aporta información incremental sobre la línea sharp.

**Nuevo:**
1. Una fuente sharp (`reference_source`) define el `fair_price` del partido (Pinnacle no-vig o Betfair Exchange no-vig).
2. Una fuente ejecutable (`executable_source`) ofrece odds reales accesibles para el usuario (Bet365, Betano, etc. — explícitamente NO 1xBet para dinero real, ver `feedback_1xbet_exchanges`).
3. Avenor detecta `mispricing` (`offered_odds > min_acceptable_odds`).
4. Avenor calcula `stake` automático según Kelly + caps de exposición.
5. Usuario confirma o rechaza. Avenor revalida antes de confirmar.

Avenor deja de ser "ML que predice partidos" y pasa a ser "scanner de discrepancias de precio entre sharp y bookmaker minorista", con bankroll automático y ledger inmutable.

---

## B. Modos soportados (v1)

| Modo | Detecta | Alerta | Reserva bankroll | Stake calc | Confirmable |
|---|---|---|---|---|---|
| `SHADOW` | sí | log / dashboard read-only | no | sí (simulado) | no |
| `SEMI_AUTO` | sí | tarjeta para confirmar | sólo al confirmar | sí | sí, usuario |
| `AUTO` | n/a | n/a | n/a | n/a | n/a |

```
AUTO_BETTING_DISABLED_V1 = True
```

Cualquier intento de ejecutar `AUTO` debe fallar con `ConfigError`. Esto es no-negociable en v1.

Default modo global: `SHADOW`.
Para subir a `SEMI_AUTO` el usuario debe activarlo explícitamente por (league, market, bookmaker).

---

## C. Entidades principales (schema propuesto — sólo spec)

Todas las tablas viven en `database/avenor.db` bajo prefijo `opportunity_*` para aislarlas de `paper_bets` y `bankroll_ledger` actuales. **No se crean en esta fase.**

### C.1 `opportunity_bankrolls`

| Campo | Tipo | Nota |
|---|---|---|
| `id` | INTEGER PK | |
| `name` | TEXT | display, único por usuario |
| `currency` | TEXT | `ARS` / `USD` / `EUR` |
| `bookmaker_id` | INTEGER | FK lógico — un bankroll por bookmaker o por wallet |
| `initial_amount` | REAL | snapshot inicial |
| `available_balance` | REAL | líquido para nuevo stake |
| `reserved_balance` | REAL | stakes confirmados pendientes de settlement |
| `total_equity` | REAL | `available + reserved` (denormalizado, recalculado) |
| `target_amount` | REAL | meta |
| `risk_profile` | TEXT | `CONSERVATIVE`/`STANDARD`/`AGGRESSIVE` |
| `kelly_multiplier` | REAL | derivado del profile pero override permitido |
| `max_stake_pct_bankroll` | REAL | cap por apuesta |
| `daily_loss_limit_pct` | REAL | |
| `max_drawdown_limit_pct` | REAL | drawdown desde peak |
| `status` | TEXT | `ACTIVE`/`PAUSED`/`TARGET_REACHED`/`DRAWDOWN_LIMIT`/`CLOSED` |
| `created_at_utc` | TEXT | |
| `updated_at_utc` | TEXT | |

Índices: `(currency, status)`, `(bookmaker_id, status)`.

Invariantes (validados en app, asertos en tests):
- `available_balance + reserved_balance == total_equity` siempre.
- `available_balance >= 0`, `reserved_balance >= 0`.
- `currency ∈ {ARS, USD, EUR}`.
- No mezclar currencies entre bankroll y bookmaker.
- Cambios de `available_balance`/`reserved_balance` **siempre** vía ledger.

Audit-critical: `initial_amount`, `available_balance`, `reserved_balance`, `status`, `currency`.

### C.2 `opportunity_bankroll_ledger`

Inmutable. Append-only. Único punto válido de mutación de balances.

| Campo | Tipo | Nota |
|---|---|---|
| `id` | INTEGER PK | |
| `bankroll_id` | INTEGER | FK |
| `event_type` | TEXT | ver §E |
| `amount` | REAL | signed (+/-) |
| `currency` | TEXT | redundante para audit |
| `balance_before` | REAL | obligatorio |
| `balance_after` | REAL | obligatorio |
| `reserved_before` | REAL | |
| `reserved_after` | REAL | |
| `related_opportunity_id` | INTEGER NULL | |
| `related_confirmation_id` | INTEGER NULL | |
| `related_settlement_id` | INTEGER NULL | |
| `note` | TEXT NULL | |
| `created_at_utc` | TEXT | |
| `created_by` | TEXT | `system`/`user`/`scanner`/`settlement` |

Índices: `(bankroll_id, created_at_utc)`, `(related_opportunity_id)`.

Invariantes:
- Ledger inmutable: no `UPDATE`, no `DELETE`.
- `balance_after == balance_before + amount` para event_types de cash.
- Para `STAKE_RESERVED`: `available--`, `reserved++` en el mismo row.
- Para `STAKE_RELEASED`: inverso.
- Suma de `amount` desde `INITIAL_DEPOSIT` debe igualar `available + reserved` del bankroll en todo momento (chequeo invariant).

Audit-critical: todas las columnas.

### C.3 `price_opportunities`

| Campo | Tipo | Nota |
|---|---|---|
| `id` | INTEGER PK | |
| `detected_at_utc` | TEXT | |
| `fixture_id` | INTEGER | |
| `league_id` | INTEGER | |
| `kickoff_utc` | TEXT | |
| `market_id` | INTEGER | |
| `market_key` | TEXT | |
| `line` | REAL NULL | |
| `selection_key` | TEXT | `home`/`draw`/`away`/`over`/`under` |
| `reference_source` | TEXT | `api_football_pinnacle`/`betfair_exchange` |
| `reference_bookmaker_id` | INTEGER | |
| `reference_odds` | REAL | sharp price |
| `fair_prob` | REAL | no-vig prob calculada desde sharp |
| `fair_odds` | REAL | `1/fair_prob` |
| `executable_source` | TEXT | `api_football`/`betfair_exchange` |
| `executable_bookmaker_id` | INTEGER | |
| `executable_bookmaker_name` | TEXT | denormalizado |
| `detected_odds` | REAL | offered odds en el momento del detect |
| `current_odds` | REAL | snapshot actual (re-actualizado por scanner) |
| `edge_detected` | REAL | `fair_prob * detected_odds - 1` |
| `edge_current` | REAL | |
| `min_acceptable_odds` | REAL | derivada de `min_edge` |
| `kelly_fraction` | REAL | |
| `kelly_multiplier` | REAL | snapshot en el momento |
| `stake_raw` | REAL | sin caps |
| `stake_final` | REAL | post caps |
| `cap_reason` | TEXT NULL | `max_stake_pct`/`daily`/`fixture`/`bookmaker`/`market`/`balance` |
| `bankroll_id` | INTEGER | FK |
| `currency` | TEXT | snapshot |
| `mode` | TEXT | `SHADOW`/`SEMI_AUTO` |
| `tier` | INTEGER | 1/2/3 |
| `mapping_confidence` | REAL | 0..1 |
| `status` | TEXT | ver §H |
| `ttl_expires_at_utc` | TEXT | |
| `last_validated_at_utc` | TEXT | |
| `terminal_at_utc` | TEXT NULL | |

Índices: `(status, ttl_expires_at_utc)`, `(fixture_id, market_id, selection_key, line)`, `(bankroll_id, status)`, `(executable_bookmaker_id, status)`.

Invariantes:
- Una sola oportunidad **activa** por `(fixture_id, market_id, selection_key, line, executable_bookmaker_id)` simultáneamente.
- Si `mapping_confidence < 1.0` no se crea la oportunidad (ver §P).
- Si `tier == 3` no se crea.
- Si `mode == SHADOW` jamás transiciona a `STAKE_RESERVED`.

Audit-critical: `fair_prob`, `detected_odds`, `current_odds`, `stake_final`, `status`, `bankroll_id`, `mode`, `tier`.

### C.4 `opportunity_quotes`

Append-only. Cada refresh de cuota del scanner se persiste para audit.

| Campo | Tipo |
|---|---|
| `id` | INTEGER PK |
| `opportunity_id` | INTEGER |
| `captured_at_utc` | TEXT |
| `source` | TEXT |
| `bookmaker_id` | INTEGER |
| `odds` | REAL |
| `edge` | REAL |
| `market_status` | TEXT |
| `latency_ms` | INTEGER |
| `raw_snapshot_id` | INTEGER NULL — link a `odds_snapshots.id` |

Índice: `(opportunity_id, captured_at_utc)`.

Invariantes: inmutable.

### C.5 `opportunity_state_events`

Cada transición de estado. Append-only.

| Campo | Tipo |
|---|---|
| `id` | INTEGER PK |
| `opportunity_id` | INTEGER |
| `from_status` | TEXT NULL |
| `to_status` | TEXT |
| `reason` | TEXT NULL |
| `actor` | TEXT | `scanner`/`user`/`scheduler`/`settlement` |
| `created_at_utc` | TEXT |
| `payload_json` | TEXT NULL |

Índice: `(opportunity_id, created_at_utc)`.

Invariantes:
- La última transición debe ser igual al `price_opportunities.status` actual.
- Las transiciones inválidas (ver §H) son rechazadas por la app.

### C.6 `manual_bet_confirmations`

| Campo | Tipo |
|---|---|
| `id` | INTEGER PK |
| `opportunity_id` | INTEGER |
| `confirmed_at_utc` | TEXT |
| `confirmed_odds` | REAL — la cuota mostrada al usuario en el clic |
| `revalidated_odds` | REAL — última revalidación pre-confirm |
| `stake_amount` | REAL |
| `currency` | TEXT |
| `bankroll_id` | INTEGER |
| `manual_bet_external_ref` | TEXT NULL — ticket id del bookmaker (manual input opcional) |
| `notes` | TEXT NULL |
| `user_action` | TEXT | `CONFIRMED` / `REJECTED` |
| `rejection_reason` | TEXT NULL |

Invariantes:
- Una sola confirmación por `opportunity_id`.
- Si `user_action == CONFIRMED`: debe existir row `STAKE_RESERVED` en ledger.
- `revalidated_odds >= min_acceptable_odds` o el server rechaza el confirm.

Audit-critical: todas.

### C.7 `opportunity_settlements`

| Campo | Tipo |
|---|---|
| `id` | INTEGER PK |
| `opportunity_id` | INTEGER |
| `confirmation_id` | INTEGER |
| `settled_at_utc` | TEXT |
| `outcome` | TEXT | `WON`/`LOST`/`VOID`/`HALF_WON`/`HALF_LOST`/`CASHOUT` (v1: WON/LOST/VOID) |
| `closing_odds` | REAL NULL |
| `pnl` | REAL — signed |
| `currency` | TEXT |
| `roi` | REAL |
| `clv` | REAL NULL |
| `slippage` | REAL — `executed_odds - detected_odds` |
| `notes` | TEXT NULL |

Invariantes:
- Un settlement por confirmation.
- `pnl > 0` ⇒ outcome `WON` o `HALF_WON` o `CASHOUT` positivo.
- Debe existir row `BET_WON`/`BET_LOST`/`BET_VOID` correspondiente en ledger.

---

## D. Bankroll

Soporte: `ARS`, `USD`, `EUR`. Un bankroll por bookmaker/wallet/currency.

- `initial_amount` se setea en creación, inmutable.
- `available_balance` muta sólo vía ledger.
- `reserved_balance` muta sólo vía ledger (`STAKE_RESERVED`/`STAKE_RELEASED`).
- `total_equity = available + reserved` — denormalizado, recalculado en cada write.
- `target_amount` editable; `progress_to_target = total_equity / target_amount`.
- `risk_profile` define defaults de Kelly y caps, sobrescribibles.

Status machine:

```
ACTIVE
  → PAUSED            (user)
  → TARGET_REACHED    (auto cuando total_equity >= target_amount)
  → DRAWDOWN_LIMIT    (auto cuando drawdown >= max_drawdown_limit_pct desde peak)
  → CLOSED            (user, terminal)
PAUSED → ACTIVE
TARGET_REACHED → ACTIVE  (user, requiere bump target)
DRAWDOWN_LIMIT → ACTIVE  (user, requiere ack)
```

Reglas multi-divisa v1:
- Cada bookmaker se mapea a UN bankroll (1 currency).
- No mezclar currencies. No conversión automática.
- Reporting consolidado multi-divisa: fuera de v1.

---

## E. Ledger

Event types:

| event_type | sign | mutates available | mutates reserved | requires opportunity |
|---|---|---|---|---|
| `INITIAL_DEPOSIT` | + | sí | no | no |
| `MANUAL_DEPOSIT` | + | sí | no | no |
| `MANUAL_WITHDRAWAL` | − | sí | no | no |
| `STAKE_RESERVED` | 0 | −stake | +stake | sí |
| `STAKE_RELEASED` | 0 | +stake | −stake | sí (cancel/void) |
| `BET_WON` | + | +(stake + pnl) | −stake | sí |
| `BET_LOST` | − | 0 (ya estaba reservado) | −stake | sí |
| `BET_VOID` | 0 | +stake | −stake | sí |
| `BET_CASHOUT` | ± | +payout | −stake | sí |
| `CORRECTION` | ± | configurable | configurable | opt |

Reglas:
- Cada cambio de bankroll debe ser ledger row. No mutación silenciosa.
- `balance_before`/`balance_after` obligatorios y deben coincidir con valor real del bankroll antes/después.
- `related_opportunity_id` obligatorio para eventos `STAKE_*`/`BET_*`.
- Ledger es inmutable: ni `UPDATE` ni `DELETE`. Errores se corrigen con `CORRECTION` (audit-friendly).
- Tests invariant: suma de ledger por bankroll = `total_equity` actual.

---

## F. Stake automático

```
edge          = fair_prob * offered_odds - 1
kelly_fraction = edge / (offered_odds - 1)
stake_raw     = available_balance * kelly_fraction * kelly_multiplier
stake_final   = min(
    stake_raw,
    available_balance * max_stake_pct_bankroll,
    max_daily_exposure_remaining,
    max_fixture_exposure_remaining,
    max_bookmaker_exposure_remaining,
    max_market_exposure_remaining,
    max_league_exposure_remaining,
    available_balance
)
cap_reason = el primer cap que ata (o NULL si stake_raw gana)
```

Reglas:
- `stake` NO editable por usuario. La UI muestra `stake_final` y `cap_reason`.
- Se recalcula **antes** de confirmar (revalidación, ver §G).
- Si `edge_current < min_edge` ⇒ status `EDGE_GONE`.
- Si `stake_final < min_stake` ⇒ status `BELOW_MIN_STAKE`.
- Persistir `kelly_fraction`, `kelly_multiplier`, `stake_raw`, `stake_final`, `cap_reason` para audit.
- `kelly_multiplier` por defecto desde `risk_profile`:
  - `CONSERVATIVE`: 0.10
  - `STANDARD`: 0.25
  - `AGGRESSIVE`: 0.50
  (Quarter Kelly como techo recomendado; full Kelly NO se soporta en v1.)

---

## G. Cuota mínima aceptable

```
min_acceptable_odds = (1 + min_edge) / fair_prob
```

Si en la revalidación pre-confirm `current_odds < min_acceptable_odds`, transicionar a `EDGE_GONE` y rechazar el confirm.

Revalidación catalogada:
| Detección | Status |
|---|---|
| `current_odds < min_acceptable_odds` | `EDGE_GONE` |
| feed reporta market suspendido | `MARKET_SUSPENDED` |
| la línea/handicap cambió (M5 line drift, AH cambio) | `LINE_CHANGED` |
| `market_key` o `selection_key` ya no mapean en el feed | `MAPPING_CHANGED` |
| `now > ttl_expires_at_utc` | `EXPIRED` |

---

## H. Estados de oportunidad

```
DETECTED
  → VALIDATING
VALIDATING
  → READY_TO_CONFIRM        (mode SEMI_AUTO, ok)
  → SHADOW_LOGGED            (mode SHADOW, terminal)
  → BELOW_MIN_STAKE          (terminal)
  → EDGE_GONE                (terminal)
  → MAPPING_CHANGED          (terminal)
  → ERROR                    (terminal)
READY_TO_CONFIRM
  → ODDS_CHANGED             (intermedio, vuelve a VALIDATING)
  → EDGE_GONE                (terminal)
  → BELOW_MIN_STAKE          (terminal)
  → MARKET_SUSPENDED         (terminal)
  → LINE_CHANGED             (terminal)
  → MAPPING_CHANGED          (terminal)
  → EXPIRED                  (terminal — si era válida al expirar: MISSED_VALID_OPPORTUNITY tag)
  → REJECTED_BY_USER         (terminal)
  → CONFIRMED_MANUAL         → STAKE_RESERVED
STAKE_RESERVED
  → SETTLED                  (terminal)
  → VOIDED                   (terminal)
  → CANCELLED                (terminal, manual override)
```

| Estado | Quién emite | Reserva bankroll | Libera bankroll | Terminal |
|---|---|---|---|---|
| `DETECTED` | scanner | no | no | no |
| `VALIDATING` | scanner | no | no | no |
| `READY_TO_CONFIRM` | scanner | no | no | no |
| `ODDS_CHANGED` | scanner | no | no | no |
| `EDGE_GONE` | scanner | no | no | sí |
| `BELOW_MIN_STAKE` | scanner | no | no | sí |
| `MARKET_SUSPENDED` | scanner | no | no | sí |
| `LINE_CHANGED` | scanner | no | no | sí |
| `MAPPING_CHANGED` | scanner | no | no | sí |
| `EXPIRED` | scheduler | no | no | sí |
| `REJECTED_BY_USER` | user | no | no | sí |
| `CONFIRMED_MANUAL` | user | sí | no | no |
| `STAKE_RESERVED` | system | (ya) | no | no |
| `SETTLED` | settlement | no | sí (con pnl) | sí |
| `VOIDED` | settlement | no | sí | sí |
| `CANCELLED` | user/admin | no | sí | sí |
| `SHADOW_LOGGED` | scanner | no | no | sí |
| `ERROR` | system | no | no | sí |

Transiciones inválidas son rechazadas con `IllegalStateTransition` y registradas como `opportunity_state_events.actor=system, reason="illegal"`.

---

## I. Confirmación manual (SEMI_AUTO)

Flujo:

1. Scanner detecta `(fixture, market, selection, line, exec_bookmaker)` con `edge ≥ min_edge`.
2. `status = DETECTED`. Crea oportunidad.
3. `status = VALIDATING`. Revalida cuota + mapping + tier.
4. Stake calc (§F). Si OK: `status = READY_TO_CONFIRM`. TTL armado.
5. UI muestra al usuario:
   - fixture, kickoff, league
   - market, selection, line
   - bookmaker ejecutable
   - `detected_odds` y `current_odds`
   - `min_acceptable_odds`
   - `fair_odds`
   - `edge_current`
   - `stake_final` (no editable), `cap_reason`
   - bankroll/currency disponible
   - countdown `ttl_expires_at_utc`
6. Usuario hace click en **Confirmar** o **Rechazar**.
7. En `Confirmar` el server:
   a. Revalida una última vez (re-pull current odds).
   b. Si `current_odds >= min_acceptable_odds`: crear `manual_bet_confirmations`, ledger `STAKE_RESERVED`, status `STAKE_RESERVED`.
   c. Si no: status `EDGE_GONE` o `ODDS_CHANGED`, no reserva.
8. En `Rechazar`: status `REJECTED_BY_USER`, registra reason opcional.

UX safety:
- Si el usuario clickea pero `current_odds` cambió >1% desde la última vista, mostrar diff y pedir re-confirm.
- Confirmaciones se loguean atómicas (transacción): confirmation + ledger + state_event juntos.

---

## J. Missed opportunities

Cuando un oportunidad `READY_TO_CONFIRM` expira sin acción del usuario:

- `status = EXPIRED`
- Si entre `detected_at_utc` y `ttl_expires_at_utc` la oportunidad **siempre** cumplió `current_odds >= min_acceptable_odds` ⇒ tag `MISSED_VALID_OPPORTUNITY = true`.

Persistir snapshot:
- `would_have_stake` (último `stake_final` calculado).
- `last_valid_odds`.
- `time_valid_seconds`.
- `later_result` (si el fixture ya se jugó, settlement simulado).
- `missed_roi_simulated`.
- `missed_clv` (vs `closing_odds`).

Este conjunto va a `opportunity_settlements` con `outcome = NULL` y flag `simulated = true`, o a una tabla complementaria `opportunity_missed_simulations` — TBD en spec implementación.

Métrica clave: si `MISSED_VALID_OPPORTUNITY` es alto y `missed_roi_simulated` es positivo, indica que la UI/UX o el TTL fallan, no el scanner.

---

## K. Settlement

Trigger: pipeline existente de resultados (`fixtures_results`) o un nuevo `settle_opportunities` step.

Cómo se liquida una `STAKE_RESERVED`:

1. Recuperar `outcome` real del fixture.
2. Resolver según `market_id` y `selection_key`:
   - M1: `home`/`draw`/`away` vs `goals_home`/`goals_away`.
   - M5: `over`/`under` con `line` vs `goals_home + goals_away`.
   - Pushes (`line == total`) ⇒ `VOID`.
3. Calcular:
   - `pnl = stake * (executed_odds - 1)` si `WON`
   - `pnl = -stake` si `LOST`
   - `pnl = 0` si `VOID`
   - `roi = pnl / stake`
   - `closing_odds` desde `odds_snapshots WHERE is_closing=1` matching la fixture/market/selection
   - `clv = (executed_odds / closing_odds) - 1`
   - `slippage = executed_odds - detected_odds`
4. Insertar `opportunity_settlements`.
5. Ledger atómico:
   - `WON` ⇒ `BET_WON` (libera `stake`, suma `stake + pnl` a available).
   - `LOST` ⇒ `BET_LOST` (libera `stake` de reserved, no toca available).
   - `VOID` ⇒ `BET_VOID` (libera `stake` a available).
6. `status = SETTLED` o `VOIDED`. Transacción única.

Half-win/half-loss y cashout: **no soportados en v1**, marcar campos para futuro.

---

## L. Riesgo y límites

Configurables por bankroll, con defaults por `risk_profile`:

| Parámetro | Conservative | Standard | Aggressive |
|---|---|---|---|
| `min_edge` | 0.04 | 0.03 | 0.02 |
| `min_odds` | 1.50 | 1.40 | 1.30 |
| `max_odds` | 5.0 | 7.0 | 10.0 |
| `kelly_multiplier` | 0.10 | 0.25 | 0.50 |
| `max_stake_pct_bankroll` | 0.02 | 0.05 | 0.10 |
| `max_daily_exposure_pct` | 0.10 | 0.20 | 0.30 |
| `max_fixture_exposure_pct` | 0.05 | 0.10 | 0.15 |
| `max_bookmaker_exposure_pct` | 0.50 | 0.75 | 1.0 |
| `max_market_exposure_pct` | 0.30 | 0.50 | 0.75 |
| `max_league_exposure_pct` | 0.30 | 0.50 | 0.75 |
| `daily_loss_limit_pct` | 0.05 | 0.10 | 0.15 |
| `max_drawdown_limit_pct` | 0.15 | 0.25 | 0.35 |
| `cooldown_after_loss_streak` | 3 → 24h | 5 → 12h | 7 → 6h |
| `target_reached_action` | `PAUSE` | `PAUSE` | `RAISE_TARGET` |

`min_stake` absoluto por currency: `EUR 0.50` / `USD 0.50` / `ARS 100` (placeholder, sintonizable).

---

## M. Alcance v1

Hard scope inicial:

- **Pre-match only.** No live.
- **Markets**: `M1` (match_1x2) y `M5` (ou_2_5). Otros markets pasan a backlog.
- **No parlays** ni combinadas.
- **No corners/cards/AH** en v1 (aunque el data de feeds existe — ver §O).
- **No half-win/loss**, **no cashout** en v1.
- **No live odds drift** mientras el partido empieza — TTL se acorta a kickoff − 5min.
- Tiers de elegibilidad por (league × market × bookmaker), ver §N.

---

## N. Tiers

| Tier | Reglas | Acción |
|---|---|---|
| `TIER_1_CONFIRMABLE` | mapping verificado, sharp ref completa, executable bookmaker estable, ≥ N fixtures históricos | SEMI_AUTO permitido |
| `TIER_2_SHADOW_ONLY` | mapping OK pero baja cobertura, o bookmaker no recomendado para dinero real | SHADOW only |
| `TIER_3_BLOCKED` | mapping incompleto, bookmaker no apto, o regulación negativa | no se crea oportunidad |

Reglas concretas (v1):
- `1xBet` ⇒ **TIER_2_SHADOW_ONLY**. No confirmable. Razón: ver `feedback_1xbet_exchanges`.
- `Pinnacle` como executable ⇒ TIER_2_SHADOW_ONLY (es la referencia, no apuestas contra ella en v1).
- `Betfair Exchange` ⇒ TIER_1_CONFIRMABLE si el liquidity check pasa (volumen ≥ €100 en la selection).
- `Bet365` ⇒ TIER_1_CONFIRMABLE si mapping verificado.
- Bookmakers con < 10 fixtures de historia ⇒ TIER_3_BLOCKED hasta calibrar mapping.

Decisión por (league, market, bookmaker) se persiste en `opportunity_tier_config` (TBD).

---

## O. Fuentes de odds (inventario en DB actual)

Fuentes encontradas en `odds_snapshots`:

| `source` | rol propuesto | nota |
|---|---|---|
| `pinnacle_fdc` | **reference_source** (histórico, training) | football-data.co.uk Pinnacle open, sólo histórico |
| `pinnacle_fdc_close` | **reference_source close** (CLV) | Pinnacle close, sólo histórico, para CLV |
| `api_football` con `bookmaker_id=4` (Pinnacle) | **reference_source live** | sharp ref durante operación |
| `betfair_exchange` (`bookmaker_id=100`) | **reference_source live alterno** | fair sharp post-vig adjust |
| `api_football` con `bookmaker_id=11` (1xBet) | **executable_source** sólo SHADOW | flagged unsafe para dinero real |
| `api_football` con `bookmaker_id=8` (Bet365) | **executable_source** TIER_1 candidate | cobertura todavía baja (ver feasibility) |
| `api_football` con `bookmaker_id ∈ {16,21,32,1,2,3,5,7,13}` | candidatos executable | cobertura muy escasa (1–7 rows c/u) — TIER_3 hasta calibrar |
| `free_tier` | desconsiderar para v1 | placeholder, baja muestra |

Rol formalizado:
- `reference_source ∈ {api_football_pinnacle, betfair_exchange}`.
- `executable_source ∈ {api_football, betfair_exchange}` con `bookmaker_id` whitelist.

---

## P. Mapping

Una oportunidad sólo existe si `mapping_confidence == 1.0`. Los campos requeridos para validar mapping:

| Campo | Origen | Validación |
|---|---|---|
| `fixture_id` | api-football canonical | matched in `fixtures_results` |
| `market_id` | id numérico estable (M1=1, M5=5, M8=8, M31=31, M45=45, M80=80) | whitelist v1: {1, 5} |
| `market_key` | string canonical (`match_1x2`, `ou_2_5`) | mapped 1:1 con `market_id` |
| `line` | para markets con líneas (M5/M31), del feed | requerido para M5/M31, null para M1 |
| `selection_key` | canonical (`home`/`draw`/`away`/`over`/`under`) | whitelist por market |
| `provider_selection` | string raw del provider | required para auditoría |
| `bookmaker_id` | id canonical | whitelist por tier |
| `source` | string | whitelist `{api_football, betfair_exchange}` |

Falla de mapping ⇒ no crear oportunidad. Loguear como `opportunity_mapping_failures` (TBD, métrica de calidad de feed).

---

## Q. Métricas del nuevo enfoque

Cada métrica calculada por (currency, bankroll, league, market, bookmaker) y global:

| Métrica | Fuente |
|---|---|
| `opportunities_detected` | count(`price_opportunities`) |
| `opportunities_ready_to_confirm` | count(status=READY_TO_CONFIRM) |
| `opportunities_confirmed` | count(`manual_bet_confirmations.user_action=CONFIRMED`) |
| `opportunities_rejected` | count(REJECTED_BY_USER) |
| `opportunities_expired` | count(EXPIRED) |
| `edge_gone_rate` | EDGE_GONE / (READY_TO_CONFIRM + EDGE_GONE) |
| `avg_edge_detected` | mean(`edge_detected`) |
| `avg_edge_confirmed` | mean(`edge_current` at confirmation) |
| `avg_slippage` | mean(`opportunity_settlements.slippage`) |
| `confirmation_latency` | mean(`confirmed_at` − `READY_TO_CONFIRM` event) |
| `missed_valid_opportunity_count` | tag count |
| `missed_roi_simulated` | sum |
| `confirmed_roi` | sum(`settlements.pnl`) / sum(stake) |
| `confirmed_clv` | mean(`settlements.clv`) |
| `bankroll_growth` | `(total_equity − initial_amount) / initial_amount` |
| `drawdown` | `(peak − current) / peak` |
| `target_progress` | `total_equity / target_amount` |
| `bookmaker_performance` | breakdown |
| `market_performance` | breakdown |
| `league_performance` | breakdown |

---

## R. UI/UX mínimo

Página nueva: **Opportunities**. Independiente de Picks/Performance actuales.

- **Tarjeta de Opportunity** (READY_TO_CONFIRM):
  - encabezado: liga, kickoff, equipos
  - chip: market + selection + line
  - badges: bookmaker ejecutable, currency, tier
  - precios: `detected_odds` → `current_odds`, diff %
  - `min_acceptable_odds` y `fair_odds`
  - `edge_current` %
  - `stake_final` con `cap_reason` tooltip
  - bankroll bar: disponible / reservado / equity
  - countdown TTL
  - **Confirmar** (CTA primaria) / **Rechazar**
- **Vista de bankrolls**: lista por currency, status, equity, meta, progreso, drawdown.
- **Ledger**: timeline por bankroll, filtrable por event_type.
- **Historial de oportunidades**: filtrable por status/league/market/bookmaker.
- **Métricas dashboard**: KPIs §Q.
- **Live status badge**: scanner online/lag.

Reglas UX:
- Stake siempre visible, nunca editable.
- Confirm requiere doble-click si `current_odds` cambió en los últimos 5s.
- Kill switch global visible en header (pausa scanner + bloquea confirms).

---

## S. API/backend endpoints propuestos

Todos requieren auth. Ninguno se implementa en esta fase.

| Método | Path | Función |
|---|---|---|
| `GET` | `/opportunities/active` | lista status ∈ {DETECTED, VALIDATING, READY_TO_CONFIRM, ODDS_CHANGED} |
| `GET` | `/opportunities/{id}` | detalle, incluye quotes y state events |
| `POST` | `/opportunities/{id}/confirm` | revalida + reserva + crea confirmation |
| `POST` | `/opportunities/{id}/reject` | terminal REJECTED_BY_USER |
| `GET` | `/opportunities/history` | filtros por status/league/market/date |
| `GET` | `/opportunities/metrics` | §Q breakdowns |
| `GET` | `/opportunity-bankrolls` | lista por usuario |
| `POST` | `/opportunity-bankrolls` | crea bankroll (initial_amount + currency + bookmaker_id) |
| `PATCH` | `/opportunity-bankrolls/{id}` | edita target, risk_profile, status |
| `POST` | `/opportunity-bankrolls/{id}/deposit` | MANUAL_DEPOSIT |
| `POST` | `/opportunity-bankrolls/{id}/withdraw` | MANUAL_WITHDRAWAL |
| `GET` | `/opportunity-bankrolls/{id}/ledger` | timeline |
| `GET` | `/opportunity-bankrolls/{id}/snapshot` | balances actuales + invariants check |
| `POST` | `/opportunities/kill-switch` | pausa scanner global |

Idempotency: `confirm` y `reject` usan `Idempotency-Key` header (UUID generado por la UI por tarjeta).

---

## T. Scheduler/realtime

Proceso `opportunity_scanner_loop` separado del pipeline actual:

- **scan interval**: 30s pre-match, 15s en hora previa al kickoff.
- **quote refresh interval por oportunidad activa**: 10s.
- **TTL por oportunidad**: 120s desde DETECTED, refresh con cada revalidación válida hasta `kickoff − 5min`.
- **revalidation pre-confirm**: pull síncrono justo antes de aceptar el confirm.
- **lock/concurrency**:
  - una sola instancia del scanner global (PID lock o redis lock).
  - SELECT FOR UPDATE no aplica en SQLite — usar `BEGIN IMMEDIATE` + retry.
- **idempotency**:
  - claves naturales: `(fixture_id, market_id, selection_key, line, executable_bookmaker_id, mode)` para oportunidades activas.
  - confirms idempotentes por `Idempotency-Key`.
- **no conflict con scheduler actual**:
  - el scanner corre en su propio worker.
  - no toca `paper_bets`, `bankroll_ledger`, `prematch_value_signals`.
  - lee `odds_snapshots` (compartido, read-only desde el scanner) y `fixtures_results` (read-only).
  - settlement step posterior al pipeline existente, no antes.

---

## U. Seguridad

- `AUTO_BETTING_DISABLED_V1 = True` — flag hard-coded, no env-overridable.
- `stake` no editable por usuario.
- **Kill switch global** vía endpoint y env var (`OPPORTUNITY_SCANNER_KILL=1` ⇒ scanner no arranca).
- Max exposure caps (§L) hard-enforced server-side.
- **Audit trail**: cada oportunidad debe tener al menos un `opportunity_state_events` por transición y al menos un `opportunity_quotes` por revalidación.
- **Ledger inmutable**: enforced en app (no UPDATE/DELETE) + test invariant.
- Manual confirmation requerido (no auto-bet).
- **Dry-run / SHADOW mode**: default global, hasta que el usuario habilite SEMI_AUTO explícitamente por (league, market, bookmaker).
- Roles: en v1 sólo `user`. Admin override de `CANCELLED`/`CORRECTION` requiere flag explícito en payload.
- Logs: oportunidad y ledger no contienen secretos. PII mínima (sólo `user_id`).

---

## Decisiones abiertas / TBD

- **Tabla `opportunity_tier_config`** vs YAML estático: TBD. Recomendado: YAML chequeado en repo + override en DB.
- **Conversión multi-currency**: descartado v1, pero la spec ya prevé `currency` en todas las tablas.
- **`missed_simulations`** como tabla separada o flag en `opportunity_settlements`: TBD.
- **Liquidity check Betfair Exchange** (volumen disponible) — feed actual no expone esto; requiere upgrade del scraper de Betfair antes de subir a TIER_1.
- **Calibración de `min_edge` por market/bookmaker** — usar `pinnacle_fdc_close` para validar en backtest separado antes de v1.
- **Implementación**: NO inicia hasta GO explícito post-spec.
