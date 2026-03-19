import { expect, test, type Page } from "@playwright/test";

const SETTINGS_WITH_ADVANCED = {
  compactMode: false,
  oddsFormat: "decimal",
  homePage: "dashboard",
  timezone: "UTC",
  confirmBeforeRegisterBet: true,
  showAdvancedTools: true,
  activeTab: "general",
};

const BASE_SUMMARY = {
  total_bets: 0,
  pending: 0,
  wins: 0,
  losses: 0,
  win_rate: null,
  roi_sum: 0,
  roi_avg: null,
  breakdown_by_market: [],
  breakdown_by_book: [],
};

async function bootstrapAuthAndCommonRoutes(page: Page) {
  await page.addInitScript((settings) => {
    window.localStorage.setItem("access_token", "e2e-token");
    window.localStorage.setItem("fijini.settings.v1", JSON.stringify(settings));
  }, SETTINGS_WITH_ADVANCED);

  await page.route("**/usuarios/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: 1,
        email: "admin@example.com",
        is_active: true,
      }),
    });
  });

  await page.route("**/papertrade/summary**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(BASE_SUMMARY),
    });
  });

  await page.route("**/papertrade/bets**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ count: 0, items: [] }),
    });
  });

  await page.route("**/papertrade/calibration-report**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        n_samples: 0,
        brier_score: null,
        log_loss: null,
        ece: null,
        buckets: [],
        by_market: {},
      }),
    });
  });

  await page.route("**/pipeline/observability**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        timestamp_utc: "2026-02-23T12:00:00Z",
        operating_day_utc: "2026-02-23",
        latest_run: null,
        stale_fixtures_results: {
          is_stale: false,
          threshold_minutes: 180,
          last_updated_at_utc: "2026-02-23T11:59:00Z",
        },
        matches_for_operating_day: 8,
        no_matches_for_operating_day: false,
        failed_runs_streak: 0,
        failed_last_run: false,
        alerts: [],
      }),
    });
  });

  await page.route("**/pipeline/scheduler", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        enabled: true,
        running: true,
        next_run_utc: "2026-02-24T03:15:00Z",
      }),
    });
  });
}

async function expectLegacySettingsMigration(page: Page) {
  await expect
    .poll(async () =>
      page.evaluate(() => ({
        newSettings: window.localStorage.getItem("avenor.settings.v1"),
        oldSettings: window.localStorage.getItem("fijini.settings.v1"),
      })),
    )
    .toEqual({
      newSettings: JSON.stringify(SETTINGS_WITH_ADVANCED),
      oldSettings: null,
    });
}

test("panel refleja estados pending/running/success/failed y bloqueo de acciones", async ({ page }) => {
  await bootstrapAuthAndCommonRoutes(page);

  await page.route(/\/pipeline\/runs(?:\?.*)?$/, async (route) => {
    if (route.request().method() !== "GET") {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        count: 4,
        items: [
          {
            id: 700,
            operating_day_utc: "2026-02-23",
            status: "pending",
            trigger_source: "manual",
            requested_by: "admin@example.com",
            dry_run: false,
            created_at_utc: "2026-02-23T10:00:00Z",
            started_at_utc: null,
            finished_at_utc: null,
            updated_at_utc: "2026-02-23T10:00:00Z",
            error_message: null,
            summary: {},
            logs: [],
            reused: false,
          },
          {
            id: 701,
            operating_day_utc: "2026-02-23",
            status: "running",
            trigger_source: "scheduler",
            requested_by: null,
            dry_run: false,
            created_at_utc: "2026-02-23T10:05:00Z",
            started_at_utc: "2026-02-23T10:05:10Z",
            finished_at_utc: null,
            updated_at_utc: "2026-02-23T10:05:20Z",
            error_message: null,
            summary: {},
            logs: [],
            reused: false,
          },
          {
            id: 702,
            operating_day_utc: "2026-02-23",
            status: "success",
            trigger_source: "manual",
            requested_by: "admin@example.com",
            dry_run: true,
            created_at_utc: "2026-02-23T09:50:00Z",
            started_at_utc: "2026-02-23T09:50:05Z",
            finished_at_utc: "2026-02-23T09:55:00Z",
            updated_at_utc: "2026-02-23T09:55:00Z",
            error_message: null,
            summary: {},
            logs: [],
            reused: false,
          },
          {
            id: 703,
            operating_day_utc: "2026-02-23",
            status: "failed",
            trigger_source: "manual",
            requested_by: "admin@example.com",
            dry_run: false,
            created_at_utc: "2026-02-23T09:40:00Z",
            started_at_utc: "2026-02-23T09:40:10Z",
            finished_at_utc: "2026-02-23T09:41:00Z",
            updated_at_utc: "2026-02-23T09:41:00Z",
            error_message: "ingest failed",
            summary: {},
            logs: [],
            reused: false,
          },
        ],
      }),
    });
  });

  await page.goto("/papertrade");
  await expectLegacySettingsMigration(page);

  await expect(page.getByText("Control de corrida diaria")).toBeVisible();
  await expect(page.getByRole("cell", { name: "PENDIENTE" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "EJECUTANDO" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "OK" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "ERROR" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Ejecutar corrida diaria" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Dry-run" })).toBeDisabled();
});

