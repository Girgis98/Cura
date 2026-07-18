import { expect, test, type Page } from "@playwright/test";

type TestRole = "patient" | "agent" | "admin";

const users: Record<TestRole, { id: string; email: string; display_name: string; role: TestRole }> = {
  patient: {
    id: "patient-e2e",
    email: "patient@cura.example.com",
    display_name: "Pat Demo",
    role: "patient"
  },
  agent: {
    id: "agent-e2e",
    email: "agent@cura.example.com",
    display_name: "Ari Representative",
    role: "agent"
  },
  admin: {
    id: "admin-e2e",
    email: "admin@cura.example.com",
    display_name: "Ada Admin",
    role: "admin"
  }
};

async function installApiMocks(page: Page, role: TestRole) {
  const user = users[role];
  let invalidateStoredSession = false;

  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname;

    if (pathname.endsWith("/auth/login") && request.method() === "POST") {
      const requestBody = request.postDataJSON() as { email?: string } | null;
      if (requestBody?.email !== user.email) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Invalid credentials" })
        });
        return;
      }

      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          access_token: `e2e-${role}-token`,
          token_type: "bearer",
          expires_in: 3_600,
          user: {
            ...user,
            status: "active",
            created_at: "2026-01-01T00:00:00Z"
          }
        })
      });
      return;
    }

    if (pathname.endsWith("/auth/me")) {
      if (invalidateStoredSession) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Token is no longer valid" })
        });
        return;
      }
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          ...user,
          status: "active",
          created_at: "2026-01-01T00:00:00Z"
        })
      });
      return;
    }

    if (pathname.endsWith("/knowledge-bases") && request.method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              id: "knowledge-base-e2e",
              name: "Synthetic patient guide",
              description: "General health information from an approved knowledge base.",
              visibility: "public",
              status: "published",
              owner_id: null,
              ingestion_settings: {
                chunk_size_tokens: 400,
                chunk_overlap_tokens: 60,
                minimum_chunk_tokens: 40
              },
              retrieval_settings: {
                dense_top_k: 20,
                lexical_top_k: 20,
                result_limit: 6
              },
              published_at: "2026-01-01T00:00:00Z",
              created_at: "2026-01-01T00:00:00Z",
              updated_at: "2026-01-01T00:00:00Z"
            }
          ]
        })
      });
      return;
    }

    if (pathname.endsWith("/conversations") && request.method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: [], next_cursor: null })
      });
      return;
    }

    if (pathname.endsWith("/agent/queue")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: [], next_cursor: null })
      });
      return;
    }

    if (pathname.endsWith("/agent/active")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: [], next_cursor: null })
      });
      return;
    }

    if (pathname.endsWith("/knowledge-base-requests/mine")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: [], next_cursor: null })
      });
      return;
    }

    await route.fulfill({
      status: 404,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Unexpected API request in shell-v2 test" })
    });
  });

  return {
    invalidateStoredSession: () => {
      invalidateStoredSession = true;
    }
  };
}

async function signIn(page: Page, role: TestRole) {
  const user = users[role];
  await page.goto("/login");
  await page.getByLabel("Email").fill(user.email);
  await page.getByLabel("Password").fill("demo-password-2026");
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("shell v2 patient lands on home with goal-oriented nav", async ({ page }) => {
  await installApiMocks(page, "patient");
  await signIn(page, "patient");

  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByRole("heading", { name: /Hello/ })).toBeVisible();
  await expect(page.getByRole("link", { name: "Ask Cura" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Knowledge spaces" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Home" }).first()).toBeVisible();
});

test("shell v2 restores a valid tab session after refresh", async ({ page }) => {
  await installApiMocks(page, "patient");
  await signIn(page, "patient");
  await expect(page).toHaveURL(/\/home$/);

  await page.reload();

  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByRole("heading", { name: /Hello/ })).toBeVisible();
  await expect(page.getByRole("link", { name: "Ask Cura" }).first()).toBeVisible();
});

test("shell v2 clears a restored session after the API rejects its token", async ({ page }) => {
  const api = await installApiMocks(page, "patient");
  await signIn(page, "patient");
  await expect(page).toHaveURL(/\/home$/);
  api.invalidateStoredSession();

  await page.reload();

  await expect(page.getByRole("heading", { name: "Sign in to view this workspace" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Ask Cura" })).toHaveCount(0);
});

test("shell v2 patient can open Ask Cura from home", async ({ page }) => {
  await installApiMocks(page, "patient");
  await signIn(page, "patient");
  await page.getByRole("link", { name: "Ask Cura" }).first().click();

  await expect(page).toHaveURL(/\/chat$/);
  await expect(page.getByRole("heading", { name: "Cura health information assistant" })).toBeVisible();
});

test("shell v2 admin sees Escalations and AI setup labels", async ({ page }) => {
  await installApiMocks(page, "admin");
  await signIn(page, "admin");

  await expect(page).toHaveURL(/\/admin$/);
  await expect(page.getByRole("link", { name: "Overview" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Escalations" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "AI setup" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Ask Cura" })).toHaveCount(0);
});

test("shell v2 my-knowledge-bases aliases to catalog filter", async ({ page }) => {
  await page.goto("/my-knowledge-bases");
  await expect(page).toHaveURL(/\/knowledge-bases\?filter=mine/);

  await installApiMocks(page, "patient");
  await signIn(page, "patient");
  await page.getByRole("link", { name: "Knowledge spaces" }).first().click();
  await page.getByRole("tab", { name: "Mine" }).click();

  await expect(page).toHaveURL(/\/knowledge-bases\?filter=mine/);
  await expect(page.getByRole("heading", { name: "My knowledge bases" })).toBeVisible();
});
