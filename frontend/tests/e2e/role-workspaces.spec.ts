import { expect, test, type Page } from "@playwright/test";

type TestRole = "patient" | "agent" | "moderator" | "review_agent" | "admin";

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
  moderator: {
    id: "moderator-e2e",
    email: "moderator@cura.example.com",
    display_name: "Morgan Moderator",
    role: "moderator"
  },
  review_agent: {
    id: "review-agent-e2e",
    email: "review@cura.example.com",
    display_name: "Riley Reviewer",
    role: "review_agent"
  },
  admin: {
    id: "admin-e2e",
    email: "admin@cura.example.com",
    display_name: "Ada Admin",
    role: "admin"
  }
};

const providerCatalog = {
  items: [
    {
      provider_type: "openrouter",
      display_name: "OpenRouter",
      deployment_modes: ["cloud", "hybrid"],
      access_tier: "unknown",
      sensitive_data_policy: "unreviewed",
      roles: ["generation", "embeddings", "reranking"],
      connection_fields: [
        {
          key: "api_key",
          label: "API key",
          type: "text",
          required: true,
          help_text: null,
          secret: true,
          default_value: null
        },
        {
          key: "application_title",
          label: "Application title",
          type: "text",
          required: false,
          help_text: null,
          secret: false,
          default_value: null
        },
        {
          key: "application_url",
          label: "Application URL",
          type: "url",
          required: false,
          help_text: null,
          secret: false,
          default_value: null
        }
      ]
    }
  ]
};

const embeddingProfile = {
  id: "profile-embedding-e2e",
  name: "Local embeddings",
  role: "embeddings",
  provider_connection_id: "connection-e2e",
  provider_model_id: "text-embedding-3-small",
  settings: {},
  is_enabled: true,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z"
};

const rerankingProfile = {
  id: "profile-reranking-e2e",
  name: "Optional reranker",
  role: "reranking",
  provider_connection_id: "connection-e2e",
  provider_model_id: "reranker-model",
  settings: {},
  is_enabled: true,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z"
};

const activeRuntimeConfiguration = {
  id: "runtime-e2e",
  version: 1,
  deployment_mode: "cloud",
  generation_profile_id: null,
  embedding_profile_id: embeddingProfile.id,
  reranking_profile_id: null,
  safety_profile_id: null,
  context_leaves_private_environment: true,
  local_to_cloud_fallback_allowed: false,
  embedding_index_status: "active",
  activated_at: "2026-01-01T00:00:00Z",
  retired_at: null
};

const readyEmbeddingIndex = {
  id: "index-e2e",
  version: 2,
  provider: "openai",
  model: "text-embedding-3-small",
  dimensions: 1536,
  status: "ready",
  configuration_hash: "e2e-hash",
  activated_at: null,
  retired_at: null
};

const publishedKnowledgeBase = {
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
};

const libraryDocument = {
  id: "library-document-e2e",
  knowledge_base_id: null,
  knowledge_base_ids: [],
  title: "Library medication guide",
  filename: "medication-guide.md",
  version: 1,
  checksum: "library-checksum",
  status: "ready",
  mime_type: "text/markdown",
  page_count: 2,
  chunk_count: 3,
  parser_name: "markdown-it-py",
  embedding_index_version: 1,
  indexed_at: "2026-01-01T00:00:00Z",
  failure_reason: null,
  created_at: "2026-01-01T00:00:00Z"
};

const assignedDocument = {
  ...libraryDocument,
  id: "assigned-document-e2e",
  knowledge_base_id: publishedKnowledgeBase.id,
  knowledge_base_ids: [publishedKnowledgeBase.id],
  title: "Assigned patient guide"
};

const underReviewRequest = {
  id: "request-review-e2e",
  name: "Synthetic private knowledge request",
  description: "Synthetic request used to verify review permissions.",
  requested_visibility: "private",
  state: "under_review",
  requester_id: "patient-e2e",
  reviewer_id: null,
  review_reason: null,
  knowledge_base_id: null,
  validation: {},
  submitted_at: "2026-01-01T00:00:00Z",
  reviewed_at: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z"
};

const draftRequestWithDocument = {
  id: "request-draft-document-e2e",
  name: "Draft with an attached document",
  description: "Synthetic request used to verify hydrated attachment state.",
  requested_visibility: "private",
  state: "draft",
  requester_id: "patient-e2e",
  reviewer_id: null,
  review_reason: null,
  knowledge_base_id: null,
  validation: {},
  submitted_at: null,
  reviewed_at: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z"
};

const draftRequestDetailWithDocument = {
  ...draftRequestWithDocument,
  documents: [
    {
      id: "pending-document-e2e",
      title: "Hypertension handout",
      filename: "02_hypertension_home_management_handout.pdf",
      mime_type: "application/pdf",
      checksum: "e2e-checksum",
      status: "pending_review",
      injection_risk_score: 0,
      failure_reason: null,
      created_at: "2026-01-01T00:00:00Z"
    }
  ],
  events: []
};

