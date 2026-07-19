"use client";

import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Cloud,
  Cpu,
  Eye,
  EyeOff,
  FlaskConical,
  Info,
  Layers3,
  Loader2,
  Plus,
  Power,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Square,
  Trash2
} from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { StatusBadge } from "@/components/ui/status-badge";
import { apiRequest, isAbortError, isApiError } from "@/lib/api";
import { formatDateTime, titleize } from "@/lib/presentation";
import type {
  DeploymentMode,
  EmbeddingIndex,
  EmbeddingIndexListResponse,
  EmbeddingIndexResponse,
  ConfigurableProfileRole,
  LocalProviderDiscoveryItem,
  LocalProviderDiscoveryResponse,
  ModelProfile,
  ModelProfileListResponse,
  ModelProfileResponse,
  ProviderCatalogEntry,
  ProviderConnection,
  ProviderConnectionResponse,
  ProviderModelsResponse,
  ProviderModel,
  RuntimeConfiguration,
  RuntimeConfigurationListResponse,
  RuntimeConfigurationResponse,
  RuntimeConfigurationValidation,
  SensitiveDataPolicy
} from "@/lib/contracts/providers";
import { cn } from "@/lib/utils";

interface ProviderCatalogResponse {
  items: ProviderCatalogEntry[];
}

interface ConnectionDraft {
  name: string;
  deployment_mode: DeploymentMode;
  sensitive_data_policy: SensitiveDataPolicy;
  allow_local_to_cloud_fallback: boolean;
  privacy_acknowledged: boolean;
  values: Record<string, string>;
}

const providerRoles = ["generation", "embeddings", "reranking", "safety_classifier"] as const;
const configurableProfileRoles = ["generation", "embeddings", "reranking"] as const;

const deploymentIntents = [
  {
    mode: "local" as DeploymentMode,
    label: "Private local",
    description: "Keep prompts, retrieved context, and model traffic inside this deployment.",
    detail: "Ollama · vLLM · Infinity · local Hugging Face",
    icon: Cpu
  },
  {
    mode: "cloud" as DeploymentMode,
    label: "Approved cloud",
    description: "Use a managed provider after reviewing its data and access policy.",
    detail: "OpenAI · Gemini · Anthropic · OpenRouter",
    icon: Cloud
  },
  {
    mode: "hybrid" as DeploymentMode,
    label: "Controlled hybrid",
    description: "Keep embeddings local while allowing an explicitly approved cloud role.",
    detail: "Fallback is opt-in and applies only to new requests",
    icon: Layers3
  }
] as const;

const roleDescriptions: Record<(typeof providerRoles)[number], string> = {
  generation: "Writes the grounded answer and streams it to the patient.",
  embeddings: "Indexes and searches knowledge-base content; changing it creates a new index.",
  reranking: "Optionally improves the order of retrieved evidence before generation.",
  safety_classifier: "Adds a narrow safety signal; deterministic policy remains authoritative."
};

function modelSupportsRole(model: ProviderModel, role: ConfigurableProfileRole): boolean {
  if (model.status !== "validated") {
    return false;
  }
  if (role === "generation") {
    return model.capabilities.chat === true;
  }
  if (role === "embeddings") {
    return model.capabilities.embeddings === true;
  }
  return model.capabilities.reranking === true;
}

const VLLM_ROLE_ENDPOINTS: Record<ConfigurableProfileRole, string> = {
  generation: "http://vllm-chat:8000/v1",
  embeddings: "http://vllm-embeddings:8000/v1",
  reranking: "http://vllm-reranker:8000/v1"
};

function normalizeEndpoint(url: string | null | undefined): string {
  return (url ?? "").trim().replace(/\/+$/, "");
}

function vllmEndpointForRole(role: ConfigurableProfileRole): string {
  return VLLM_ROLE_ENDPOINTS[role];
}

function vllmRoleForEndpoint(url: string | null | undefined): ConfigurableProfileRole | null {
  const normalized = normalizeEndpoint(url);
  for (const [role, endpoint] of Object.entries(VLLM_ROLE_ENDPOINTS) as Array<
    [ConfigurableProfileRole, string]
  >) {
    if (normalizeEndpoint(endpoint) === normalized) {
      return role;
    }
  }
  return null;
}

function defaultConnectionBaseUrl(
  providerType: string,
  role: ConfigurableProfileRole | null,
  fieldDefault: string | number | boolean | null | undefined
): string {
  if (providerType === "vllm" && role) {
    return vllmEndpointForRole(role);
  }
  if (fieldDefault === null || fieldDefault === undefined) {
    return "";
  }
  return String(fieldDefault);
}

const policyOptions: SensitiveDataPolicy[] = [
  "unreviewed",
  "approved",
  "deidentified_only",
  "demo_only",
  "blocked"
];

function freshDraft(mode: DeploymentMode = "local"): ConnectionDraft {
  return {
    name: "",
    deployment_mode: mode,
    sensitive_data_policy: "approved",
    allow_local_to_cloud_fallback: false,
    privacy_acknowledged: true,
    values: {}
  };
}

function connectionTone(status: ProviderConnection["status"]): "positive" | "warning" | "danger" {
  if (status === "valid") {
    return "positive";
  }
  if (status === "invalid") {
    return "danger";
  }
  return "warning";
}

function profileSettings(value: string): Record<string, unknown> {
  if (!value.trim()) {
    return {};
  }
  const parsed: unknown = JSON.parse(value);
  if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") {
    throw new Error("Profile settings must be a JSON object.");
  }
  return parsed as Record<string, unknown>;
}

interface ValidationProgress {
  modelId: string;
  modelName: string;
  providerType: string;
  startedAt: number;
}

function formatElapsed(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  if (mins <= 0) {
    return `${secs}s`;
  }
  return `${mins}m ${secs.toString().padStart(2, "0")}s`;
}

function validationProgressView(progress: ValidationProgress, nowMs: number): {
  label: string;
  detail: string;
  percent: number;
} {
  const elapsedSec = Math.max(0, Math.floor((nowMs - progress.startedAt) / 1000));
  const localHeavy = progress.providerType === "hugging_face_local" || progress.providerType === "ollama";
  const localFast = progress.providerType === "vllm" || progress.providerType === "infinity";
  const scale = localHeavy ? 75 : localFast ? 35 : 20;
  const percent = Math.min(96, Math.max(4, Math.round((1 - Math.exp(-elapsedSec / scale)) * 100)));

  if (localHeavy) {
    if (elapsedSec < 4) {
      return {
        label: "Starting validation…",
        detail: "Contacting the local adapter and preparing a capability probe.",
        percent
      };
    }
    if (elapsedSec < 25) {
      return {
        label: "Loading model weights…",
        detail: "First validation often downloads and loads the model into memory. This can take several minutes.",
        percent
      };
    }
    if (elapsedSec < 90) {
      return {
        label: "Still loading the local model…",
        detail: "Large embedding or chat models stay on this step until weights are ready. Progress continues in the background.",
        percent
      };
    }
    if (elapsedSec < 180) {
      return {
        label: "Warming the model for a probe…",
        detail: "Weights are likely loaded; Cura is running a small embeddings/chat check to confirm the role.",
        percent
      };
    }
    return {
      label: "Validation still running…",
      detail: "Local first-time loads can take 5–15 minutes depending on disk and GPU. Leave this page open until it finishes.",
      percent
    };
  }

  if (localFast) {
    if (elapsedSec < 5) {
      return {
        label: "Probing the local runtime…",
        detail: "Asking the service to confirm this model responds for the selected role.",
        percent
      };
    }
    if (elapsedSec < 30) {
      return {
        label: "Waiting on the runtime…",
        detail: "The endpoint is reachable; the model may still be compiling or loading on the worker.",
        percent
      };
    }
    return {
      label: "Still waiting on the runtime…",
      detail: "If this hangs much longer, check the provider container logs, then retry.",
      percent
    };
  }

  if (elapsedSec < 4) {
    return {
      label: "Sending validation probe…",
      detail: "Calling the provider with a tiny request to verify capabilities.",
      percent
    };
  }
  if (elapsedSec < 20) {
    return {
      label: "Waiting for the provider…",
      detail: "The API has accepted the request and is returning capability results.",
      percent
    };
  }
  return {
    label: "Still waiting for the provider…",
    detail: "Cloud providers are usually quick; a long wait often means network or credential issues.",
    percent
  };
}

