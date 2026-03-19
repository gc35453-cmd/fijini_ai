import { expect, test, type Page, type Route } from "@playwright/test";

type PartidoSeed = {
  id: number;
  equipo_local: string;
  equipo_visitante: string;
  liga: string;
  kickoff_utc?: string | null;
  operating_day_utc?: string | null;
  provider_status?: string | null;
  status_category?: string | null;
  fecha?: string | null;
  match_id?: string;
};

const SETTINGS = {
  compactMode: false,
  oddsFormat: "decimal",
  homePage: "dashboard",
  timezone: "UTC",
  confirmBeforeRegisterBet: false,
  showAdvancedTools: false,
  activeTab: "general",
};

function isoUtcDay(offsetDays = 0): string {
  const now = new Date();
  const midnightUtc = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  return new Date(midnightUtc + offsetDays * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
}

function resolveOperatingDay(match: PartidoSeed): string | null {
  if (match.operating_day_utc) return match.operating_day_utc;
  if (match.kickoff_utc) return match.kickoff_utc.slice(0, 10);
  if (match.fecha) return match.fecha.slice(0, 10);
  return null;
}

async function fulfillJson(route: Route, body: unknown, status = 200) {
  await route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

async function bootstrapAuth(page: Page) {
  await page.addInitScript((settings) => {
    window.localStorage.setItem("access_token", "e2e-token");
    window.localStorage.setItem("fijini.settings.v1", JSON.stringify(settings));
    window.localStorage.setItem("fijini.bankroll", "1000");
  }, SETTINGS);

  await page.route("http://localhost:8000/usuarios/me", async (route) => {
    await fulfillJson(route, {
      id: 1,
      email: "qa@example.com",
      is_active: true,
    });
  });
}

async function expectLegacyStorageMigration(page: Page) {
  await expect
    .poll(async () =>
      page.evaluate(() => ({
        newSettings: window.localStorage.getItem("avenor.settings.v1"),
        oldSettings: window.localStorage.getItem("fijini.settings.v1"),
        newBankroll: window.localStorage.getItem("avenor.bankroll"),
        oldBankroll: window.localStorage.getItem("fijini.bankroll"),
      })),
    )
    .toEqual({
      newSettings: JSON.stringify(SETTINGS),
      oldSettings: null,
      newBankroll: "1000",
      oldBankroll: null,
    });
}

test.use({
  viewport: { width: 1600, height: 1000 },
});

test("flujo principal: Partidos -> Oportunidades -> Mis Apuestas -> Analisis IA", async ({ page }) => {
  const API_BASE = "http://localhost:8000";
  const todayUtc = isoUtcDay(0);
  const yesterdayUtc = isoUtcDay(-1);
  const tomorrowUtc = isoUtcDay(1);

  const partidos: PartidoSeed[] = [
    {
      id: 1001,
      equipo_local: "Bayern Munich",
      equipo_visitante: "Borussia Dortmund",
      liga: "Bundesliga",
      kickoff_utc: `${todayUtc}T14:30:00Z`,
      operating_day_utc: todayUtc,
      provider_status: "NS",
      status_category: "SCHED",
      match_id: "M-1001",
    },
    {
      id: 1002,
      equipo_local: "RB Leipzig",
      equipo_visitante: "Bayer Leverkusen",
      liga: "Bundesliga",
      kickoff_utc: `${todayUtc}T16:00:00Z`,
      operating_day_utc: todayUtc,
      provider_status: "1H",
      status_category: "LIVE",
      match_id: "M-1002",
    },
    {
      id: 1003,
      equipo_local: "Eintracht Frankfurt",
      equipo_visitante: "Union Berlin",
      liga: "Bundesliga",
      kickoff_utc: `${todayUtc}T19:00:00Z`,
      operating_day_utc: todayUtc,
      provider_status: "FT",
      status_category: "ENDED",
      match_id: "M-1003",
    },
    {
      id: 1004,
      equipo_local: "Werder Bremen",
      equipo_visitante: "Bochum",
      liga: "Bundesliga",
      kickoff_utc: `${tomorrowUtc}T13:00:00Z`,
      operating_day_utc: tomorrowUtc,
      provider_status: "NS",
      status_category: "SCHED",
      match_id: "M-1004",
    },
    {
      id: 1005,
      equipo_local: "VfB Stuttgart",
      equipo_visitante: "FC Koln",
      liga: "Bundesliga",
      kickoff_utc: `${yesterdayUtc}T18:00:00Z`,
      operating_day_utc: yesterdayUtc,
      provider_status: "FT",
      status_category: "ENDED",
      match_id: "M-1005",
    },
    {
      id: 1006,
      equipo_local: "Mainz 05",
      equipo_visitante: "Hoffenheim",
      liga: "Bundesliga",
      kickoff_utc: `${yesterdayUtc}T17:30:00Z`,
      operating_day_utc: yesterdayUtc,
      provider_status: "1H",
      status_category: "LIVE",
      match_id: "M-1006",
    },
    {
      id: 1007,
      equipo_local: "Sin Fecha FC",
      equipo_visitante: "Unknown United",
      liga: "Bundesliga",
      provider_status: "NS",
      status_category: "SCHED",
      match_id: "M-1007",
    },
  ];

  const recomendaciones = {
    pro: [
      {
        id: 5001,
        partido_id: 1001,
        partido: "Bayern Munich vs Borussia Dortmund",
        mercado: "1X2",
        pick: "Bayern gana",
        probabilidad: 0.74,
        cuota: 1.75,
        liga: "Bundesliga",
        origen: "motor-test",
        categoria: "pro",
        riesgo: "bajo",
        ev: 0.16,
        stake_sugerido: 1.2,
      },
    ],
    valor: [
      {
        id: 5002,
        partido_id: 1001,
        partido: "Bayern Munich vs Borussia Dortmund",
        mercado: "Goles Over/Under",
        pick: "Over 2.5",
        probabilidad: 0.62,
        cuota: 2.05,
        liga: "Bundesliga",
        origen: "motor-test",
        categoria: "valor",
        riesgo: "medio",
        ev: 0.11,
        stake_sugerido: 0.8,
      },
    ],
    sonadoras: [
      {
        id: 5003,
        partido_id: 1001,
        partido: "Bayern Munich vs Borussia Dortmund",
        mercado: "Correct Score",
        pick: "3-2",
        probabilidad: 0.21,
        cuota: 8.5,
        liga: "Bundesliga",
        origen: "motor-test",
        categoria: "sonadora",
        riesgo: "alto",
        ev: 0.09,
        stake_sugerido: 0.3,
      },
    ],
  };

  let latestRecsParams: URLSearchParams | null = null;
  let latestApuestaPayload: Record<string, unknown> | null = null;
  let latestAnalisisPayload: Record<string, unknown> | null = null;

  const apuestasStore: Array<{
    id: number;
    usuario_id: number;
    partido_id: number;
    tipo: string;
    monto: number;
    estado: "pendiente" | "ganada" | "perdida" | "anulada";
  }> = [];

  await bootstrapAuth(page);

  await page.route(`${API_BASE}/partidos/ligas`, async (route) => {
    await fulfillJson(route, ["Bundesliga"]);
  });

  await page.route(new RegExp(`^${API_BASE}/partidos(?:\\?.*)?$`), async (route) => {
    const url = new URL(route.request().url());
    const liga = url.searchParams.get("liga");
    const fechaOperativa = url.searchParams.get("fecha_operativa");

    let items = [...partidos];
    if (liga) {
      items = items.filter((m) => m.liga === liga);
    }
    if (fechaOperativa) {
      items = items.filter((m) => resolveOperatingDay(m) === fechaOperativa);
    }

    await fulfillJson(route, items);
  });

  await page.route(
    new RegExp(`^${API_BASE}/partidos/\\d+/recomendaciones(?:\\?.*)?$`),
    async (route) => {
      latestRecsParams = new URL(route.request().url()).searchParams;
      await fulfillJson(route, recomendaciones);
    },
  );

  await page.route(new RegExp(`^${API_BASE}/partidos/\\d+(?:\\?.*)?$`), async (route) => {
    if (route.request().method() !== "GET") {
      await route.continue();
      return;
    }
    const id = Number(new URL(route.request().url()).pathname.split("/").at(-1));
    const found = partidos.find((m) => m.id === id);
    if (!found) {
      await fulfillJson(route, { detail: "not found" }, 404);
      return;
    }
    await fulfillJson(route, found);
  });

  await page.route(new RegExp(`^${API_BASE}/partidos/analizar(?:\\?.*)?$`), async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    latestAnalisisPayload = body;
    await fulfillJson(route, {
      equipo_local: body.equipo_local ?? "Local",
      equipo_visitante: body.equipo_visitante ?? "Visitante",
      prediccion: {
        win_prob_local: 0.53,
        draw_prob: 0.24,
        win_prob_visitante: 0.23,
      },
      confianza: 0.78,
      kelly: {
        apuesta_sugerida: 0.02,
        amount: 20,
        ev: 0.06,
        recomendacion: "VALUE moderado",
      },
      timestamp: `${todayUtc}T18:00:00Z`,
    });
  });

  await page.route(new RegExp(`^${API_BASE}/apuestas/historial(?:\\?.*)?$`), async (route) => {
    await fulfillJson(route, {
      total: apuestasStore.length,
      page: 1,
      page_size: 20,
      total_pages: 1,
      has_next: false,
      has_prev: false,
      apuestas: apuestasStore,
    });
  });

  await page.route(new RegExp(`^${API_BASE}/apuestas(?:\\?.*)?$`), async (route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    const payload = route.request().postDataJSON() as Record<string, unknown>;
    latestApuestaPayload = payload;
    const created = {
      id: 9000 + apuestasStore.length + 1,
      usuario_id: 1,
      partido_id: Number(payload.partido_id),
      tipo: String(payload.tipo ?? "manual"),
      monto: Number(payload.monto ?? 0),
      estado: "pendiente" as const,
    };
    apuestasStore.unshift(created);
    await fulfillJson(route, created, 201);
  });

  await page.goto("/partidos");
  await expectLegacyStorageMigration(page);

  await expect(page.getByRole("button", { name: "Próximos" })).toBeVisible();
  await expect(page.getByText(`Día operativo UTC: ${todayUtc}.`)).toBeVisible();
  await expect(page.getByText("Bayern Munich").first()).toBeVisible();
  await expect(page.getByText("RB Leipzig")).toHaveCount(0);
  await expect(page.getByText("Eintracht Frankfurt")).toHaveCount(0);
  await expect(page.getByText("Sin Fecha FC")).toHaveCount(0);

  await page.getByRole("button", { name: "Día anterior" }).click();
  await expect(page.getByText(`Día operativo UTC: ${yesterdayUtc}.`)).toBeVisible();

  await page.getByRole("button", { name: "Finalizados" }).click();
  await expect(page.getByText(`Día operativo UTC: ${todayUtc}.`)).toBeVisible();
  await expect(page.getByText("Eintracht Frankfurt").first()).toBeVisible();
  await expect(page.getByText("VfB Stuttgart")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Día anterior" })).toBeDisabled();

  await page.getByRole("button", { name: "En vivo" }).click();
  await expect(page.getByText(`Día operativo UTC: ${todayUtc}.`)).toBeVisible();
  await expect(page.getByText("RB Leipzig").first()).toBeVisible();
  await expect(page.getByText("Mainz 05")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Día anterior" })).toBeDisabled();

  await page.getByRole("button", { name: "Próximos" }).click();
  await expect(page.getByText("Bayern Munich").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Día anterior" })).toBeEnabled();

  await page.getByRole("button", { name: "Ver oportunidades de este partido" }).click();
  await expect(page).toHaveURL(/\/apuestas\?.*partidoId=1001/);
  await expect(page.getByText("Filtrando por partido").first()).toBeVisible();
  await expect(page.getByText("(ID 1001)").first()).toBeVisible();

  await expect(page.locator("span", { hasText: /^PRO$/ }).first()).toBeVisible();
  await expect(page.locator("span", { hasText: /^VALUE$/ }).first()).toBeVisible();
  await expect(page.locator("span", { hasText: /^DREAMER$/ }).first()).toBeVisible();

  const numberInputs = page.locator('input[type="number"]');
  await numberInputs.nth(1).fill("10");
  await numberInputs.nth(2).fill("0.6");
  await page.locator("select").nth(0).selectOption("VALUE");
  await page.locator("select").nth(1).selectOption("prob_desc");

  await page.getByRole("button", { name: "Actualizar" }).click();
  expect(latestRecsParams?.get("cantidad")).toBe("10");
  expect(latestRecsParams?.get("min_probabilidad")).toBe("0.6");
  expect(latestRecsParams?.get("auto_preparar")).toBe("true");

  const dialogPromise = page.waitForEvent("dialog");
  await page.getByRole("button", { name: "Register Bet" }).click();
  const successDialog = await dialogPromise;
  expect(successDialog.message()).toContain("Apuesta registrada.");
  await successDialog.accept();

  expect(latestApuestaPayload).not.toBeNull();
  expect(latestApuestaPayload?.partido_id).toBe(1001);

  await page.getByRole("link", { name: "Mis Apuestas" }).click();
  await expect(page.getByRole("heading", { name: "Mis Apuestas" })).toBeVisible();
  await expect(page.getByText("#1001").first()).toBeVisible();
  await expect(page.getByText("Pendiente").first()).toBeVisible();

  await page.getByRole("link", { name: "Partidos" }).click();
  await expect(page.getByRole("button", { name: "Abrir detalle / Analizar" })).toBeVisible();
  await page.getByRole("button", { name: "Abrir detalle / Analizar" }).click();

  await expect(page).toHaveURL(/\/partidos\/1001$/);
  await page.getByRole("button", { name: "Ejecutar Análisis IA" }).click();
  await expect(page.getByText("Predicción del Modelo").first()).toBeVisible();

  expect(latestAnalisisPayload?.equipo_local).toBe("Bayern Munich");
  expect(latestAnalisisPayload?.equipo_visitante).toBe("Borussia Dortmund");
});