const managedPatient = {
  ...users.patient,
  status: "active",
  created_at: "2026-01-01T00:00:00Z"
};

const revokedConversation = {
  id: "revoked-conversation-e2e",
  knowledge_base_id: "revoked-space-e2e",
  state: "AI_ACTIVE",
  assigned_agent: null,
  handoff_reason: null,
  safety_level: "routine",
  runtime_configuration_version: null,
  version: 1,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  closed_at: null
};

type ApiMockOptions = {
  conversations?: object[];
  spaces?: object[];
  requests?: object[];
  requestDetails?: Record<string, object>;
  documents?: object[];
  providerConnections?: object[];
};

async function installApiMocks(page: Page, role: TestRole, options: ApiMockOptions = {}) {
  const user = users[role];
  const conversations = options.conversations ?? [];
  const spaces = options.spaces ?? [publishedKnowledgeBase];
  const requests = options.requests ?? [];
  const documents = options.documents ?? [];
  let providerConnections = [...(options.providerConnections ?? [])];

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

    if (pathname.endsWith("/assistant/status")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          ready: activeRuntimeConfiguration !== null,
          deployment_mode: activeRuntimeConfiguration?.deployment_mode ?? null,
          context_leaves_private_environment:
            activeRuntimeConfiguration?.context_leaves_private_environment ?? false,
          sensitive_data_policy: activeRuntimeConfiguration ? "approved" : null
        })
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

    if (pathname.endsWith("/knowledge-bases") && request.method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: spaces })
      });
      return;
    }

    if (pathname.endsWith("/documents") && request.method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: documents })
      });
      return;
    }

    if (pathname.endsWith("/retrieval/test") && request.method() === "POST") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          index_version: 2,
          dense: {
            enabled: true,
            candidate_count: 2,
            returned_count: 2,
            top_k: 20,
            index_version: 2,
            provider: "vllm",
            model: "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
            skipped_reason: null
          },
          lexical: {
            enabled: true,
            candidate_count: 1,
            returned_count: 1,
            top_k: 20,
            index_version: null,
            provider: null,
            model: null,
            skipped_reason: null
          },
          fusion: {
            enabled: true,
            candidate_count: 3,
            returned_count: 2,
            top_k: 5,
            index_version: null,
            provider: null,
            model: null,
            skipped_reason: null
          },
          reranking: {
            enabled: false,
            candidate_count: 2,
            returned_count: 2,
            top_k: 2,
            index_version: null,
            provider: null,
            model: null,
            skipped_reason: "not_configured"
          },
          items: [
            {
              chunk_id: "retrieval-chunk-e2e",
              rank: 1,
              document_title: "Assigned patient guide",
              document_version: 1,
              page_number: 1,
              section_title: "Overview",
              excerpt: "Synthetic retrieval evidence.",
              dense_rank: 1,
              lexical_rank: 1,
              reranker_rank: null,
              dense_score: 0.91,
              lexical_score: 0.8,
              fusion_score: 0.032,
              reranker_score: null
            }
          ]
        })
      });
      return;
    }

    const assignmentMatch = pathname.match(/\/documents\/([^/]+)\/(assign|unassign)$/);
    if (assignmentMatch && request.method() === "POST") {
      const documentId = assignmentMatch[1];
      const document = documents.find((item) => (item as { id?: string }).id === documentId) as
        | { id: string; knowledge_base_id: string | null; knowledge_base_ids?: string[] }
        | undefined;
      if (document) {
        const payload = request.postDataJSON() as { knowledge_base_id: string };
        const memberships = new Set(document.knowledge_base_ids ?? []);
        if (assignmentMatch[2] === "assign") {
          memberships.add(payload.knowledge_base_id);
        } else {
          memberships.delete(payload.knowledge_base_id);
        }
        document.knowledge_base_ids = [...memberships];
        document.knowledge_base_id = document.knowledge_base_ids[0] ?? null;
      }
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ document })
      });
      return;
    }

    if (/\/knowledge-bases\/[^/]+\/memberships$/.test(pathname) && request.method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: [] })
      });
      return;
    }

    if (pathname.endsWith("/conversations") && request.method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: conversations })
      });
      return;
    }

    if (pathname.endsWith("/knowledge-base-requests/mine")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: requests })
      });
      return;
    }

    if (pathname.endsWith("/knowledge-base-requests/review-capabilities")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          can_approve: role !== "review_agent",
          can_retry_processing: role === "admin" || role === "moderator"
        })
      });
      return;
    }

    if (pathname.endsWith("/users") && request.method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            { ...user, status: "active", created_at: "2026-01-01T00:00:00Z" },
            managedPatient
          ]
        })
      });
      return;
    }

    if (pathname.endsWith("/users") && request.method() === "POST") {
      const payload = request.postDataJSON() as { email: string; display_name: string; role: TestRole; status: string };
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({
          user: {
            id: "created-user-e2e",
            email: payload.email,
            display_name: payload.display_name,
            role: payload.role,
            status: payload.status,
            created_at: "2026-01-01T00:00:00Z"
          }
        })
      });
      return;
    }

    if (/\/users\/[^/]+$/.test(pathname) && request.method() === "PATCH") {
      const payload = request.postDataJSON() as { display_name?: string; role?: string; status?: string };
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          user: {
            ...managedPatient,
            display_name: payload.display_name ?? managedPatient.display_name,
            role: payload.role ?? managedPatient.role,
            status: payload.status ?? managedPatient.status
          }
        })
      });
      return;
    }

    if (/\/users\/[^/]+$/.test(pathname) && request.method() === "DELETE") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ user: { ...managedPatient, display_name: "Renamed Patient", status: "disabled" } })
      });
      return;
    }

    if (pathname.endsWith("/audit-events")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              id: "audit-e2e",
              actor_id: users.admin.id,
              action: "knowledge_base_request.processing_retry_requested",
              resource_type: "knowledge_base_request",
              resource_id: underReviewRequest.id,
              request_id: null,
              trace_id: "trace-e2e",
              metadata: { retried_document_count: 1 },
              created_at: "2026-01-01T00:00:00Z"
            }
          ]
        })
      });
      return;
    }

    if (pathname.endsWith("/knowledge-base-requests/review-queue")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          items: role === "review_agent" ? [underReviewRequest] : []
        })
      });
      return;
    }

    const requestDetailMatch = pathname.match(/\/knowledge-base-requests\/([^/]+)$/);
    if (requestDetailMatch && request.method() === "GET") {
      const requestDetail = options.requestDetails?.[requestDetailMatch[1]];
      if (requestDetail) {
        await route.fulfill({
          contentType: "application/json",
          body: JSON.stringify({ request: requestDetail })
        });
        return;
      }
    }

    if (pathname.endsWith(`/knowledge-base-requests/${underReviewRequest.id}`)) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          request: {
            ...underReviewRequest,
            documents: [],
            events: []
          }
        })
      });
      return;
    }

    if (pathname.endsWith("/providers/catalog")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(providerCatalog)
      });
      return;
    }

    if (pathname.endsWith("/provider-connections/test") && request.method() === "POST") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              id: "test-model-e2e",
              provider_model_id: "test-chat-model",
              display_name: "Test chat model",
              capabilities: {
                chat: true,
                streaming: true,
                embeddings: null,
                reranking: null,
                structured_output: true,
                tool_calling: null,
                vision: null,
                context_window: 4096,
                max_output_tokens: 800,
                embedding_dimensions: null,
                input_cost_per_million: null,
                output_cost_per_million: null,
                capability_source: "provider_metadata",
                last_verified_at: null
              },
              context_window: 4096,
              embedding_dimensions: null,
              pricing: {},
              last_validated_at: null,
              status: "discovered"
            }
          ]
        })
      });
      return;
    }

    if (pathname.endsWith("/provider-connections/local-discovery") && request.method() === "POST") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              provider_type: "infinity",
              display_name: "Infinity embeddings",
              base_url: "http://infinity:7997",
              framework: "infinity",
              source: "catalog",
              roles: ["embeddings"],
              status: "available",
              error: null,
              models: [
                {
                  provider_type: "infinity",
                  provider_display_name: "Infinity embeddings",
                  provider_model_id: "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
                  display_name: "GTE Qwen",
                  capabilities: {
                    chat: null,
                    streaming: null,
                    embeddings: true,
                    reranking: null,
                    structured_output: null,
                    tool_calling: null,
                    vision: null,
                    context_window: 32000,
                    max_output_tokens: null,
                    embedding_dimensions: 1536,
                    input_cost_per_million: null,
                    output_cost_per_million: null,
                    capability_source: "provider_metadata",
                    last_verified_at: null
                  },
                  context_window: 32000,
                  embedding_dimensions: 1536,
                  source: "catalog",
                  installed: false
                }
              ]
            }
          ]
        })
      });
      return;
    }

    if (pathname.endsWith("/provider-connections") && request.method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: providerConnections })
      });
      return;
    }

    if (pathname.endsWith("/provider-connections") && request.method() === "POST") {
      const connection = {
        id: "connection-e2e",
        name: "OpenRouter E2E",
        provider_type: "openrouter",
        deployment_mode: "cloud",
        base_url: null,
        connection_settings: {
          application_title: "Cura e2e",
          application_url: "https://e2e.example"
        },
        secret_hint: "••••e2e",
        status: "valid",
        sensitive_data_policy: "unreviewed",
        access_tier: "unknown",
        last_validated_at: null,
        last_error_code: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z"
      };
      providerConnections = [...providerConnections, connection];
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ connection })
      });
      return;
    }

    if (/\/provider-connections\/[^/]+\/discover-models$/.test(pathname) && request.method() === "POST") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              id: "discovered-model-e2e",
              provider_model_id: "test-chat-model",
              display_name: "Test chat model",
              capabilities: {
                chat: true,
                streaming: true,
                embeddings: null,
                reranking: null,
                structured_output: true,
                tool_calling: null,
                vision: null,
                context_window: 4096,
                max_output_tokens: 800,
                embedding_dimensions: null,
                input_cost_per_million: null,
                output_cost_per_million: null,
                capability_source: "provider_metadata",
                last_verified_at: null
              },
              context_window: 4096,
              embedding_dimensions: null,
              pricing: {},
              last_validated_at: null,
              status: "discovered"
            }
          ]
        })
      });
      return;
    }

    const deleteConnectionMatch = pathname.match(/\/provider-connections\/([^/]+)$/);
    if (deleteConnectionMatch && request.method() === "DELETE") {
      providerConnections = providerConnections.filter(
        (connection) => (connection as { id?: string }).id !== deleteConnectionMatch[1]
      );
      await route.fulfill({ status: 204, body: "" });
      return;
    }

    if (/\/provider-connections\/[^/]+\/models$/.test(pathname)) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: [] })
      });
      return;
    }

    if (pathname.endsWith("/runtime-configurations/current")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ configuration: activeRuntimeConfiguration })
      });
      return;
    }

    if (pathname.endsWith("/runtime-configurations/history")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: [activeRuntimeConfiguration] })
      });
      return;
    }

    if (pathname.endsWith("/model-profiles") && request.method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: [embeddingProfile, rerankingProfile] })
      });
      return;
    }

    if (/\/model-profiles\/[^/]+$/.test(pathname) && request.method() === "PATCH") {
      const payload = request.postDataJSON() as { is_enabled?: boolean };
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ profile: { ...rerankingProfile, is_enabled: payload.is_enabled ?? true } })
      });
      return;
    }

    if (pathname.endsWith("/embedding-indexes")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ items: [readyEmbeddingIndex] })
      });
      return;
    }

    await route.fulfill({
      status: 404,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Unexpected API request in frontend smoke test" })
    });
  });
}

