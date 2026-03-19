import test from "node:test";
import assert from "node:assert/strict";

import { resolveApiBaseUrl } from "../src/lib/apiClient.js";

test("usa VITE_API_BASE_URL cuando esta definido", () => {
  assert.equal(
    resolveApiBaseUrl("https://api.avenor.ai/"),
    "https://api.avenor.ai",
  );
});

test("en localhost apunta al backend en :8000", () => {
  assert.equal(
    resolveApiBaseUrl(undefined, {
      hostname: "localhost",
      origin: "http://localhost:5173",
      protocol: "http:",
    }),
    "http://localhost:8000",
  );
});

test("en produccion usa mismo origin si no hay env explicita", () => {
  assert.equal(
    resolveApiBaseUrl(undefined, {
      hostname: "avenor.ai",
      origin: "https://avenor.ai",
      protocol: "https:",
    }),
    "https://avenor.ai",
  );
});
