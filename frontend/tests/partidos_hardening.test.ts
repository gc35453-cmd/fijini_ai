import test from "node:test";
import assert from "node:assert/strict";

import type { PartidoResponse } from "../src/types/index.js";
import {
  shiftUtcIsoDay,
  toMatchVM,
  utcTodayIsoDay,
} from "../src/features/partidos/viewModels.js";
import {
  filterMatches,
  resolveEffectiveOperatingDay,
} from "../src/features/partidos/listLogic.js";

function buildPartido(overrides: Partial<PartidoResponse> = {}): PartidoResponse {
  return {
    id: 1,
    equipo_local: "Home Team",
    equipo_visitante: "Away Team",
    liga: "Bundesliga",
    ...overrides,
  };
}

test("default muestra solo hoy operativo UTC", () => {
  const todayUtc = "2026-02-22";
  const tomorrowUtc = shiftUtcIsoDay(todayUtc, 1);

  const todayMatch = toMatchVM(
    buildPartido({
      id: 10,
      kickoff_utc: `${todayUtc}T12:00:00Z`,
      operating_day_utc: todayUtc,
      provider_status: "NS",
      status_category: "SCHED",
    }),
  );
  const tomorrowMatch = toMatchVM(
    buildPartido({
      id: 20,
      kickoff_utc: `${tomorrowUtc}T12:00:00Z`,
      operating_day_utc: tomorrowUtc,
      provider_status: "NS",
      status_category: "SCHED",
    }),
  );

  const filtered = filterMatches([todayMatch, tomorrowMatch], {
    operatingDayUtc: todayUtc,
    statusFilter: "SCHED",
    search: "",
  });

  assert.deepEqual(
    filtered.map((item) => item.id),
    [10],
  );
});

test("LIVE y ENDED usan estado oficial del backend, sin heuristica por minutos", () => {
  const liveVm = toMatchVM(
    buildPartido({
      id: 31,
      kickoff_utc: "2030-01-01T20:00:00Z",
      operating_day_utc: "2030-01-01",
      provider_status: "1H",
      status_category: "LIVE",
    }),
  );
  const endedVm = toMatchVM(
    buildPartido({
      id: 32,
      kickoff_utc: "2030-01-01T22:00:00Z",
      operating_day_utc: "2030-01-01",
      provider_status: "FT",
      status_category: "ENDED",
    }),
  );

  assert.equal(liveVm.status, "LIVE");
  assert.equal(endedVm.status, "ENDED");
});

test("se excluyen partidos sin kickoff/operating day valido", () => {
  const operatingDayUtc = utcTodayIsoDay(new Date("2026-02-22T10:00:00Z"));

  const validVm = toMatchVM(
    buildPartido({
      id: 41,
      kickoff_utc: `${operatingDayUtc}T14:00:00Z`,
      operating_day_utc: operatingDayUtc,
      provider_status: "NS",
      status_category: "SCHED",
    }),
  );
  const missingKickoffVm = toMatchVM(
    buildPartido({
      id: 42,
      provider_status: "NS",
      status_category: "SCHED",
    }),
  );

  const filtered = filterMatches([validVm, missingKickoffVm], {
    operatingDayUtc,
    statusFilter: "SCHED",
    search: "",
  });

  assert.deepEqual(
    filtered.map((item) => item.id),
    [41],
  );
});

test("LIVE/ENDED fuerzan coherencia con hoy UTC", () => {
  const selectedOperatingDay = "2026-02-20";
  const todayUtc = "2026-02-22";

  assert.equal(
    resolveEffectiveOperatingDay(selectedOperatingDay, "LIVE", todayUtc),
    todayUtc,
  );
  assert.equal(
    resolveEffectiveOperatingDay(selectedOperatingDay, "ENDED", todayUtc),
    todayUtc,
  );
  assert.equal(
    resolveEffectiveOperatingDay(selectedOperatingDay, "SCHED", todayUtc),
    selectedOperatingDay,
  );
});