async function signIn(page: Page, role: TestRole) {
  const user = users[role];
  await page.goto("/login");
  await page.getByLabel("Email").fill(user.email);
  await page.getByLabel("Password").fill("demo-password-2026");
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("patient can sign in and render the chat workspace", async ({ page }) => {
  await installApiMocks(page, "patient");
  await signIn(page, "patient");

  await expect(page).toHaveURL(/\/chat$/);
  await expect(page.getByRole("heading", { name: "Cura health information assistant" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Chat", exact: true })).toBeVisible();
  await expect(page.getByText("General health information from an approved knowledge base", { exact: false })).toBeVisible();
  await expect(page.getByText("Assistant ready", { exact: true })).toBeVisible();
});

test("patient composer is blocked when the assistant is not ready", async ({ page }) => {
  await installApiMocks(page, "patient");
  await page.route("**/api/v1/assistant/status", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        ready: false,
        deployment_mode: null,
        context_leaves_private_environment: false,
        sensitive_data_policy: null
      })
    });
  });
  await signIn(page, "patient");

  await expect(page.getByText("Assistant not ready", { exact: true })).toBeVisible();
  await expect(
    page.getByText("An administrator still needs to complete provider setup", { exact: false })
  ).toBeVisible();
  await page.getByLabel("Knowledge base").selectOption(publishedKnowledgeBase.id);
  await expect(page.getByLabel("Your message")).toBeDisabled();
  await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Talk to a representative" })).toBeEnabled();
});

