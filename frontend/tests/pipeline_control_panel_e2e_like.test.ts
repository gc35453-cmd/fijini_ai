import test from "node:test";
import assert from "node:assert/strict";

import type { PipelineRun } from "../src/api/pipeline.js";
import {
  buildPipelineEnqueueMessage,
  findActivePipelineRun,
  pipelineStatusClass,
  pipelineStatusLabel,
  resolvePipelineCompletionFeedback,
  shouldDisablePipelineActions,
} from "../src/features/papertrade/pipelineControlLogic.js";

function buildRun(overrides: Partial<PipelineRun>): PipelineRun {
  return {
    id: 1,
    operating_day_utc: "2026-02-23",
    status: "pending",
    trigger_source: "manual",
    requested_by: "ops@example.com",
    dry_run: false,
    created_at_utc: "2026-02-23T10:00:00Z",
    started_at_utc: "2026-02-23T10:00:10Z",
    finished_at_utc: null,
    updated_at_utc: "2026-02-23T10:00:11Z",
    error_message: null,
    summary: {},
    logs: [],
    reused: false,
    ...overrides,
  };
}

test("panel de corrida mapea estado y estilo para pending/running/success/failed", () => {
  assert.equal(pipelineStatusLabel("pending"), "PENDIENTE");
  assert.equal(pipelineStatusLabel("running"), "EJECUTANDO");
  assert.equal(pipelineStatusLabel("success"), "OK");
  assert.equal(pipelineStatusLabel("failed"), "ERROR");

  assert.equal(pipelineStatusClass("pending"), "text-amber-400");
  assert.equal(pipelineStatusClass("running"), "text-primary");
  assert.equal(pipelineStatusClass("success"), "text-primary");
  assert.equal(pipelineStatusClass("failed"), "text-destructive");
});

test("panel bloquea acciones cuando hay corrida activa pending/running", () => {
  const runs = [
    buildRun({ id: 11, status: "success" }),
    buildRun({ id: 12, status: "running" }),
  ];
  const activeRun = findActivePipelineRun(runs);
  assert.ok(activeRun);
  assert.equal(activeRun?.id, 12);

  assert.equal(
    shouldDisablePipelineActions({
      pipelineActionRunning: false,
      pipelineRunInProgress: activeRun != null,
    }),
    true,
  );
});

test("panel de corrida arma mensaje de encolado y reutilizacion", () => {
  assert.equal(
    buildPipelineEnqueueMessage(
      buildRun({
        id: 21,
        reused: false,
        dry_run: true,
        operating_day_utc: "2026-02-23",
      }),
    ),
    "Corrida #21 encolada para 2026-02-23 (dry-run).",
  );

  assert.equal(
    buildPipelineEnqueueMessage(
      buildRun({
        id: 22,
        reused: true,
        operating_day_utc: "2026-02-23",
      }),
    ),
    "Ya existe una corrida activa para 2026-02-23. Se reutilizo run #22.",
  );
});

test("panel muestra feedback final para success y failed", () => {
  const successFeedback = resolvePipelineCompletionFeedback(
    buildRun({
      id: 31,
      status: "success",
      finished_at_utc: "2026-02-23T11:10:00Z",
    }),
  );
  assert.deepEqual(successFeedback, {
    message: "Corrida #31 finalizada correctamente.",
    error: null,
    shouldReload: true,
  });

  const failedFeedback = resolvePipelineCompletionFeedback(
    buildRun({
      id: 32,
      status: "failed",
      error_message: "fixture ingest timeout",
    }),
  );
  assert.deepEqual(failedFeedback, {
    message: null,
    error: "fixture ingest timeout",
    shouldReload: true,
  });
});