test("panel muestra transición hacia success", async ({ page }) => {
  await bootstrapAuthAndCommonRoutes(page);

  let runCreated = false;
  await page.route(/\/pipeline\/runs(?:\?.*)?$/, async (route) => {
    const method = route.request().method();
    if (method === "POST") {
      runCreated = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: 810,
          operating_day_utc: "2026-02-23",
          status: "pending",
          trigger_source: "manual",
          requested_by: "admin@example.com",
          dry_run: false,
          created_at_utc: "2026-02-23T10:00:00Z",
          started_at_utc: null,
          finished_at_utc: null,
          updated_at_utc: "2026-02-23T10:00:00Z",
          error_message: null,
          summary: {},
          logs: [],
          reused: false,
        }),
      });
      return;
    }

    const runsPayload = !runCreated
      ? { count: 0, items: [] }
      : {
          count: 1,
          items: [
            {
              id: 810,
              operating_day_utc: "2026-02-23",
              status: "running",
              trigger_source: "manual",
              requested_by: "admin@example.com",
              dry_run: false,
              created_at_utc: "2026-02-23T10:00:00Z",
              started_at_utc: "2026-02-23T10:00:05Z",
              finished_at_utc: null,
              updated_at_utc: "2026-02-23T10:00:10Z",
              error_message: null,
              summary: {},
              logs: [],
              reused: false,
            },
          ],
        };

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(runsPayload),
    });
  });

  await page.route(/\/pipeline\/runs\/810$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: 810,
        operating_day_utc: "2026-02-23",
        status: "success",
        trigger_source: "manual",
        requested_by: "admin@example.com",
        dry_run: false,
        created_at_utc: "2026-02-23T10:00:00Z",
        started_at_utc: "2026-02-23T10:00:05Z",
        finished_at_utc: "2026-02-23T10:01:00Z",
        updated_at_utc: "2026-02-23T10:01:00Z",
        error_message: null,
        summary: {},
        logs: [],
      }),
    });
  });

  await page.goto("/papertrade");
  await expectLegacySettingsMigration(page);
  await page.getByRole("button", { name: "Ejecutar corrida diaria" }).click();
  await expect(page.getByText("Corrida #810 encolada para 2026-02-23.")).toBeVisible();

  await expect(page.getByText("Corrida #810 finalizada correctamente.")).toBeVisible({ timeout: 15_000 });
});

test("panel muestra transición hacia failed", async ({ page }) => {
  await bootstrapAuthAndCommonRoutes(page);

  let runCreated = false;
  let runsListAfterCreateCount = 0;
  await page.route(/\/pipeline\/runs(?:\?.*)?$/, async (route) => {
    const method = route.request().method();
    if (method === "POST") {
      runCreated = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: 811,
          operating_day_utc: "2026-02-23",
          status: "pending",
          trigger_source: "manual",
          requested_by: "admin@example.com",
          dry_run: false,
          created_at_utc: "2026-02-23T10:00:00Z",
          started_at_utc: null,
          finished_at_utc: null,
          updated_at_utc: "2026-02-23T10:00:00Z",
          error_message: null,
          summary: {},
          logs: [],
          reused: false,
        }),
      });
      return;
    }

    if (runCreated) runsListAfterCreateCount += 1;
    const runsPayload = !runCreated
      ? { count: 0, items: [] }
      : runsListAfterCreateCount <= 1
        ? {
            count: 1,
            items: [
              {
                id: 811,
                operating_day_utc: "2026-02-23",
                status: "running",
                trigger_source: "manual",
                requested_by: "admin@example.com",
                dry_run: false,
                created_at_utc: "2026-02-23T10:00:00Z",
                started_at_utc: "2026-02-23T10:00:05Z",
                finished_at_utc: null,
                updated_at_utc: "2026-02-23T10:00:10Z",
                error_message: null,
                summary: {},
                logs: [],
                reused: false,
              },
            ],
          }
        : {
            count: 1,
            items: [
              {
                id: 811,
                operating_day_utc: "2026-02-23",
                status: "failed",
                trigger_source: "manual",
                requested_by: "admin@example.com",
                dry_run: false,
                created_at_utc: "2026-02-23T10:00:00Z",
                started_at_utc: "2026-02-23T10:00:05Z",
                finished_at_utc: "2026-02-23T10:01:00Z",
                updated_at_utc: "2026-02-23T10:01:00Z",
                error_message: "sync odds timeout",
                summary: {},
                logs: [],
                reused: false,
              },
            ],
          };

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(runsPayload),
    });
  });

  await page.route(/\/pipeline\/runs\/811$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: 811,
        operating_day_utc: "2026-02-23",
        status: "failed",
        trigger_source: "manual",
        requested_by: "admin@example.com",
        dry_run: false,
        created_at_utc: "2026-02-23T10:00:00Z",
        started_at_utc: "2026-02-23T10:00:05Z",
        finished_at_utc: "2026-02-23T10:01:00Z",
        updated_at_utc: "2026-02-23T10:01:00Z",
        error_message: "sync odds timeout",
        summary: {},
        logs: [],
      }),
    });
  });

  await page.goto("/papertrade");
  await expectLegacySettingsMigration(page);
  await page.getByRole("button", { name: "Ejecutar corrida diaria" }).click();
  await expect(page.getByRole("cell", { name: "sync odds timeout" })).toBeVisible({ timeout: 15_000 });
});