test("admin home shows a provider setup banner when no runtime is active", async ({ page }) => {
  await installApiMocks(page, "admin");
  await page.route("**/api/v1/runtime-configurations/current", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({ configuration: null })
    });
  });
  await signIn(page, "admin");

  await expect(page.getByText("Provider setup required", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open provider setup" }).first()).toBeVisible();
});

test("patient composer sends with Enter and requests a representative with Ctrl+Enter", async ({ page }) => {
  await installApiMocks(page, "patient");
  const conversation = {
    id: "keyboard-shortcut-conversation",
    knowledge_base_id: publishedKnowledgeBase.id,
    state: "AI_ACTIVE",
    assigned_agent: null,
    handoff_reason: null,
    safety_level: "routine",
    runtime_configuration_version: 1,
    version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    closed_at: null
  };
  const postedMessages: string[] = [];
  let streamMessages: object[] = [];
  let handoffRequests = 0;

  await page.route(/\/api\/v1\/conversations$/, async (route) => {
    if (route.request().method() !== "POST") {
      await route.fallback();
      return;
    }
    await route.fulfill({ contentType: "application/json", body: JSON.stringify({ conversation }) });
  });
  await page.route(/\/api\/v1\/conversations\/keyboard-shortcut-conversation$/, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({ contentType: "application/json", body: JSON.stringify({ conversation }) });
      return;
    }
    await route.fallback();
  });
  await page.route(/\/api\/v1\/conversations\/keyboard-shortcut-conversation\/messages$/, async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ conversation, items: streamMessages })
      });
      return;
    }
    postedMessages.push((route.request().postDataJSON() as { content: string }).content);
    const patientMessage = {
      id: `patient-${postedMessages.length}`,
      conversation_id: conversation.id,
      sender_type: "patient",
      content: postedMessages.at(-1),
      status: "completed",
      citations: [],
      evidence_label: null,
      insufficient_evidence: false,
      created_at: "2026-01-01T00:00:01Z"
    };
    const assistantMessage = {
      id: `assistant-${postedMessages.length}`,
      conversation_id: conversation.id,
      sender_type: "assistant",
      content: "Received.",
      status: "completed",
      citations: [],
      evidence_label: null,
      insufficient_evidence: false,
      created_at: "2026-01-01T00:00:02Z"
    };
    const assistantStarted = { ...assistantMessage, content: "", status: "streaming" };
    streamMessages = [patientMessage, assistantMessage];
    const body = [
      `event: message.accepted\ndata: ${JSON.stringify(patientMessage)}`,
      `event: message.started\ndata: ${JSON.stringify(assistantStarted)}`,
      `event: token.delta\ndata: ${JSON.stringify({ message_id: assistantMessage.id, delta: "Received" })}`,
      `event: token.delta\ndata: ${JSON.stringify({ message_id: assistantMessage.id, delta: "." })}`,
      `event: message.completed\ndata: ${JSON.stringify(assistantMessage)}`
    ].join("\n\n");
    await route.fulfill({
      headers: { "content-type": "text/event-stream" },
      body: `${body}\n\n`
    });
  });
  await page.route(/\/api\/v1\/conversations\/keyboard-shortcut-conversation\/handoff\/request$/, async (route) => {
    handoffRequests += 1;
    const queuedConversation = { ...conversation, state: "HUMAN_QUEUED", version: 2 };
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({ conversation: queuedConversation, handoff_event: {} })
    });
  });

  await signIn(page, "patient");
  await page.getByLabel("Knowledge base").selectOption(publishedKnowledgeBase.id);
  const composer = page.getByLabel("Your message");
  await expect(composer).toBeEnabled();
  await expect(page.getByLabel("Keyboard shortcuts")).toContainText("Enter to send");

  await composer.fill("line one");
  await composer.press("Shift+Enter");
  await composer.type("line two");
  await expect(composer).toHaveValue("line one\nline two");

  await composer.fill("hello from the keyboard");
  await composer.press("Enter");
  await expect.poll(() => postedMessages).toEqual(["hello from the keyboard"]);
  await expect(page.getByText("Received.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Helpful", exact: true }).click();
  await expect(page.getByText("Thanks — you marked this answer helpful.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Helpful", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Not helpful", exact: true }).click();
  await expect(page.getByText("Thanks — your feedback helps us improve this answer.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Not helpful", exact: true })).toHaveAttribute("aria-pressed", "true");

  await composer.fill("please connect me to a representative");
  await composer.press("Control+Enter");
  await expect.poll(() => handoffRequests).toBe(1);
  await expect(page.getByText("A healthcare representative has been requested.", { exact: false })).toBeVisible();
});

