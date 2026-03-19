import test from "node:test";
import assert from "node:assert/strict";

import { ApiError, apiClient } from "../src/lib/apiClient.js";
import { authStore } from "../src/store/authStore.js";

test("failed login clears auth loading state", async () => {
  authStore.logout();

  const client = apiClient as typeof apiClient & {
    post: (...args: any[]) => Promise<never>;
  };
  const originalPost = client.post;

  client.post = async () => {
    throw new ApiError("Request failed", 401, { detail: "Credenciales inválidas" });
  };

  try {
    await assert.rejects(
      authStore.login({
        username: "missing@example.com",
        password: "bad-password",
      }),
      (error) => error instanceof ApiError && error.status === 401,
    );

    assert.equal(authStore.getState().isLoading, false);
    assert.equal(authStore.getSnapshot().isAuthenticated, false);
  } finally {
    client.post = originalPost;
    authStore.logout();
  }
});