export function ProviderSetupWorkspace() {
  const { session } = useAuth();
  const [catalog, setCatalog] = useState<ProviderCatalogEntry[]>([]);
  const [connections, setConnections] = useState<ProviderConnection[]>([]);
  const [selectedProviderType, setSelectedProviderType] = useState("");
  const [selectedConnection, setSelectedConnection] = useState<ProviderConnection | null>(null);
  const [models, setModels] = useState<ProviderModel[]>([]);
  const [modelDiscoveryQuery, setModelDiscoveryQuery] = useState("");
  const [localDiscoverySource, setLocalDiscoverySource] = useState<"catalog" | "runtime">("runtime");
  const [localDiscoveryFramework, setLocalDiscoveryFramework] = useState<"all" | "huggingface" | "vllm" | "ollama" | "infinity">("all");
  const [localDiscoveryRole, setLocalDiscoveryRole] = useState<ConfigurableProfileRole>("generation");
  const [localDiscoveryQuery, setLocalDiscoveryQuery] = useState("");
  const [localDiscoveryResults, setLocalDiscoveryResults] = useState<LocalProviderDiscoveryItem[]>([]);
  const [selectedLocalCandidate, setSelectedLocalCandidate] = useState<string | null>(null);
  const [selectedLocalCandidateModelId, setSelectedLocalCandidateModelId] = useState<string | null>(null);
  const [adoptingCandidateKey, setAdoptingCandidateKey] = useState<string | null>(null);
  const [pendingConnectionBaseUrl, setPendingConnectionBaseUrl] = useState<string | null>(null);
  const [pendingConnectionModelId, setPendingConnectionModelId] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<ModelProfile[]>([]);
  const [embeddingIndexes, setEmbeddingIndexes] = useState<EmbeddingIndex[]>([]);
  const [currentConfig, setCurrentConfig] = useState<RuntimeConfiguration | null>(null);
  const [history, setHistory] = useState<RuntimeConfiguration[]>([]);
  const [draft, setDraft] = useState<ConnectionDraft>(freshDraft());
  const [profileRole, setProfileRole] = useState<ConfigurableProfileRole>("generation");
  const [profileModelId, setProfileModelId] = useState("");
  const [profileSettingsText, setProfileSettingsText] = useState("");
  const [ollamaModelToPull, setOllamaModelToPull] = useState("");
  const [runtimeMode, setRuntimeMode] = useState<DeploymentMode>("local");
  const [runtimeProfileIds, setRuntimeProfileIds] = useState<Record<string, string>>({});
  const [runtimeAcknowledged, setRuntimeAcknowledged] = useState(false);
  const [runtimeFallback, setRuntimeFallback] = useState(false);
  const [validation, setValidation] = useState<RuntimeConfigurationValidation | null>(null);
  const [showSecrets, setShowSecrets] = useState(false);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [setupRole, setSetupRole] = useState<ConfigurableProfileRole | null>(null);
  const [showConnectionForm, setShowConnectionForm] = useState(false);
  const [showModelFinder, setShowModelFinder] = useState(false);
  const [validationProgress, setValidationProgress] = useState<ValidationProgress | null>(null);
  const [validationNowMs, setValidationNowMs] = useState(() => Date.now());
  const connectionSelectionRequest = useRef(0);
  const validationAbortRef = useRef<AbortController | null>(null);

  const accessToken = session?.accessToken;
  const selectedProvider = useMemo(
    () => catalog.find((item) => item.provider_type === selectedProviderType) ?? null,
    [catalog, selectedProviderType]
  );
  const providersForDraftMode = useMemo(
    () => catalog.filter((provider) => provider.deployment_modes.includes(draft.deployment_mode)),
    [catalog, draft.deployment_mode]
  );
  const availableProfileRoles = configurableProfileRoles;
  const roleModels = useMemo(
    () => models.filter((model) => modelSupportsRole(model, profileRole)),
    [models, profileRole]
  );
  const filteredDiscoveredModels = useMemo(() => {
    const query = modelDiscoveryQuery.trim().toLowerCase();
    if (!query) {
      return models;
    }
    return models.filter((model) => {
      const haystack = `${model.display_name} ${model.provider_model_id}`.toLowerCase();
      return haystack.includes(query);
    });
  }, [modelDiscoveryQuery, models]);
  const latestEmbeddingIndex = embeddingIndexes[0] ?? null;
  const embeddingProfile = useMemo(() => {
    const profileId = runtimeProfileIds.embeddings;
    return profileId ? profiles.find((profile) => profile.id === profileId) ?? null : null;
  }, [profiles, runtimeProfileIds.embeddings]);
  const knownEmbeddingDimensions = embeddingProfile?.embedding_dimensions ?? null;
  const activeEmbeddingIndex = embeddingIndexes.find((index) => index.status === "active") ?? null;
  const readyEmbeddingIndex = embeddingIndexes.find((index) => index.status === "ready") ?? null;
  const buildingEmbeddingIndex =
    embeddingIndexes.find((index) => index.status === "building") ?? null;
  const unapprovedPatientConnections = useMemo(() => {
    const selectedProfileIds = [
      runtimeProfileIds.generation,
      runtimeProfileIds.embeddings,
      runtimeProfileIds.reranking,
      runtimeProfileIds.safety_classifier
    ].filter(Boolean);
    const connectionIds = new Set(
      profiles
        .filter((profile) => selectedProfileIds.includes(profile.id))
        .map((profile) => profile.provider_connection_id)
    );
    return connections.filter(
      (connection) => connectionIds.has(connection.id) && connection.sensitive_data_policy !== "approved"
    );
  }, [connections, profiles, runtimeProfileIds]);
  const runtimeBlockers = [
    !runtimeProfileIds.generation ? "Generation model is not assigned" : null,
    !runtimeProfileIds.embeddings ? "Embedding model is not assigned" : null,
    runtimeProfileIds.embeddings && !latestEmbeddingIndex
      ? "Build an embedding index after assigning embeddings"
      : null,
    buildingEmbeddingIndex
      ? `Embedding index v${buildingEmbeddingIndex.version} is still building`
      : null,
    !buildingEmbeddingIndex && readyEmbeddingIndex && !activeEmbeddingIndex
      ? `Activate embedding index v${readyEmbeddingIndex.version} in Advanced`
      : null,
    unapprovedPatientConnections.length > 0
      ? "Set each patient-facing connection Sensitive data policy to Approved"
      : null,
    !runtimeAcknowledged ? "Privacy scope has not been approved for this release" : null
  ].filter((item): item is string => Boolean(item));
  const roleProfile = (role: ConfigurableProfileRole) => {
    const profileId = runtimeProfileIds[role];
    return profileId ? profiles.find((profile) => profile.id === profileId) ?? null : null;
  };
  const selectingConnection = selectedConnection !== null && working === `select-${selectedConnection.id}`;

  useEffect(() => {
    if (!validationProgress) {
      return;
    }
    setValidationNowMs(Date.now());
    const timer = window.setInterval(() => setValidationNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [validationProgress]);

  useEffect(() => {
    return () => {
      validationAbortRef.current?.abort();
    };
  }, []);

  const loadConnections = useCallback(async () => {
    if (!accessToken) {
      return;
    }
    const response = await apiRequest<{ items: ProviderConnection[] }>("/provider-connections", {
      accessToken
    });
    // The API excludes retired connections. Keep this defensive filter here
    // as well so a stale response or an older backend cannot resurrect a
    // connection that was just deleted.
    const visibleConnections = response.items.filter((connection) => connection.status !== "disabled");
    setConnections(visibleConnections);
    setSelectedConnection((current) =>
      current ? visibleConnections.find((connection) => connection.id === current.id) ?? null : current
    );
  }, [accessToken]);

  const loadRuntime = useCallback(async (): Promise<RuntimeConfiguration | null> => {
    if (!accessToken) {
      return null;
    }
    const [current, historical] = await Promise.all([
      apiRequest<RuntimeConfigurationResponse>("/runtime-configurations/current", { accessToken }),
      apiRequest<RuntimeConfigurationListResponse>("/runtime-configurations/history", { accessToken })
    ]);
    setCurrentConfig(current.configuration);
    setHistory(historical.items);
    if (current.configuration) {
      setRuntimeMode(current.configuration.deployment_mode);
      setRuntimeFallback(current.configuration.local_to_cloud_fallback_allowed);
      setRuntimeProfileIds({
        generation: current.configuration.generation_profile_id ?? "",
        embeddings: current.configuration.embedding_profile_id ?? "",
        reranking: current.configuration.reranking_profile_id ?? "",
        safety_classifier: current.configuration.safety_profile_id ?? ""
      });
    }
    return current.configuration;
  }, [accessToken]);

  const loadProfiles = useCallback(async () => {
    if (!accessToken) {
      return;
    }
    const response = await apiRequest<ModelProfileListResponse>("/model-profiles", {
      accessToken
    });
    setProfiles(response.items);
  }, [accessToken]);

  const loadEmbeddingIndexes = useCallback(async () => {
    if (!accessToken) {
      return;
    }
    const response = await apiRequest<EmbeddingIndexListResponse>("/embedding-indexes", {
      accessToken
    });
    setEmbeddingIndexes(response.items);
  }, [accessToken]);

  useEffect(() => {
    if (!accessToken) {
      return;
    }
    setLoading(true);
    void Promise.all([
      apiRequest<ProviderCatalogResponse>("/providers/catalog", { accessToken }),
      loadRuntime(),
      loadConnections(),
      loadProfiles(),
      loadEmbeddingIndexes()
    ])
      .then(([catalogResponse, activeRuntime]) => {
        setCatalog(catalogResponse.items);
        const preferredMode = activeRuntime?.deployment_mode ?? "local";
        const defaultProvider =
          catalogResponse.items.find((item) => item.deployment_modes.includes(preferredMode)) ??
          catalogResponse.items.find((item) => item.deployment_modes.includes("local")) ??
          catalogResponse.items[0];
        if (defaultProvider) {
          setSelectedProviderType(defaultProvider.provider_type);
          setDraft((current) => ({
            ...current,
            deployment_mode: defaultProvider.deployment_modes.includes(preferredMode)
              ? preferredMode
              : defaultProvider.deployment_modes.includes("local")
                ? "local"
                : defaultProvider.deployment_modes[0] ?? "local",
            sensitive_data_policy: defaultProvider.sensitive_data_policy
          }));
        }
      })
      .catch((requestError: unknown) => {
        setError(isApiError(requestError) ? requestError.message : "Unable to load provider setup.");
      })
      .finally(() => setLoading(false));
  }, [accessToken, loadConnections, loadEmbeddingIndexes, loadProfiles, loadRuntime]);

  useEffect(() => {
    if (!accessToken || !embeddingIndexes.some((index) => index.status === "building")) {
      return;
    }
    const timer = window.setInterval(() => {
      void loadEmbeddingIndexes().catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [accessToken, embeddingIndexes, loadEmbeddingIndexes]);

  useEffect(() => {
    if (!selectedProvider) {
      return;
    }
    const candidateModelId = pendingConnectionModelId ?? selectedLocalCandidateModelId;
    setDraft((current) => ({
      ...current,
      deployment_mode: selectedProvider.deployment_modes.includes(current.deployment_mode)
        ? current.deployment_mode
        : selectedProvider.deployment_modes[0] ?? "local",
      sensitive_data_policy: selectedProvider.sensitive_data_policy,
      values: Object.fromEntries(
        selectedProvider.connection_fields.map((field) => [
          field.key,
          field.key === "base_url" && pendingConnectionBaseUrl
            ? pendingConnectionBaseUrl
            : field.key === "model_id" && candidateModelId
              ? candidateModelId
              : field.key === "base_url"
                ? defaultConnectionBaseUrl(
                    selectedProvider.provider_type,
                    setupRole ?? localDiscoveryRole,
                    field.default_value
                  )
                : field.default_value === null || field.default_value === undefined
                  ? ""
                  : String(field.default_value)
        ])
      )
    }));
    if (pendingConnectionBaseUrl) {
      setPendingConnectionBaseUrl(null);
    }
    if (pendingConnectionModelId) {
      setPendingConnectionModelId(null);
    }
  }, [
    localDiscoveryRole,
    pendingConnectionBaseUrl,
    pendingConnectionModelId,
    selectedLocalCandidateModelId,
    selectedProvider,
    setupRole
  ]);

  useEffect(() => {
    if (availableProfileRoles.length > 0 && !availableProfileRoles.includes(profileRole)) {
      setProfileRole(availableProfileRoles[0]);
    }
  }, [availableProfileRoles, profileRole]);

  useEffect(() => {
    if (profileModelId && !roleModels.some((model) => model.provider_model_id === profileModelId)) {
      setProfileModelId("");
    }
  }, [profileModelId, roleModels]);

  function clearLocalCandidate() {
    setSelectedLocalCandidate(null);
    setSelectedLocalCandidateModelId(null);
    setPendingConnectionBaseUrl(null);
    setPendingConnectionModelId(null);
  }

  function changeConnectionDeploymentMode(mode: DeploymentMode) {
    clearLocalCandidate();
    setDraft((current) => ({ ...current, deployment_mode: mode }));
    setRuntimeMode(mode);
    setSelectedProviderType((current) => {
      const currentProvider = catalog.find((provider) => provider.provider_type === current);
      if (currentProvider?.deployment_modes.includes(mode)) {
        return current;
      }
      return catalog.find((provider) => provider.deployment_modes.includes(mode))?.provider_type ?? "";
    });
  }

  function profileChoices(role: (typeof providerRoles)[number]) {
    const configuredId = runtimeProfileIds[role];
    const choices = profiles.filter(
      (profile) => profile.role === role && (profile.is_enabled || profile.id === configuredId),
    );
    if (configuredId && !choices.some((profile) => profile.id === configuredId)) {
      return [
        {
          id: configuredId,
          name: `Missing profile (${configuredId.slice(0, 8)}…)`,
          is_enabled: false,
        },
        ...choices
      ];
    }
    return choices;
  }

  async function toggleProfile(profile: ModelProfile) {
    if (!accessToken || profile.role !== "reranking") {
      return;
    }
    const enabled = !profile.is_enabled;
    setWorking(`profile-toggle-${profile.id}`);
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<ModelProfileResponse>(`/model-profiles/${profile.id}`, {
        method: "PATCH",
        accessToken,
        json: { is_enabled: enabled },
      });
      setProfiles((current) => current.map((item) => item.id === profile.id ? response.profile : item));
      if (!enabled && runtimeProfileIds.reranking === profile.id) {
        setRuntimeProfileIds((current) => ({ ...current, reranking: "" }));
        setValidation(null);
        setNotice("Reranking is disabled. Retrieval will use dense/lexical fusion; activate a new runtime version to record the optional stage as off.");
      } else {
        setNotice(`${response.profile.name} is now ${enabled ? "enabled" : "disabled"}.`);
      }
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to update this model profile.");
    } finally {
      setWorking(null);
    }
  }

  async function updateConnectionPolicy(
    connection: ProviderConnection,
    policy: SensitiveDataPolicy
  ) {
    if (!accessToken) {
      return;
    }
    setWorking(`policy-${connection.id}`);
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<ProviderConnectionResponse>(
        `/provider-connections/${connection.id}`,
        {
          method: "PATCH",
          accessToken,
          json: {
            sensitive_data_policy: policy,
            privacy_acknowledged: true
          }
        }
      );
      setConnections((current) =>
        current.map((item) => (item.id === response.connection.id ? response.connection : item))
      );
      setSelectedConnection((current) =>
        current?.id === response.connection.id ? response.connection : current
      );
      setValidation(null);
      setNotice(`${response.connection.name} sensitive-data policy is now ${titleize(policy)}.`);
    } catch (requestError) {
      setError(
        isApiError(requestError) ? requestError.message : "Unable to update the sensitive-data policy."
      );
    } finally {
      setWorking(null);
    }
  }

  async function approvePatientFacingConnections() {
    if (!accessToken || unapprovedPatientConnections.length === 0) {
      return;
    }
    setWorking("approve-connections");
    setError(null);
    setNotice(null);
    try {
      const updated = await Promise.all(
        unapprovedPatientConnections.map((connection) =>
          apiRequest<ProviderConnectionResponse>(`/provider-connections/${connection.id}`, {
            method: "PATCH",
            accessToken,
            json: {
              sensitive_data_policy: "approved",
              privacy_acknowledged: true
            }
          })
        )
      );
      const byId = new Map(updated.map((item) => [item.connection.id, item.connection]));
      setConnections((current) => current.map((item) => byId.get(item.id) ?? item));
      setSelectedConnection((current) =>
        current && byId.has(current.id) ? byId.get(current.id) ?? current : current
      );
      setValidation(null);
      setNotice(
        `Approved ${updated.length} patient-facing connection${updated.length === 1 ? "" : "s"} for demo use.`
      );
    } catch (requestError) {
      setError(
        isApiError(requestError)
          ? requestError.message
          : "Unable to approve the selected provider connections."
      );
    } finally {
      setWorking(null);
    }
  }

  const selectConnection = useCallback(async (connection: ProviderConnection, options?: { announce?: boolean }) => {
    if (!accessToken) {
      return;
    }
    const announce = options?.announce ?? true;
    const requestId = connectionSelectionRequest.current + 1;
    connectionSelectionRequest.current = requestId;
    setWorking(`select-${connection.id}`);
    setSelectedConnection(connection);
    clearLocalCandidate();
    setModels([]);
    setModelDiscoveryQuery("");
    setProfileModelId("");
    setError(null);
    if (announce) {
      setNotice(null);
    }
    try {
      const response = await apiRequest<ProviderModelsResponse>(
        `/provider-connections/${connection.id}/models`,
        { accessToken }
      );
      if (connectionSelectionRequest.current !== requestId) {
        return;
      }
      setModels(response.items);
      if (announce) {
        setNotice(`${connection.name} is selected. Discover or validate models for this connection.`);
      }
    } catch (requestError) {
      if (connectionSelectionRequest.current === requestId) {
        setError(isApiError(requestError) ? requestError.message : "Unable to load provider models.");
      }
    } finally {
      if (connectionSelectionRequest.current === requestId) {
        setWorking(null);
      }
    }
  }, [accessToken]);

  useEffect(() => {
    if (
      loading ||
      !accessToken ||
      selectedConnection ||
      connections.length === 0 ||
      selectedLocalCandidate ||
      showConnectionForm
    ) {
      return;
    }
    const preferredProfileId =
      runtimeProfileIds.generation || runtimeProfileIds.embeddings || runtimeProfileIds.reranking;
    const preferredProfile = profiles.find((profile) => profile.id === preferredProfileId);
    const preferredConnection = preferredProfile
      ? connections.find((connection) => connection.id === preferredProfile.provider_connection_id)
      : null;
    void selectConnection(preferredConnection ?? connections[0], { announce: false });
  }, [
    accessToken,
    connections,
    profiles,
    runtimeProfileIds.embeddings,
    runtimeProfileIds.generation,
    runtimeProfileIds.reranking,
    selectConnection,
    selectedConnection,
    selectedLocalCandidate,
    showConnectionForm,
    loading
  ]);

  useEffect(() => {
    if (profiles.length === 0) {
      return;
    }
    setRuntimeProfileIds((current) => {
      let changed = false;
      const next = { ...current };
      for (const role of ["reranking", "safety_classifier"] as const) {
        const profileId = next[role];
        if (!profileId) {
          continue;
        }
        const profile = profiles.find((item) => item.id === profileId);
        if (!profile || !profile.is_enabled) {
          next[role] = "";
          changed = true;
        }
      }
      if (changed) {
        setValidation(null);
      }
      return changed ? next : current;
    });
  }, [profiles]);

  function connectionPayload() {
    if (!selectedProvider) {
      throw new Error("Select a provider first.");
    }
    const endpointField = selectedProvider.connection_fields.find(
      (field) => field.key === "base_url" || field.key === "endpoint"
    );
    const secretField = selectedProvider.connection_fields.find((field) => field.secret);
    const connectionSettings = Object.fromEntries(
      selectedProvider.connection_fields
        .filter((field) => !field.secret && field.key !== "base_url" && field.key !== "endpoint")
        .flatMap((field) => {
          const value = draft.values[field.key]?.trim();
          return value ? [[field.key, value]] : [];
        })
    );
    return {
      name: draft.name.trim(),
      provider_type: selectedProvider.provider_type,
      deployment_mode: draft.deployment_mode,
      base_url: endpointField ? draft.values[endpointField.key] || null : null,
      credential: secretField ? draft.values[secretField.key] || null : null,
      connection_settings: connectionSettings,
      access_tier: selectedProvider.access_tier,
      sensitive_data_policy: draft.sensitive_data_policy,
      allow_local_to_cloud_fallback: draft.allow_local_to_cloud_fallback,
      privacy_acknowledged: draft.privacy_acknowledged
    };
  }

  function clearSecretValues() {
    if (!selectedProvider) {
      return;
    }
    setDraft((current) => ({
      ...current,
      values: Object.fromEntries(
        selectedProvider.connection_fields.map((field) => [
          field.key,
          field.secret ? "" : current.values[field.key] ?? ""
        ])
      )
    }));
  }

  async function testConnection() {
    if (!selectedProvider || !accessToken || !draft.name.trim()) {
      setError("Provide a connection name before testing the provider.");
      return;
    }
    setWorking("test");
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<ProviderModelsResponse>("/provider-connections/test", {
        method: "POST",
        accessToken,
        json: connectionPayload()
      });
      setModels(response.items);
      setNotice(`Connection test succeeded. ${response.items.length} model${response.items.length === 1 ? "" : "s"} discovered.`);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to validate the provider connection.");
    } finally {
      clearSecretValues();
      setWorking(null);
    }
  }

  async function createConnection(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedProvider || !accessToken || !draft.name.trim()) {
      setError("Select a provider and provide a connection name.");
      return;
    }
    setWorking("create");
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<ProviderConnectionResponse>("/provider-connections", {
        method: "POST",
        accessToken,
        json: connectionPayload()
      });
      setConnections((current) => [...current, response.connection].sort((left, right) => left.name.localeCompare(right.name)));
      setDraft(freshDraft(response.connection.deployment_mode));
      setShowConnectionForm(false);
      clearLocalCandidate();
      await selectConnection(response.connection, { announce: false });
      const discovered = await apiRequest<ProviderModelsResponse>(
        `/provider-connections/${response.connection.id}/discover-models`,
        { method: "POST", accessToken }
      );
      setModels(discovered.items);
      setNotice(
        `Saved ${response.connection.name} and discovered ${discovered.items.length} model${discovered.items.length === 1 ? "" : "s"}. Validate a model to use it for this role.`
      );
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to save the provider connection.");
    } finally {
      clearSecretValues();
      setWorking(null);
    }
  }

  async function discoverModels() {
    if (!selectedConnection || !accessToken) {
      return;
    }
    setWorking("discover");
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<ProviderModelsResponse>(
        `/provider-connections/${selectedConnection.id}/discover-models`,
        { method: "POST", accessToken }
      );
      setModels(response.items);
      const endpointRole =
        selectedConnection.provider_type === "vllm"
          ? vllmRoleForEndpoint(selectedConnection.base_url)
          : null;
      if (
        setupRole &&
        endpointRole &&
        endpointRole !== setupRole &&
        response.items.length > 0
      ) {
        setNotice(
          `Discovered ${response.items.length} model${response.items.length === 1 ? "" : "s"} on the ${titleize(endpointRole).toLowerCase()} endpoint. Switch this connection to ${vllmEndpointForRole(setupRole)} to find ${titleize(setupRole).toLowerCase()} models.`
        );
      } else {
        setNotice(`${response.items.length} model${response.items.length === 1 ? "" : "s"} discovered.`);
      }
      await loadConnections();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to discover models.");
    } finally {
      setWorking(null);
    }
  }

  async function discoverLocalModels() {
    if (!accessToken) {
      return;
    }
    setWorking("local-discovery");
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<LocalProviderDiscoveryResponse>(
        "/provider-connections/local-discovery",
        {
          method: "POST",
          accessToken,
          json: {
            source: localDiscoverySource,
            framework: localDiscoveryFramework,
            role: localDiscoveryRole,
            query: localDiscoveryQuery.trim() || null
          }
        }
      );
      setLocalDiscoveryResults(response.items);
      const modelCount = response.items.reduce((count, item) => count + item.models.length, 0);
      setNotice(`${localDiscoverySource === "catalog" ? "Catalog search" : "Runtime inventory"} found ${modelCount} model${modelCount === 1 ? "" : "s"} across ${response.items.length} framework${response.items.length === 1 ? "" : "s"}.`);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to search local model sources.");
    } finally {
      setWorking(null);
    }
  }

  function configureLocalCandidate(item: LocalProviderDiscoveryItem, modelId: string) {
    setSelectedLocalCandidate(`${item.provider_type}:${modelId}`);
    setSelectedLocalCandidateModelId(modelId);
    setPendingConnectionBaseUrl(item.base_url);
    setPendingConnectionModelId(item.provider_type === "hugging_face_local" ? modelId : null);
    setSelectedProviderType(item.provider_type);
    setSelectedConnection(null);
    setModels([]);
    setProfileModelId("");
    setProfileRole(localDiscoveryRole);
    setShowConnectionForm(true);
    if (item.provider_type === "ollama") {
      // Catalog search returns a candidate only; pulling remains an explicit
      // admin action through the running Ollama API.
      setOllamaModelToPull(modelId);
    }
    setDraft((current) => ({
      ...current,
      deployment_mode: "local",
      name: `${item.display_name} · ${modelId}`.slice(0, 200),
      privacy_acknowledged: true,
      allow_local_to_cloud_fallback: false,
      values: {
        ...current.values,
        ...(item.base_url ? { base_url: item.base_url } : {}),
        ...(item.provider_type === "hugging_face_local" ? { model_id: modelId } : {})
      }
    }));
    setNotice(
      item.source === "runtime"
        ? `${modelId} is loaded. Save this connection to discover and validate it for ${titleize(localDiscoveryRole).toLowerCase()}.`
        : `${modelId} selected from the public catalog. Save the connection, load it in the selected runtime if needed, then discover and validate it before creating its ${titleize(localDiscoveryRole).toLowerCase()} profile.`
    );
    document.getElementById("provider-connection")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function adoptRuntimeModel(item: LocalProviderDiscoveryItem, modelId: string) {
    if (!accessToken) {
      return;
    }
    const role = setupRole ?? localDiscoveryRole;
    const provider = catalog.find((entry) => entry.provider_type === item.provider_type);
    if (!provider) {
      setError("That provider is not enabled for this deployment.");
      return;
    }
    const candidateKey = `${item.provider_type}:${modelId}`;

    setAdoptingCandidateKey(candidateKey);
    setWorking("adopt");
    setError(null);
    setNotice(null);
    setShowConnectionForm(false);
    clearLocalCandidate();
    try {
      const normalizeUrl = (url: string | null | undefined) => (url ?? "").trim().replace(/\/+$/, "");
      let connection =
        connections.find(
          (candidate) =>
            candidate.provider_type === item.provider_type &&
            normalizeUrl(candidate.base_url) === normalizeUrl(item.base_url) &&
            (item.provider_type !== "hugging_face_local" ||
              String(candidate.connection_settings.model_id ?? "") === modelId)
        ) ?? null;

      if (!connection) {
        const created = await apiRequest<ProviderConnectionResponse>("/provider-connections", {
          method: "POST",
          accessToken,
          json: {
            name: `${item.display_name} · ${modelId}`.slice(0, 200),
            provider_type: item.provider_type,
            deployment_mode: "local",
            base_url: item.base_url,
            credential: null,
            connection_settings:
              item.provider_type === "hugging_face_local" ? { model_id: modelId } : {},
            access_tier: provider.access_tier,
            sensitive_data_policy: provider.sensitive_data_policy,
            allow_local_to_cloud_fallback: false,
            privacy_acknowledged: true
          }
        });
        connection = created.connection;
        setConnections((current) =>
          [...current, created.connection].sort((left, right) => left.name.localeCompare(right.name))
        );
      }

      setShowConnectionForm(false);
      await selectConnection(connection, { announce: false });

      const discovered = await apiRequest<ProviderModelsResponse>(
        `/provider-connections/${connection.id}/discover-models`,
        { method: "POST", accessToken }
      );
      let model =
        discovered.items.find((entry) => entry.provider_model_id === modelId) ??
        discovered.items.find((entry) => entry.display_name === modelId) ??
        null;
      if (!model) {
        setModels(discovered.items);
        setNotice(
          `Saved ${connection.name}, but ${modelId} was not returned by Discover. Confirm the runtime is serving that model, then validate it.`
        );
        return;
      }

      if (model.status !== "validated") {
        setValidationProgress({
          modelId: model.id,
          modelName: model.display_name,
          providerType: connection.provider_type,
          startedAt: Date.now()
        });
        const validated = await apiRequest<{ model: ProviderModel }>(
          `/provider-connections/${connection.id}/models/${encodeURIComponent(model.provider_model_id)}/validate`,
          { method: "POST", accessToken }
        );
        model = validated.model;
      }

      setModels((current) => {
        const without = current.filter((entry) => entry.id !== model!.id);
        return [...without, model!];
      });

      const profileResponse = await apiRequest<ModelProfileResponse>("/model-profiles", {
        method: "POST",
        accessToken,
        json: {
          name: `${titleize(role)} · ${model.display_name}`.slice(0, 200),
          role,
          provider_connection_id: connection.id,
          provider_model_id: model.provider_model_id,
          settings: {}
        }
      });
      setProfiles((current) => [...current, profileResponse.profile]);
      setRuntimeProfileIds((current) => ({
        ...current,
        [profileResponse.profile.role]: profileResponse.profile.id
      }));
      setValidation(null);
      setSetupRole(null);
      setShowModelFinder(false);
      setLocalDiscoveryResults([]);
      setNotice(`${titleize(role)} is now using ${model.display_name}.`);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to adopt this model.");
    } finally {
      setValidationProgress(null);
      setAdoptingCandidateKey(null);
      setWorking(null);
    }
  }

  async function pullOllamaModel() {
    if (!selectedConnection || selectedConnection.provider_type !== "ollama" || !accessToken) {
      return;
    }
    const modelId = ollamaModelToPull.trim();
    if (!modelId) {
      setError("Enter the Ollama model name or tag to pull.");
      return;
    }
    setWorking("pull-ollama");
    setError(null);
    setNotice(null);
    try {
      const response = await apiRequest<ProviderModelsResponse>(
        `/provider-connections/${selectedConnection.id}/models/pull`,
        { method: "POST", accessToken, json: { model_id: modelId } }
      );
      setModels(response.items);
      setOllamaModelToPull("");
      setNotice(`${modelId} was pulled into the private Ollama volume and is ready to validate.`);
      await loadConnections();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to pull the Ollama model.");
    } finally {
      setWorking(null);
    }
  }

  async function validateModel(model: ProviderModel) {
    if (!selectedConnection || !accessToken) {
      return;
    }
    validationAbortRef.current?.abort();
    const controller = new AbortController();
    validationAbortRef.current = controller;
    setWorking(`validate-${model.id}`);
    setError(null);
    setNotice(null);
    setValidationProgress({
      modelId: model.id,
      modelName: model.display_name,
      providerType: selectedConnection.provider_type,
      startedAt: Date.now()
    });
    try {
      const response = await apiRequest<{ model: ProviderModel }>(
        `/provider-connections/${selectedConnection.id}/models/${encodeURIComponent(model.provider_model_id)}/validate`,
        { method: "POST", accessToken, signal: controller.signal }
      );
      setModels((current) => current.map((item) => (item.id === response.model.id ? response.model : item)));
      setNotice(`${response.model.display_name} was validated.`);
    } catch (requestError) {
      if (isAbortError(requestError) || controller.signal.aborted) {
        setNotice("Model validation was cancelled.");
      } else {
        setError(isApiError(requestError) ? requestError.message : "Unable to validate the model.");
      }
    } finally {
      if (validationAbortRef.current === controller) {
        validationAbortRef.current = null;
      }
      setValidationProgress(null);
      setWorking(null);
    }
  }

  function cancelValidation() {
    const controller = validationAbortRef.current;
    if (!controller) {
      return;
    }
    controller.abort();
  }

  async function assignModelToRole(model: ProviderModel, role: ConfigurableProfileRole) {
    if (!selectedConnection || !accessToken) {
      setError("Select a connection first.");
      return;
    }
    if (model.status !== "validated") {
      setError("Validate the model before assigning it to a role.");
      return;
    }
    setWorking("profile");
    setError(null);
    try {
      const response = await apiRequest<ModelProfileResponse>("/model-profiles", {
        method: "POST",
        accessToken,
        json: {
          name: `${titleize(role)} · ${model.display_name}`.slice(0, 200),
          role,
          provider_connection_id: selectedConnection.id,
          provider_model_id: model.provider_model_id,
          settings: profileSettings(profileSettingsText)
        }
      });
      setProfiles((current) => [...current, response.profile]);
      setRuntimeProfileIds((current) => ({ ...current, [response.profile.role]: response.profile.id }));
      setProfileModelId("");
      setProfileSettingsText("");
      setValidation(null);
      setSetupRole(null);
      setShowConnectionForm(false);
      setShowModelFinder(false);
      setNotice(`${titleize(role)} is now using ${model.display_name}.`);
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : "Unable to assign this model.";
      setError(isApiError(requestError) ? requestError.message : message);
    } finally {
      setWorking(null);
    }
  }

  function openRoleSetup(role: ConfigurableProfileRole) {
    setSetupRole((current) => (current === role ? null : role));
    setProfileRole(role);
    setLocalDiscoveryRole(role);
    setLocalDiscoveryResults([]);
    setShowModelFinder(false);
    setShowConnectionForm(connections.length === 0);
    clearLocalCandidate();
  }

  async function rebuildEmbeddingIndex() {
    if (!accessToken || !runtimeProfileIds.embeddings) {
      setError("Select an embedding profile before starting a new retrieval index.");
      return;
    }
    if (knownEmbeddingDimensions == null) {
      setError("Validate the embedding model first so its vector dimensions are known.");
      return;
    }
    setWorking("embedding-rebuild");
    setError(null);
    try {
      const response = await apiRequest<EmbeddingIndexResponse>("/embedding-indexes/rebuild", {
        method: "POST",
        accessToken,
        json: {
          embedding_profile_id: runtimeProfileIds.embeddings
        }
      });
      setEmbeddingIndexes((current) => [response.index, ...current.filter((item) => item.id !== response.index.id)]);
      setNotice(`Embedding index v${response.index.version} is building. Existing retrieval remains active until you explicitly activate the ready index.`);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to start embedding reindexing.");
    } finally {
      setWorking(null);
    }
  }

  async function activateEmbeddingIndex(index: EmbeddingIndex) {
    if (!accessToken) {
      return;
    }
    setWorking(`embedding-activate-${index.version}`);
    setError(null);
    try {
      const response = await apiRequest<EmbeddingIndexResponse>(
        `/embedding-indexes/${index.version}/activate`,
        { method: "POST", accessToken }
      );
      setEmbeddingIndexes((current) =>
        current.map((item) =>
          item.id === response.index.id
            ? response.index
            : item.status === "active"
              ? { ...item, status: "retired" }
              : item
        )
      );
      setNotice(`Embedding index v${response.index.version} is active for new retrieval requests.`);
      await loadRuntime();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to activate this embedding index.");
    } finally {
      setWorking(null);
    }
  }

  function runtimePayload() {
    return {
      generation_profile_id: runtimeProfileIds.generation || null,
      embedding_profile_id: runtimeProfileIds.embeddings || null,
      reranking_profile_id: runtimeProfileIds.reranking || null,
      safety_profile_id: runtimeProfileIds.safety_classifier || null,
      deployment_mode: runtimeMode,
      privacy_acknowledged: runtimeAcknowledged,
      allow_local_to_cloud_fallback: runtimeFallback
    };
  }

  async function validateRuntime() {
    if (!accessToken) {
      return;
    }
    setWorking("runtime-validate");
    setError(null);
    try {
      const response = await apiRequest<RuntimeConfigurationValidation>(
        "/runtime-configurations/validate",
        { method: "POST", accessToken, json: runtimePayload() }
      );
      setValidation(response);
      setNotice(response.valid ? "Runtime configuration is valid and ready to activate." : "Resolve the listed validation issues before activation.");
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to validate runtime configuration.");
    } finally {
      setWorking(null);
    }
  }

  async function activateRuntime() {
    if (!accessToken || !validation?.valid) {
      return;
    }
    setWorking("runtime-activate");
    setError(null);
    try {
      const response = await apiRequest<RuntimeConfigurationResponse>(
        "/runtime-configurations/activate",
        { method: "POST", accessToken, json: runtimePayload() }
      );
      setCurrentConfig(response.configuration);
      setValidation(null);
      setNotice("Runtime configuration activated. New chat requests will use this immutable version.");
      await loadRuntime();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to activate the runtime configuration.");
    } finally {
      setWorking(null);
    }
  }

  async function rollback(version: number) {
    if (!accessToken || !window.confirm(`Roll back to runtime configuration version ${version}?`)) {
      return;
    }
    setWorking(`rollback-${version}`);
    setError(null);
    try {
      const response = await apiRequest<RuntimeConfigurationResponse>(
        `/runtime-configurations/${version}/rollback`,
        { method: "POST", accessToken }
      );
      setCurrentConfig(response.configuration);
      setNotice(`Runtime configuration version ${version} is active.`);
      await loadRuntime();
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to roll back configuration.");
    } finally {
      setWorking(null);
    }
  }

  async function deleteConnection(connection: ProviderConnection) {
    if (!accessToken || !window.confirm(`Delete provider connection ${connection.name}?`)) {
      return;
    }
    setWorking(`delete-${connection.id}`);
    setError(null);
    try {
      await apiRequest<void>(`/provider-connections/${connection.id}`, {
        method: "DELETE",
        accessToken
      });
      setConnections((current) => current.filter((item) => item.id !== connection.id));
      if (selectedConnection?.id === connection.id) {
        setSelectedConnection(null);
        setModels([]);
      }
      // Reload the authoritative inventory and profiles. Connections with
      // historical runtime references are retired rather than hard-deleted,
      // so this also verifies they stay out of the inventory after refresh.
      await Promise.all([loadConnections(), loadProfiles(), loadRuntime()]);
      setNotice(`${connection.name} was deleted and removed from the provider inventory.`);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to delete provider connection.");
    } finally {
      setWorking(null);
    }
  }

  const generationReady = Boolean(roleProfile("generation")?.is_enabled);
  const embeddingsReady = Boolean(roleProfile("embeddings")?.is_enabled);
  const canGoLive = generationReady && embeddingsReady && runtimeAcknowledged;
  const showLocalFinder = runtimeMode !== "cloud";

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <header className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="cura-eyebrow">AI runtime</p>
          <StatusBadge tone={currentConfig ? "positive" : "warning"}>
            <Activity className="h-3.5 w-3.5" aria-hidden="true" />
            {currentConfig ? `Live · v${currentConfig.version}` : "Not live yet"}
          </StatusBadge>
        </div>
        <h1 className="cura-title">Configure Cura’s AI runtime</h1>
        <p className="cura-lede max-w-2xl">
          Cura needs two models to answer patients: one that writes answers, and one that
          searches your knowledge base. Assign those, then go live.
        </p>
        <ol className="flex flex-wrap gap-2 text-xs font-semibold uppercase tracking-wide text-ink-muted">
          <li className={cn("rounded-full px-3 py-1", "bg-teal/15 text-teal")}>1 · Where models run</li>
          <li className={cn("rounded-full px-3 py-1", generationReady && embeddingsReady ? "bg-teal/15 text-teal" : "bg-mist text-ink-muted")}>
            2 · Assign models
          </li>
          <li className={cn("rounded-full px-3 py-1", currentConfig ? "bg-teal/15 text-teal" : "bg-mist text-ink-muted")}>
            3 · Go live
          </li>
        </ol>
      </header>

      {error ? <p role="alert" aria-live="assertive" className="cura-alert-danger p-4 text-sm">{error}</p> : null}
      {notice ? <p role="status" aria-live="polite" className="cura-alert-success p-4 text-sm">{notice}</p> : null}

      <Card id="data-boundary">
        <CardHeader>
          <p className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Step 1</p>
          <h2 className="text-lg font-bold text-ink">Where should patient data run?</h2>
          <p className="mt-1 text-sm text-ink-muted">This chooses which providers you can connect. It does not start services by itself.</p>
        </CardHeader>
        <CardContent>
          <div className="grid gap-3 sm:grid-cols-3">
            {deploymentIntents.map((intent) => {
              const Icon = intent.icon;
              const selected = runtimeMode === intent.mode;
              return (
                <button
                  key={intent.mode}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => changeConnectionDeploymentMode(intent.mode)}
                  className={cn(
                    "rounded-xl border p-4 text-left transition",
                    selected ? "border-teal bg-teal/10" : "border-line/30 hover:border-teal/40"
                  )}
                >
                  <span className={cn("grid h-9 w-9 place-items-center rounded-lg", selected ? "bg-teal text-white" : "bg-mist text-teal")}>
                    <Icon className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <p className="mt-3 text-sm font-bold text-ink">{intent.label}</p>
                  <p className="mt-1 text-xs leading-5 text-ink-muted">{intent.description}</p>
                </button>
              );
            })}
          </div>
          <label className="sr-only" htmlFor="runtime-mode">
            Runtime mode
          </label>
          <select
            id="runtime-mode"
            className="sr-only"
            value={runtimeMode}
            onChange={(event) => changeConnectionDeploymentMode(event.target.value as DeploymentMode)}
          >
            {(["local", "cloud", "hybrid"] as DeploymentMode[]).map((mode) => (
              <option key={mode} value={mode}>
                {titleize(mode)}
              </option>
            ))}
          </select>
        </CardContent>
      </Card>

      <section id="runtime-overview" className="space-y-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Step 2</p>
          <h2 className="mt-1 text-lg font-bold text-ink">Assign the three model roles</h2>
          <p className="mt-1 text-sm text-ink-muted">
            Open a role, pick a connection, validate a model, then use it. Generation and embeddings are required.
          </p>
        </div>

        <details className="rounded-xl border border-line/15 bg-surface/50">
          <summary className="cursor-pointer list-none px-4 py-3 text-sm text-ink-muted [&::-webkit-details-marker]:hidden">
            <span className="inline-flex items-center gap-2">
              <Info className="h-4 w-4 text-teal" aria-hidden="true" /> What each runtime role controls
            </span>
          </summary>
          <div className="space-y-2 border-t border-line/15 px-4 py-3 text-sm text-ink-muted">
            {configurableProfileRoles.map((role) => (
              <p key={role}>
                <span className="font-semibold text-ink">{titleize(role)}.</span> {roleDescriptions[role]}
              </p>
            ))}
          </div>
        </details>

        <div className="space-y-3" role="tablist" aria-label="Model profile role">
          {configurableProfileRoles.map((role) => {
            const profile = roleProfile(role);
            const required = role !== "reranking";
            const ready = Boolean(profile?.is_enabled);
            const open = setupRole === role;
            const matchingProfiles = profileChoices(role).filter((item) => item.is_enabled);
            return (
              <Card key={role} id={role === "generation" ? "model-profiles" : undefined} className={cn(open && "border-teal/40")}>
                <CardContent className="space-y-4 p-5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={open}
                        className="text-left"
                        onClick={() => openRoleSetup(role)}
                      >
                        <p className="text-base font-bold text-ink">
                          {titleize(role)}
                          <span className="ml-2 text-xs font-normal text-ink-muted">{required ? "required" : "optional"}</span>
                        </p>
                        <p className="mt-1 text-sm text-ink-muted">{roleDescriptions[role]}</p>
                      </button>
                      <p className="mt-2 text-sm text-ink">
                        {profile ? (
                          <>
                            Using <span className="font-semibold">{profile.name}</span>
                          </>
                        ) : role === "reranking" ? (
                          "Off — dense/lexical retrieval only"
                        ) : (
                          "Not assigned yet"
                        )}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge tone={ready ? "positive" : role === "reranking" ? "neutral" : "warning"}>
                        {ready ? "Ready" : role === "reranking" ? "Off" : "Needs setup"}
                      </StatusBadge>
                      <Button type="button" size="small" variant={open ? "secondary" : "primary"} onClick={() => openRoleSetup(role)}>
                        {open ? "Close" : profile ? "Change" : "Set up"}
                      </Button>
                    </div>
                  </div>

                  {!open && matchingProfiles.length > 1 ? (
                    <label className="block space-y-1.5 text-sm font-medium text-ink">
                      Switch saved {titleize(role).toLowerCase()} profile
                      <select
                        className="cura-field"
                        value={runtimeProfileIds[role] ?? ""}
                        onChange={(event) => {
                          setRuntimeProfileIds((current) => ({ ...current, [role]: event.target.value }));
                          setValidation(null);
                        }}
                      >
                        <option value="">{role === "reranking" ? "Leave off" : "Not selected"}</option>
                        {matchingProfiles.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : null}

                  {open ? (
                    <div className="space-y-5 border-t border-line/15 pt-4">
                      <div className="space-y-3" id="provider-inventory">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className="text-sm font-semibold text-ink">1. Choose a connection</p>
                          <Button
                            type="button"
                            size="small"
                            variant="ghost"
                            onClick={() => setShowConnectionForm((current) => !current)}
                          >
                            <Plus className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                            {showConnectionForm ? "Hide form" : "Add connection"}
                          </Button>
                        </div>
                        {connections.length === 0 ? (
                          <p className="text-sm text-ink-muted">No connections yet. Add one to continue.</p>
                        ) : (
                          <div className="flex flex-wrap gap-2">
                            {connections.map((connection) => (
                              <button
                                key={connection.id}
                                type="button"
                                aria-pressed={selectedConnection?.id === connection.id}
                                disabled={working !== null}
                                onClick={() => void selectConnection(connection)}
                                className={cn(
                                  "rounded-lg border px-3 py-2 text-left text-sm transition",
                                  selectedConnection?.id === connection.id
                                    ? "border-teal bg-teal/10"
                                    : "border-line/20 hover:border-teal/40"
                                )}
                              >
                                <span className="font-semibold text-ink">{connection.name}</span>
                                <span className="mt-0.5 block text-xs text-ink-muted">
                                  {connection.provider_type} · {connection.status}
                                </span>
                              </button>
                            ))}
                          </div>
                        )}
                        {selectedConnection ? (
                          <div className="space-y-2">
                            <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
                              <StatusBadge tone={selectingConnection ? "warning" : "info"}>
                                {selectingConnection ? "Loading models" : "Connection selected"}
                              </StatusBadge>
                              <span>{selectedConnection.name}</span>
                              {selectedConnection.base_url ? (
                                <span className="font-mono text-[0.7rem] text-ink-soft">{selectedConnection.base_url}</span>
                              ) : null}
                            </div>
                            <div className="flex flex-wrap items-end gap-2 rounded-lg border border-line/20 bg-surface/60 p-3">
                              <label className="block min-w-[12rem] flex-1 space-y-1.5 text-sm font-medium text-ink">
                                Sensitive-data policy
                                <select
                                  className="cura-field"
                                  value={selectedConnection.sensitive_data_policy}
                                  disabled={working !== null}
                                  onChange={(event) =>
                                    void updateConnectionPolicy(
                                      selectedConnection,
                                      event.target.value as SensitiveDataPolicy
                                    )
                                  }
                                >
                                  {policyOptions.map((policy) => (
                                    <option key={policy} value={policy}>
                                      {titleize(policy)}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              {selectedConnection.sensitive_data_policy !== "approved" ? (
                                <Button
                                  type="button"
                                  size="small"
                                  onClick={() => void updateConnectionPolicy(selectedConnection, "approved")}
                                  disabled={working !== null}
                                >
                                  <ShieldCheck className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                                  Approve for patient use
                                </Button>
                              ) : (
                                <StatusBadge tone="positive">Approved</StatusBadge>
                              )}
                            </div>
                            {selectedConnection.provider_type === "vllm" &&
                            vllmRoleForEndpoint(selectedConnection.base_url) !== null &&
                            vllmRoleForEndpoint(selectedConnection.base_url) !== role ? (
                              <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs leading-5 text-ink-muted">
                                This connection points at the{" "}
                                <span className="font-semibold text-ink">
                                  {titleize(vllmRoleForEndpoint(selectedConnection.base_url) ?? "generation")}
                                </span>{" "}
                                vLLM service, so Discover will not list {titleize(role).toLowerCase()} models.
                                Add a connection to{" "}
                                <span className="font-mono text-ink">{vllmEndpointForRole(role)}</span> for this role.
                              </p>
                            ) : null}
                          </div>
                        ) : null}
                      </div>

                      {(showConnectionForm || connections.length === 0 || selectedLocalCandidate) ? (
                        <div id="provider-connection" className="space-y-4 rounded-xl border border-line/20 bg-mist/40 p-4">
                          <div>
                            <p className="text-sm font-semibold text-ink">Save a provider connection</p>
                            <p className="mt-1 text-xs text-ink-muted">
                              {selectedLocalCandidate
                                ? "A catalog candidate is pre-filled. Save it, then validate the model."
                                : "Save this connection first. Discover lists models for the selected connection above, not this unsaved form."}
                            </p>
                          </div>
                          {loading ? <p className="text-sm text-ink-muted">Loading provider catalog…</p> : null}
                          {!loading ? (
                            <form className="space-y-3" onSubmit={(event) => void createConnection(event)}>
                              <div className="grid gap-3 sm:grid-cols-2">
                                <label className="block space-y-1.5 text-sm font-medium text-ink">
                                  Deployment mode
                                  <select
                                    className="cura-field"
                                    value={draft.deployment_mode}
                                    onChange={(event) => changeConnectionDeploymentMode(event.target.value as DeploymentMode)}
                                  >
                                    {(["local", "cloud", "hybrid"] as DeploymentMode[]).map((mode) => (
                                      <option key={mode} value={mode}>
                                        {titleize(mode)}
                                      </option>
                                    ))}
                                  </select>
                                </label>
                                {providersForDraftMode.length > 0 ? (
                                  <label className="block space-y-1.5 text-sm font-medium text-ink">
                                    Provider
                                    <select
                                      className="cura-field"
                                      value={selectedProviderType}
                                      onChange={(event) => {
                                        clearLocalCandidate();
                                        setSelectedProviderType(event.target.value);
                                      }}
                                    >
                                      {providersForDraftMode.map((provider) => (
                                        <option key={provider.provider_type} value={provider.provider_type}>
                                          {provider.display_name}
                                        </option>
                                      ))}
                                    </select>
                                  </label>
                                ) : (
                                  <p className="rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-ink-muted sm:col-span-2">
                                    No {titleize(draft.deployment_mode)} provider is enabled for this deployment.
                                  </p>
                                )}
                              </div>
                              <label className="block space-y-1.5 text-sm font-medium text-ink">
                                Connection name
                                <Input
                                  value={draft.name}
                                  onChange={(event) => setDraft((current) => ({ ...current, name: event.target.value }))}
                                  maxLength={200}
                                  required
                                />
                              </label>
                              {selectedProvider?.connection_fields.map((field) => (
                                <label key={field.key} className="block space-y-1.5 text-sm font-medium text-ink">
                                  {field.label}
                                  {field.required ? "" : " (optional)"}
                                  <Input
                                    type={field.secret && !showSecrets ? "password" : field.type === "url" ? "url" : "text"}
                                    autoComplete={field.secret ? "new-password" : undefined}
                                    value={draft.values[field.key] ?? ""}
                                    onChange={(event) =>
                                      setDraft((current) => ({
                                        ...current,
                                        values: { ...current.values, [field.key]: event.target.value }
                                      }))
                                    }
                                    required={field.required}
                                  />
                                </label>
                              ))}
                              {selectedProvider?.connection_fields.some((field) => field.secret) ? (
                                <Button type="button" size="small" variant="ghost" onClick={() => setShowSecrets((current) => !current)}>
                                  {showSecrets ? <EyeOff className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> : <Eye className="mr-1 h-3.5 w-3.5" aria-hidden="true" />}
                                  {showSecrets ? "Hide secret fields" : "Show secret fields"}
                                </Button>
                              ) : null}
                              <details className="rounded-lg border border-line/15 bg-surface/70">
                                <summary className="cursor-pointer list-none px-3 py-2 text-sm font-medium text-ink [&::-webkit-details-marker]:hidden">
                                  Privacy options
                                </summary>
                                <div className="space-y-3 border-t border-line/15 px-3 py-3">
                                  <label className="flex items-start gap-2 text-sm text-ink-muted">
                                    <input
                                      type="checkbox"
                                      checked={draft.privacy_acknowledged}
                                      onChange={(event) =>
                                        setDraft((current) => ({ ...current, privacy_acknowledged: event.target.checked }))
                                      }
                                      className="mt-1 h-4 w-4 accent-teal"
                                    />
                                    I understand whether retrieved context may leave this private environment.
                                  </label>
                                  <label className="flex items-start gap-2 text-sm text-ink-muted">
                                    <input
                                      type="checkbox"
                                      checked={draft.allow_local_to_cloud_fallback}
                                      onChange={(event) =>
                                        setDraft((current) => ({
                                          ...current,
                                          allow_local_to_cloud_fallback: event.target.checked
                                        }))
                                      }
                                      className="mt-1 h-4 w-4 accent-teal"
                                    />
                                    Allow explicitly approved local-to-cloud fallback.
                                  </label>
                                  <label className="block space-y-1.5 text-sm font-medium text-ink">
                                    Sensitive-data policy
                                    <select
                                      className="cura-field"
                                      value={draft.sensitive_data_policy}
                                      onChange={(event) =>
                                        setDraft((current) => ({
                                          ...current,
                                          sensitive_data_policy: event.target.value as SensitiveDataPolicy
                                        }))
                                      }
                                    >
                                      {policyOptions.map((policy) => (
                                        <option key={policy} value={policy}>
                                          {titleize(policy)}
                                        </option>
                                      ))}
                                    </select>
                                  </label>
                                </div>
                              </details>
                              <div className="flex flex-wrap gap-2">
                                <Button type="button" variant="secondary" onClick={() => void testConnection()} disabled={working !== null}>
                                  <FlaskConical className="mr-2 h-4 w-4" aria-hidden="true" />
                                  Test connection
                                </Button>
                                <Button type="submit" disabled={working !== null}>
                                  <Plus className="mr-2 h-4 w-4" aria-hidden="true" />
                                  Save connection
                                </Button>
                              </div>
                            </form>
                          ) : null}
                        </div>
                      ) : null}

                      <div id="model-discovery" className="space-y-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="min-w-0">
                            <p className="text-sm font-semibold text-ink">2. Validate a {titleize(role).toLowerCase()} model</p>
                            {selectedConnection ? (
                              <p className="mt-0.5 text-xs text-ink-muted">
                                Discovering from <span className="font-medium text-ink">{selectedConnection.name}</span>
                                {selectedConnection.base_url ? (
                                  <>
                                    {" "}
                                    · <span className="font-mono text-[0.7rem]">{selectedConnection.base_url}</span>
                                  </>
                                ) : null}
                              </p>
                            ) : null}
                          </div>
                          {selectedConnection ? (
                            <Button type="button" size="small" variant="secondary" onClick={() => void discoverModels()} disabled={working !== null}>
                              <RefreshCw className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                              {working === "discover" ? "Discovering…" : "Discover models"}
                            </Button>
                          ) : null}
                        </div>

                        {!selectedConnection ? (
                          <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-ink-muted">
                            Select or save a connection first.
                          </p>
                        ) : null}

                        {selectedConnection?.provider_type === "ollama" ? (
                          <div className="flex flex-wrap gap-2">
                            <Input
                              value={ollamaModelToPull}
                              onChange={(event) => setOllamaModelToPull(event.target.value)}
                              placeholder="e.g. llama3.2"
                              aria-label="Ollama model to pull"
                              className="min-w-[14rem] flex-1"
                              disabled={working !== null}
                            />
                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() => void pullOllamaModel()}
                              disabled={working !== null || !ollamaModelToPull.trim()}
                            >
                              {working === "pull-ollama" ? "Pulling…" : "Pull model"}
                            </Button>
                          </div>
                        ) : null}

                        {models.length === 0 && selectedConnection ? (
                          <p className="text-sm text-ink-muted">No models discovered yet. Click Discover models.</p>
                        ) : null}

                        {models.length > 0 ? (
                          <div className="space-y-2">
                            <label className="relative block">
                              <span className="sr-only">Search discovered models</span>
                              <Search
                                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-soft"
                                aria-hidden="true"
                              />
                              <Input
                                value={modelDiscoveryQuery}
                                onChange={(event) => setModelDiscoveryQuery(event.target.value)}
                                placeholder="Search discovered models…"
                                className="pl-9"
                                disabled={working !== null}
                              />
                            </label>
                            <p className="text-xs text-ink-muted">
                              Showing {filteredDiscoveredModels.length} of {models.length} model
                              {models.length === 1 ? "" : "s"}
                              {modelDiscoveryQuery.trim() ? ` matching “${modelDiscoveryQuery.trim()}”` : ""}.
                            </p>
                          </div>
                        ) : null}

                        <div className="max-h-[28rem] space-y-2 overflow-y-auto pr-1">
                          {models.length > 0 && filteredDiscoveredModels.length === 0 ? (
                            <p className="rounded-lg border border-line/20 px-3 py-3 text-sm text-ink-muted">
                              No models match that search. Try a shorter name fragment.
                            </p>
                          ) : null}
                          {filteredDiscoveredModels.map((model) => {
                            const usable = modelSupportsRole(model, role);
                            const isValidating = validationProgress?.modelId === model.id;
                            const liveProgress = isValidating
                              ? validationProgressView(validationProgress, validationNowMs)
                              : null;
                            const elapsedSec = isValidating
                              ? Math.max(0, Math.floor((validationNowMs - validationProgress.startedAt) / 1000))
                              : 0;
                            return (
                              <div key={model.id} className="space-y-3 rounded-lg border border-line/20 px-3 py-3 text-sm">
                                <div className="flex flex-wrap items-center justify-between gap-3">
                                  <div className="min-w-0">
                                    <p className="font-semibold text-ink">{model.display_name}</p>
                                    {model.display_name !== model.provider_model_id ? (
                                      <p className="text-xs text-ink-soft">{model.provider_model_id}</p>
                                    ) : null}
                                  </div>
                                  <div className="flex flex-wrap items-center gap-2">
                                    <StatusBadge tone={model.status === "validated" ? "positive" : isValidating ? "info" : "warning"}>
                                      {isValidating ? "validating" : model.status}
                                    </StatusBadge>
                                    {model.status !== "validated" ? (
                                      <Button
                                        type="button"
                                        size="small"
                                        variant="secondary"
                                        onClick={() => void validateModel(model)}
                                        disabled={working !== null || !selectedConnection}
                                      >
                                        {isValidating ? (
                                          <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                                        ) : (
                                          <ShieldCheck className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                                        )}
                                        {isValidating ? "Validating…" : selectedConnection ? "Validate" : "Save to validate"}
                                      </Button>
                                    ) : null}
                                    {usable ? (
                                      <Button
                                        type="button"
                                        size="small"
                                        onClick={() => void assignModelToRole(model, role)}
                                        disabled={working !== null}
                                      >
                                        Use for {titleize(role).toLowerCase()}
                                      </Button>
                                    ) : model.status === "validated" ? (
                                      <span className="text-xs text-ink-muted">Not a {titleize(role).toLowerCase()} model</span>
                                    ) : null}
                                  </div>
                                </div>
                                {liveProgress ? (
                                  <div
                                    className="rounded-lg border border-teal/25 bg-teal/5 px-3 py-3"
                                    role="status"
                                    aria-live="polite"
                                    aria-busy="true"
                                  >
                                    <div className="flex flex-wrap items-start justify-between gap-2">
                                      <div className="min-w-0">
                                        <p className="flex items-center gap-2 text-sm font-semibold text-ink">
                                          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-teal" aria-hidden="true" />
                                          {liveProgress.label}
                                        </p>
                                        <p className="mt-1 text-xs leading-5 text-ink-muted">{liveProgress.detail}</p>
                                      </div>
                                      <div className="flex shrink-0 flex-col items-end gap-2">
                                        <p className="text-xs font-medium tabular-nums text-ink-muted">
                                          {formatElapsed(elapsedSec)} · {liveProgress.percent}%
                                        </p>
                                        <Button type="button" size="small" variant="secondary" onClick={cancelValidation}>
                                          <Square className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                                          Cancel
                                        </Button>
                                      </div>
                                    </div>
                                    <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-line/20">
                                      <div
                                        className="h-full rounded-full bg-teal transition-[width] duration-700 ease-out"
                                        style={{ width: `${liveProgress.percent}%` }}
                                      />
                                    </div>
                                    <p className="mt-2 text-[0.7rem] leading-4 text-ink-soft">
                                      {validationProgress?.providerType === "hugging_face_local" ||
                                      validationProgress?.providerType === "ollama"
                                        ? "Keep this page open. First-time local model validation often downloads weights and can take several minutes."
                                        : "Keep this page open until the provider responds. The bar keeps moving while the server request is still in flight."}
                                    </p>
                                  </div>
                                ) : null}
                              </div>
                            );
                          })}
                        </div>

                        {!selectedConnection && models.length > 0 ? (
                          <p className="text-xs text-ink-muted">These are test results only. Save the connection to assign a role.</p>
                        ) : null}
                      </div>

                      {showLocalFinder ? (
                        <div className="space-y-3 rounded-xl border border-line/15 p-4">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div>
                              <p className="text-sm font-semibold text-ink">Need a model that is not listed?</p>
                              <p className="mt-1 text-xs text-ink-muted">
                                Start with Loaded runtimes to see models already serving in Compose. Public catalogs need a search term such as gte for less popular Hub models.
                              </p>
                            </div>
                            <Button type="button" size="small" variant="ghost" onClick={() => setShowModelFinder((current) => !current)}>
                              {showModelFinder ? "Hide finder" : "Find a model"}
                            </Button>
                          </div>
                          {showModelFinder ? (
                            <div className="space-y-3">
                              <div className="grid gap-2 sm:grid-cols-[9rem_10rem_minmax(0,1fr)_auto]">
                                <label className="sr-only" htmlFor="local-discovery-source">
                                  Model source
                                </label>
                                <select
                                  id="local-discovery-source"
                                  className="cura-field"
                                  value={localDiscoverySource}
                                  onChange={(event) => {
                                    setLocalDiscoverySource(event.target.value as "catalog" | "runtime");
                                    setLocalDiscoveryResults([]);
                                    clearLocalCandidate();
                                  }}
                                >
                                  <option value="catalog">Public catalogs</option>
                                  <option value="runtime">Loaded runtimes</option>
                                </select>
                                <label className="sr-only" htmlFor="local-discovery-framework">
                                  Local framework
                                </label>
                                <select
                                  id="local-discovery-framework"
                                  className="cura-field"
                                  value={localDiscoveryFramework}
                                  onChange={(event) => {
                                    setLocalDiscoveryFramework(event.target.value as typeof localDiscoveryFramework);
                                    setLocalDiscoveryResults([]);
                                    clearLocalCandidate();
                                  }}
                                >
                                  <option value="all">All frameworks</option>
                                  <option value="huggingface">Hugging Face</option>
                                  <option value="vllm">vLLM</option>
                                  <option value="ollama">Ollama</option>
                                  <option value="infinity">Infinity</option>
                                </select>
                                <label className="sr-only" htmlFor="local-discovery-role">
                                  Local model role
                                </label>
                                <select
                                  id="local-discovery-role"
                                  className="cura-field"
                                  value={localDiscoveryRole}
                                  onChange={(event) => {
                                    const nextRole = event.target.value as ConfigurableProfileRole;
                                    setLocalDiscoveryRole(nextRole);
                                    setProfileRole(nextRole);
                                    setSetupRole(nextRole);
                                    setLocalDiscoveryResults([]);
                                    clearLocalCandidate();
                                  }}
                                >
                                  {configurableProfileRoles.map((item) => (
                                    <option key={item} value={item}>
                                      {titleize(item)} model
                                    </option>
                                  ))}
                                </select>
                                <label className="sr-only" htmlFor="local-discovery-query">
                                  Search local model names
                                </label>
                                <Input
                                  id="local-discovery-query"
                                  value={localDiscoveryQuery}
                                  onChange={(event) => setLocalDiscoveryQuery(event.target.value)}
                                  placeholder="Optional search"
                                  className="sm:col-span-2 lg:col-span-1"
                                />
                                <Button type="button" onClick={() => void discoverLocalModels()} disabled={working !== null}>
                                  {working === "local-discovery"
                                    ? "Searching…"
                                    : localDiscoverySource === "catalog"
                                      ? "Search catalogs"
                                      : "Inspect runtimes"}
                                </Button>
                              </div>
                              {localDiscoveryResults.map((item) => (
                                <article key={`${item.provider_type}:${item.display_name}`} className="rounded-lg border border-line/15 p-3">
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div>
                                      <p className="text-sm font-semibold text-ink">{item.display_name}</p>
                                      <p className="text-xs text-ink-soft">{item.base_url ?? "native local adapter"}</p>
                                    </div>
                                    <StatusBadge tone={item.status === "available" ? "positive" : "danger"}>{item.status}</StatusBadge>
                                  </div>
                                  <div className="mt-2 space-y-2">
                                    {item.models.map((model) => {
                                      const candidateKey = `${item.provider_type}:${model.provider_model_id}`;
                                      const isRuntime = item.source === "runtime" && item.status === "available";
                                      return (
                                        <div key={candidateKey} className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-mist/70 px-3 py-2">
                                          <p className="text-sm font-medium text-ink">{model.display_name}</p>
                                          <Button
                                            type="button"
                                            size="small"
                                            variant={
                                              adoptingCandidateKey === candidateKey || selectedLocalCandidate === candidateKey
                                                ? "primary"
                                                : "secondary"
                                            }
                                            disabled={working !== null}
                                            onClick={() => {
                                              if (isRuntime) {
                                                void adoptRuntimeModel(item, model.provider_model_id);
                                              } else {
                                                configureLocalCandidate(item, model.provider_model_id);
                                              }
                                            }}
                                          >
                                            {adoptingCandidateKey === candidateKey
                                              ? "Using…"
                                              : isRuntime
                                                ? "Use this model"
                                                : selectedLocalCandidate === candidateKey
                                                  ? "Selected"
                                                  : "Configure this model"}
                                          </Button>
                                        </div>
                                      );
                                    })}
                                  </div>
                                </article>
                              ))}
                            </div>
                          ) : null}
                        </div>
                      ) : null}

                      {profiles.some((profile) => profile.role === role) ? (
                        <div className="space-y-2">
                          <p className="text-sm font-semibold text-ink">Saved model profiles</p>
                          {profiles
                            .filter((profile) => profile.role === role)
                            .map((profile) => (
                              <div key={profile.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line/15 px-3 py-2 text-sm">
                                <div>
                                  <p className="font-semibold text-ink">{profile.name}</p>
                                  <p className="text-xs text-ink-muted">{profile.provider_model_id}</p>
                                </div>
                                <div className="flex items-center gap-2">
                                  <StatusBadge tone={profile.is_enabled ? "positive" : "warning"}>
                                    {profile.is_enabled ? "enabled" : "disabled"}
                                  </StatusBadge>
                                  {role === "reranking" ? (
                                    <Button
                                      type="button"
                                      size="small"
                                      variant="ghost"
                                      onClick={() => void toggleProfile(profile)}
                                      disabled={working !== null}
                                    >
                                      <Power className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                                      {profile.is_enabled ? "Disable reranker" : "Enable reranker"}
                                    </Button>
                                  ) : null}
                                  {profile.is_enabled && runtimeProfileIds[role] !== profile.id ? (
                                    <Button
                                      type="button"
                                      size="small"
                                      variant="secondary"
                                      onClick={() => {
                                        setRuntimeProfileIds((current) => ({ ...current, [role]: profile.id }));
                                        setValidation(null);
                                        setSetupRole(null);
                                        setNotice(`${titleize(role)} now uses ${profile.name}.`);
                                      }}
                                    >
                                      Use this
                                    </Button>
                                  ) : null}
                                </div>
                              </div>
                            ))}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </CardContent>
              </Card>
            );
          })}
        </div>

        {!canGoLive ? (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm">
            <p className="font-semibold text-ink">
              {runtimeBlockers.length} item{runtimeBlockers.length === 1 ? "" : "s"} blocking validation
            </p>
            <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-ink-muted">
              {runtimeBlockers.map((blocker) => (
                <li key={blocker}>{blocker}</li>
              ))}
            </ul>
            {unapprovedPatientConnections.length > 0 ? (
              <div className="mt-3">
                <Button
                  type="button"
                  size="small"
                  onClick={() => void approvePatientFacingConnections()}
                  disabled={working !== null}
                >
                  <ShieldCheck className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                  Approve {unapprovedPatientConnections.length} used connection
                  {unapprovedPatientConnections.length === 1 ? "" : "s"}
                </Button>
              </div>
            ) : null}
          </div>
        ) : (
          <div className="rounded-xl border border-teal/30 bg-teal/10 px-4 py-3 text-sm font-medium text-ink">
            Required models are assigned. Review privacy and go live below.
          </div>
        )}
      </section>

      <Card id="runtime-configuration">
        <CardHeader>
          <p className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Step 3</p>
          <h2 className="text-lg font-bold text-ink">Go live</h2>
          <p className="mt-1 text-sm text-ink-muted">
            Validate the draft, then activate an immutable runtime version. Live traffic stays on the current version until you activate.
          </p>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="grid gap-3 sm:grid-cols-2">
            {providerRoles.map((role) => {
              const matchingProfiles = profileChoices(role);
              return (
                <label key={role} className="block space-y-1.5 text-sm font-medium text-ink">
                  {titleize(role)}
                  {role === "generation" || role === "embeddings" ? " (required)" : " (optional)"}
                  <select
                    className="cura-field"
                    value={runtimeProfileIds[role] ?? ""}
                    onChange={(event) => setRuntimeProfileIds((current) => ({ ...current, [role]: event.target.value }))}
                  >
                    <option value="">Not selected</option>
                    {matchingProfiles.map((profile) => (
                      <option key={profile.id} value={profile.id} disabled={!profile.is_enabled}>
                        {profile.name}
                        {profile.is_enabled ? "" : " (disabled)"}
                      </option>
                    ))}
                  </select>
                </label>
              );
            })}
          </div>

          <label className="flex items-start gap-2 text-sm leading-6 text-ink-muted">
            <input
              type="checkbox"
              checked={runtimeAcknowledged}
              onChange={(event) => setRuntimeAcknowledged(event.target.checked)}
              className="mt-1 h-4 w-4 accent-teal"
            />
            I approve the selected privacy scope and understand when retrieved context may leave the private environment.
          </label>
          <label className="flex items-start gap-2 text-sm leading-6 text-ink-muted">
            <input
              type="checkbox"
              checked={runtimeFallback}
              onChange={(event) => setRuntimeFallback(event.target.checked)}
              className="mt-1 h-4 w-4 accent-teal"
            />
            Allow approved local-to-cloud fallback for new requests only.
          </label>

          {validation ? (
            <section className={cn("rounded-lg p-4 text-sm", validation.valid ? "cura-alert-success" : "cura-alert-warning")}>
              <p className="font-semibold">{validation.valid ? "Configuration is valid" : "Configuration needs attention"}</p>
              {validation.embedding_index_status ? <p className="mt-1">Embedding index: {validation.embedding_index_status}</p> : null}
              {validation.errors.length > 0 ? (
                <ul className="mt-2 list-disc space-y-1 pl-5">
                  {validation.errors.map((item) => <li key={item}>{item}</li>)}
                </ul>
              ) : null}
              {!validation.valid && unapprovedPatientConnections.length > 0 ? (
                <div className="mt-3">
                  <Button
                    type="button"
                    size="small"
                    onClick={() => void approvePatientFacingConnections()}
                    disabled={working !== null}
                  >
                    <ShieldCheck className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                    Approve used connections
                  </Button>
                </div>
              ) : null}
            </section>
          ) : null}

          <div className="flex flex-wrap gap-3">
            <Button type="button" variant="secondary" onClick={() => void validateRuntime()} disabled={working !== null}>
              <FlaskConical className="mr-2 h-4 w-4" aria-hidden="true" /> Validate configuration
            </Button>
            <Button type="button" onClick={() => void activateRuntime()} disabled={working !== null || !validation?.valid}>
              <CheckCircle2 className="mr-2 h-4 w-4" aria-hidden="true" /> Activate immutable version
            </Button>
          </div>
        </CardContent>
      </Card>

      <details id="embedding-migration" className="group rounded-xl border border-line/20 bg-surface/70">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4 [&::-webkit-details-marker]:hidden">
          <span>
            <span className="block text-xs font-semibold uppercase tracking-wide text-ink-muted">Advanced</span>
            <span className="mt-1 block text-base font-bold text-ink">Build, inspect, and activate</span>
            <span className="mt-1 block text-sm text-ink-muted">Embedding index — only when changing the embedding model.</span>
          </span>
          <span className="text-xs text-ink-muted transition group-open:rotate-180">⌄</span>
        </summary>
        <div className="space-y-4 border-t border-line/15 p-5">
          <div className="flex flex-wrap items-end gap-3">
            <div className="space-y-1.5 text-sm font-medium text-ink">
              <span>Vector dimensions</span>
              <p className="rounded-md border border-line/20 bg-canvas/40 px-3 py-2 text-sm font-normal text-ink">
                {knownEmbeddingDimensions != null
                  ? `${knownEmbeddingDimensions.toLocaleString()} (from validated embedding model)`
                  : "Unknown — validate the embedding model first"}
              </p>
            </div>
            <Button
              type="button"
              onClick={() => void rebuildEmbeddingIndex()}
              disabled={!runtimeProfileIds.embeddings || knownEmbeddingDimensions == null || working !== null}
            >
              <RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" /> Build new index
            </Button>
          </div>
          {embeddingIndexes.length === 0 ? <p className="text-sm text-ink-muted">No embedding index has been created yet.</p> : null}
          <div className="space-y-2">
            {embeddingIndexes.map((index) => {
              const progressPercent =
                typeof index.progress_percent === "number" ? Math.max(0, Math.min(100, index.progress_percent)) : null;
              const documentProgress =
                typeof index.documents_completed === "number" && typeof index.documents_total === "number"
                  ? `${index.documents_completed.toLocaleString()} / ${index.documents_total.toLocaleString()} documents`
                  : null;
              const chunkProgress =
                typeof index.chunks_embedded === "number"
                  ? typeof index.chunks_expected === "number"
                    ? `${index.chunks_embedded.toLocaleString()} / ${index.chunks_expected.toLocaleString()} chunks`
                    : `${index.chunks_embedded.toLocaleString()} chunks embedded`
                  : null;
              return (
                <div key={index.id} className="space-y-3 rounded-lg border border-line/20 p-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="font-semibold text-ink">
                        Index v{index.version} · {index.model}
                      </p>
                      <p className="mt-1 text-xs text-ink-muted">
                        {index.provider} · {index.dimensions.toLocaleString()} dimensions
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge tone={index.status === "active" ? "positive" : index.status === "failed" ? "danger" : "warning"}>
                        {index.status}
                      </StatusBadge>
                      {index.status === "ready" ? (
                        <Button type="button" size="small" onClick={() => void activateEmbeddingIndex(index)} disabled={working !== null}>
                          Activate
                        </Button>
                      ) : null}
                    </div>
                  </div>
                  {index.status === "building" ? (
                    <div className="space-y-2" aria-live="polite">
                      <div className="flex items-center justify-between gap-3 text-xs text-ink-muted">
                        <span className="inline-flex items-center gap-1.5">
                          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                          Building index…
                        </span>
                        <span>{progressPercent != null ? `${progressPercent}%` : "Starting…"}</span>
                      </div>
                      <div
                        className="h-2 overflow-hidden rounded-full bg-line/30"
                        role="progressbar"
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={progressPercent ?? 0}
                        aria-label={`Embedding index v${index.version} build progress`}
                      >
                        <div
                          className="h-full rounded-full bg-teal transition-[width] duration-500"
                          style={{ width: `${progressPercent ?? 5}%` }}
                        />
                      </div>
                      {documentProgress || chunkProgress ? (
                        <p className="text-xs text-ink-muted">
                          {[documentProgress, chunkProgress].filter(Boolean).join(" · ")}
                        </p>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      </details>

      <details id="configuration-history" className="group rounded-xl border border-line/20 bg-surface/70">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4 [&::-webkit-details-marker]:hidden">
          <span>
            <span className="block text-xs font-semibold uppercase tracking-wide text-ink-muted">Advanced</span>
            <span className="mt-1 block text-base font-bold text-ink">Rollback a validated release</span>
          </span>
          <span className="text-xs text-ink-muted transition group-open:rotate-180">⌄</span>
        </summary>
        <div className="space-y-3 border-t border-line/15 p-5">
          {history.length === 0 ? <p className="text-sm text-ink-muted">No configuration versions have been activated.</p> : null}
          {history.map((configuration) => (
            <div key={configuration.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line/20 p-3 text-sm">
              <div>
                <p className="font-semibold text-ink">Version {configuration.version}</p>
                <p className="mt-1 text-xs text-ink-muted">
                  {titleize(configuration.deployment_mode)} · activated {formatDateTime(configuration.activated_at)}
                </p>
              </div>
              <Button
                type="button"
                size="small"
                variant="secondary"
                onClick={() => void rollback(configuration.version)}
                disabled={working !== null || currentConfig?.version === configuration.version}
              >
                <RotateCcw className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> Roll back
              </Button>
            </div>
          ))}
        </div>
      </details>

      <details className="rounded-xl border border-line/20 bg-surface/70">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4 [&::-webkit-details-marker]:hidden">
          <span>
            <span className="block text-xs font-semibold uppercase tracking-wide text-ink-muted">Advanced</span>
            <span className="mt-1 block text-base font-bold text-ink">Manage saved connections</span>
          </span>
          <span className="text-xs text-ink-muted transition group-open:rotate-180">⌄</span>
        </summary>
        <div className="space-y-2 border-t border-line/15 p-5">
          {connections.length === 0 ? <p className="text-sm text-ink-muted">No provider connections are saved.</p> : null}
          {connections.map((connection) => (
            <div key={connection.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line/20 p-3 text-sm">
              <div>
                <p className="font-semibold text-ink">{connection.name}</p>
                <p className="mt-1 text-xs text-ink-muted">
                  {connection.provider_type} · {connection.deployment_mode} · {connection.status}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <StatusBadge tone={connectionTone(connection.status)}>{connection.status}</StatusBadge>
                <Button type="button" size="small" variant="ghost" onClick={() => void deleteConnection(connection)} disabled={working !== null}>
                  <Trash2 className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> Delete
                </Button>
              </div>
            </div>
          ))}
        </div>
      </details>
    </div>
  );
}