test("patient can browse an approved knowledge base before starting a new conversation", async ({ page }) => {
  await installApiMocks(page, "patient");
  await signIn(page, "patient");

  await page.getByRole("link", { name: "Knowledge bases", exact: true }).click();

  await expect(page).toHaveURL(/\/knowledge-bases$/);
  await expect(page.getByRole("heading", { name: "Available knowledge bases" })).toBeVisible();
  await expect(page.getByText("Synthetic patient guide", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Start new conversation" })).toBeVisible();
});

test("patient sees a safe recovery path instead of a revoked conversation transcript", async ({ page }) => {
  await installApiMocks(page, "patient", { conversations: [revokedConversation] });
  await signIn(page, "patient");

  await page.getByRole("button", { name: /Knowledge base/ }).click();

  await expect(page.getByText("its transcript cannot be opened", { exact: false })).toBeVisible();
  await expect(page.getByText("Choose another approved space", { exact: false })).toBeVisible();
});

test("patient can reach a private knowledge-space request from primary navigation", async ({ page }) => {
  await installApiMocks(page, "patient");
  await signIn(page, "patient");

  await page.getByRole("link", { name: "Request a space", exact: true }).click();

  await expect(page).toHaveURL(/\/knowledge-base-requests$/);
  await expect(page.getByRole("heading", { name: "Request a knowledge base" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Save request draft" })).toBeVisible();
});

test("patient sees attached draft documents after a request-list refresh", async ({ page }) => {
  await installApiMocks(page, "patient", {
    requests: [draftRequestWithDocument],
    requestDetails: { [draftRequestWithDocument.id]: draftRequestDetailWithDocument }
  });
  await signIn(page, "patient");

  await page.getByRole("link", { name: "Request a space", exact: true }).click();

  await expect(page.getByRole("heading", { name: draftRequestWithDocument.name })).toBeVisible();
  await expect(page.getByText("1 document is attached. Review the files, then submit for human review.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Submit for review" })).toBeVisible();
  await expect(page.getByText("Add at least one document", { exact: false })).toHaveCount(0);
});

test("agent can sign in and render the escalation console", async ({ page }) => {
  await installApiMocks(page, "agent");
  await signIn(page, "agent");

  await expect(page).toHaveURL(/\/agent$/);
  await expect(page.getByRole("heading", { name: "Escalation console" })).toBeVisible();
  await expect(page.getByText("No conversations are awaiting claim.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Agent", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Chat", exact: true })).toHaveCount(0);
});

test("review agent can inspect requests without being offered a forbidden approval action", async ({ page }) => {
  await installApiMocks(page, "review_agent");
  await signIn(page, "review_agent");

  await expect(page).toHaveURL(/\/review$/);
  await page.getByRole("button", { name: underReviewRequest.name }).click();

  await expect(page.getByText("This role can validate, request changes, or reject.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve and queue indexing" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Request changes" })).toBeVisible();
});

test("moderator can curate knowledge and review requests but cannot open admin systems", async ({ page }) => {
  await installApiMocks(page, "moderator", { documents: [assignedDocument, libraryDocument] });
  await signIn(page, "moderator");

  await expect(page).toHaveURL(/\/admin\/knowledge-base$/);
  await expect(page.getByRole("heading", { name: "Synthetic patient guide sources" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Knowledge( base)?$/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Review( queue)?$/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /AI setup|Providers/ })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Users & roles", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Audit logs", exact: true })).toHaveCount(0);

  await page.getByRole("link", { name: /Review( queue)?$/ }).click();
  await expect(page).toHaveURL(/\/review$/);
  await expect(page.getByRole("heading", { name: "Knowledge-base review queue" })).toBeVisible();
  await expect(page.getByText("No active submissions.", { exact: true })).toBeVisible();
});

test("admin can sign in and render administration", async ({ page }) => {
  await installApiMocks(page, "admin");
  await signIn(page, "admin");

  await expect(page).toHaveURL(/\/admin$/);
  await expect(page.getByRole("heading", { name: "Foundation administration is ready" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open knowledge base" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Providers", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Users & roles", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Audit logs", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Chat", exact: true })).toHaveCount(0);
});

test("admin can add and remove reusable documents from a space", async ({ page }) => {
  await installApiMocks(page, "admin", { documents: [libraryDocument, assignedDocument] });
  await signIn(page, "admin");
  await page.getByRole("link", { name: "Open knowledge base" }).click();

  await expect(page).toHaveURL(/\/admin\/knowledge-base$/);
  await expect(page.getByRole("heading", { name: "Synthetic patient guide sources" })).toBeVisible();
  await expect(page.getByText("Assigned patient guide", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("All system-ingested sources", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Refresh library" })).toBeVisible();
  await expect(page.getByText("Library medication guide", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Add to selected space" }).click();
  const assignedRow = page.getByRole("row").filter({ hasText: "Library medication guide" }).last();
  await expect(assignedRow.getByRole("button", { name: "Remove from selected space" })).toBeVisible();
  page.once("dialog", (dialog) => void dialog.accept());
  await assignedRow.getByRole("button", { name: "Remove from selected space" }).click();
  await expect(assignedRow.getByRole("button", { name: "Add to selected space" })).toBeVisible();
});

test("admin can remove the last document and leave a space source-free", async ({ page }) => {
  await installApiMocks(page, "admin", { documents: [assignedDocument] });
  await signIn(page, "admin");
  await page.getByRole("link", { name: "Open knowledge base" }).click();

  await expect(page.getByRole("heading", { name: "Synthetic patient guide sources" })).toBeVisible();
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Remove from selected space" }).first().click();

  await expect(page.getByText("No documents are in this space.", { exact: false })).toBeVisible();
  const libraryRow = page.getByRole("row").filter({ hasText: "Assigned patient guide" }).last();
  await expect(libraryRow.getByRole("button", { name: "Add to selected space" })).toBeVisible();
});

test("admin can inspect dense, exact, fusion, and reranking retrieval diagnostics", async ({ page }) => {
  await installApiMocks(page, "admin", { documents: [assignedDocument] });
  await signIn(page, "admin");
  await page.getByRole("link", { name: "Open knowledge base" }).click();

  await page.getByPlaceholder("Ask a known question about the documents…").fill("iron");
  await page.getByRole("button", { name: "Test retrieval" }).click();

  await expect(page.getByRole("heading", { name: "Dense + exact search pipeline" })).toBeVisible();
  await expect(page.getByText("Semantic (dense)", { exact: true })).toBeVisible();
  await expect(page.getByText("Exact / lexical", { exact: true })).toBeVisible();
  await expect(page.getByText("RRF fusion", { exact: true })).toBeVisible();
  await expect(page.getByText("Cross-encoder reranking", { exact: true })).toBeVisible();
  await expect(page.getByText("Synthetic retrieval evidence.", { exact: true })).toBeVisible();
});

test("admin can change a user's fixed role with confirmation and inspect audit history", async ({ page }) => {
  await installApiMocks(page, "admin");
  await signIn(page, "admin");
  await page.getByRole("link", { name: "Users & roles", exact: true }).click();

  await expect(page).toHaveURL(/\/admin\/users$/);
  await expect(page.getByRole("heading", { name: "Users and roles" })).toBeVisible();
  const patientCard = page.getByTestId(`user-card-${managedPatient.id}`);
  await patientCard.getByLabel("Role").selectOption("moderator");
  await patientCard.getByRole("checkbox").check();
  await patientCard.getByRole("button", { name: "Save access" }).click();
  await expect(page.getByText("Pat Demo's access was updated", { exact: false })).toBeVisible();

  await page.getByRole("link", { name: "Audit logs", exact: true }).click();
  await expect(page).toHaveURL(/\/admin\/audit$/);
  await expect(page.getByRole("heading", { name: "Audit history" })).toBeVisible();
  await expect(page.getByText("knowledge_base_request.processing_retry_requested", { exact: true })).toBeVisible();
});

test("admin can add a user, edit profile details, and remove access", async ({ page }) => {
  await installApiMocks(page, "admin");
  await signIn(page, "admin");
  await page.getByRole("link", { name: "Users & roles", exact: true }).click();

  await page.getByLabel("Email", { exact: true }).fill("new-agent@example.com");
  await page.getByLabel("Name", { exact: true }).first().fill("New Agent");
  await page.getByLabel("Temporary password").fill("new-password-123");
  await page.getByLabel("User type").selectOption("agent");
  await page.getByText("I understand the account will be created with this fixed email and selected access.", { exact: true }).click();
  await page.getByRole("button", { name: "Add user", exact: true }).click();
  await expect(page.getByText("New Agent was added", { exact: false })).toBeVisible();

  const patientCard = page.getByTestId(`user-card-${managedPatient.id}`);
  await patientCard.getByLabel("Name", { exact: true }).fill("Renamed Patient");
  await patientCard.locator('input[type="checkbox"]').check();
  await patientCard.getByRole("button", { name: "Save access" }).click();
  await expect(page.getByText("Renamed Patient's access was updated", { exact: false })).toBeVisible();

  await patientCard.locator('input[type="checkbox"]').check();
  await patientCard.getByRole("button", { name: "Remove access" }).click();
  await expect(page.getByText("Renamed Patient's access was removed", { exact: false })).toBeVisible();
});

test("admin can review provider persistence and an embedding-index lifecycle", async ({ page }) => {
  await installApiMocks(page, "admin");
  await signIn(page, "admin");
  await page.getByRole("link", { name: "Open provider setup" }).click();

  await expect(page).toHaveURL(/\/admin\/setup\/providers$/);
  await expect(page.getByRole("heading", { name: "Configure Cura’s AI runtime" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Assign the three model roles" })).toBeVisible();
  await expect(page.getByText("Where should patient data run?", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /Private local/ })).toBeVisible();
  await expect(page.locator('#data-boundary button[aria-pressed="true"]')).toHaveCount(1);
  await expect(page.getByText(/items blocking validation/, { exact: false })).toBeVisible();
  await expect(page.getByText("What each runtime role controls", { exact: false })).toBeVisible();

  await page.getByRole("button", { name: /Controlled hybrid/ }).click();
  await expect(page.getByLabel("Runtime mode")).toHaveValue("hybrid");
  await page.getByLabel("Runtime mode").selectOption("local");
  await expect(page.getByRole("button", { name: /Private local/ })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: /Approved cloud/ }).click();
  await expect(page.getByLabel("Runtime mode")).toHaveValue("cloud");

  await expect(page.getByText("Build, inspect, and activate", { exact: true })).toBeVisible();
  await page.getByText("Build, inspect, and activate", { exact: true }).click();
  await expect(page.getByText("Index v2 · text-embedding-3-small", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Activate", exact: true })).toBeVisible();

  await expect(page.getByRole("tab", { name: /^generation/ })).toBeVisible();
  await expect(page.getByRole("tab", { name: /^embeddings/ })).toBeVisible();
  await expect(page.getByRole("tab", { name: /^reranking/ })).toBeVisible();

  await page.getByRole("button", { name: /Private local/ }).click();
  await page.getByRole("tab", { name: /^embeddings/ }).click();
  await page.getByRole("button", { name: "Find a model", exact: true }).click();
  await page.getByLabel("Model source").selectOption("catalog");
  await page.getByLabel("Local model role").selectOption("embeddings");
  await page.getByRole("button", { name: "Search catalogs" }).click();
  await expect(page.getByText("Catalog search found 1 model across 1 framework.", { exact: true })).toBeVisible();
  await expect(page.getByText("GTE Qwen", { exact: true })).toBeVisible();

  await page.getByRole("tab", { name: /^reranking/ }).click();
  await expect(page.getByText("Saved model profiles", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Disable reranker", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Disable reranker", exact: true }).click();
  await expect(page.getByText("Optional reranker is now disabled.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Enable reranker", exact: true })).toBeVisible();

  await page.getByRole("button", { name: /Approved cloud/ }).click();
  await page.getByRole("tab", { name: /^generation/ }).click();
  if (await page.getByRole("button", { name: "Add connection", exact: true }).isVisible()) {
    await page.getByRole("button", { name: "Add connection", exact: true }).click();
  }
  await page.getByLabel("Connection name").fill("OpenRouter E2E");
  await page.getByLabel("Provider").selectOption("openrouter");
  await page.getByLabel("API key").fill("not-a-real-secret");
  await page.getByLabel("Application title (optional)").fill("Cura e2e");
  await page.getByLabel("Application URL (optional)").fill("https://e2e.example");

  await page.getByRole("button", { name: "Test connection", exact: true }).click();
  await expect(page.getByText("Connection test succeeded. 1 model discovered.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Save to validate", exact: true })).toBeDisabled();
  await page.getByLabel("API key").fill("not-a-real-secret");

  const saveRequest = page.waitForRequest(
    (request) =>
      new URL(request.url()).pathname.endsWith("/provider-connections") &&
      request.method() === "POST"
  );
  await page.getByRole("button", { name: "Save connection" }).click();
  const request = await saveRequest;
  const payload = request.postDataJSON() as Record<string, unknown>;

  expect(payload).toMatchObject({
    name: "OpenRouter E2E",
    provider_type: "openrouter",
    credential: "not-a-real-secret",
    connection_settings: {
      application_title: "Cura e2e",
      application_url: "https://e2e.example"
    }
  });
  expect(payload.connection_settings).not.toHaveProperty("api_key");
  await expect(page.getByText(/Saved OpenRouter E2E and discovered 1 model\./)).toBeVisible();
});

test("admin starts with the active runtime connection selected", async ({ page }) => {
  const activeConnection = {
    id: "connection-e2e",
    name: "Active embedding service",
    provider_type: "openai",
    deployment_mode: "cloud",
    base_url: null,
    connection_settings: {},
    secret_hint: "••••e2e",
    status: "valid",
    sensitive_data_policy: "approved",
    access_tier: "paid",
    last_validated_at: "2026-01-01T00:00:00Z",
    last_error_code: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z"
  };
  await installApiMocks(page, "admin", { providerConnections: [activeConnection] });
  await signIn(page, "admin");
  await page.getByRole("link", { name: "Open provider setup" }).click();

  await page.getByRole("tab", { name: /^embeddings/ }).click();
  await expect(page.getByRole("button", { name: /Active embedding service/ })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: /Active embedding service/ })).toBeVisible();
  await expect(page.getByText("Connection selected", { exact: true })).toBeVisible();
});

test("admin sees a deleted provider connection disappear after refresh", async ({ page }) => {
  const deletableConnection = {
    id: "retirable-connection",
    name: "Retirable provider",
    provider_type: "openrouter",
    deployment_mode: "cloud",
    base_url: null,
    connection_settings: {},
    secret_hint: null,
    status: "valid",
    sensitive_data_policy: "unreviewed",
    access_tier: "unknown",
    last_validated_at: null,
    last_error_code: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z"
  };
  await installApiMocks(page, "admin", { providerConnections: [deletableConnection] });
  await signIn(page, "admin");
  await page.getByRole("link", { name: "Open provider setup" }).click();

  await page.getByText("Manage saved connections", { exact: true }).click();
  await expect(page.getByRole("button", { name: /Retirable provider/ })).toHaveCount(0);
  await expect(page.getByText("Retirable provider", { exact: true })).toBeVisible();
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Delete", exact: true }).click();

  await expect(page.getByText("Retirable provider", { exact: true })).toHaveCount(0);
  await expect(
    page.getByText("Retirable provider was deleted and removed from the provider inventory.", {
      exact: true
    })
  ).toBeVisible();
});
