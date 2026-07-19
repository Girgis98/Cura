"use client";

import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  Cloud,
  Cpu,
  Database,
  Eye,
  EyeOff,
  FlaskConical,
  Info,
  Layers3,
  Plus,
  Power,
  RefreshCw,
  RotateCcw,
  ServerCog,
  ShieldCheck,
  Trash2
} from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { apiRequest, isApiError } from "@/lib/api";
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
    sensitive_data_policy: "unreviewed",
    allow_local_to_cloud_fallback: false,
    privacy_acknowledged: false,
    values: {}
  };
}

function policyTone(policy: SensitiveDataPolicy): "positive" | "warning" | "danger" | "info" {
  if (policy === "approved") {
    return "positive";
  }
  if (policy === "blocked") {
    return "danger";
  }
  if (policy === "demo_only" || policy === "unreviewed") {
    return "warning";
  }
  return "info";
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

export function ProviderSetupWorkspace() {
  const { session } = useAuth();
  const [catalog, setCatalog] = useState<ProviderCatalogEntry[]>([]);
  const [connections, setConnections] = useState<ProviderConnection[]>([]);
  const [selectedProviderType, setSelectedProviderType] = useState("");
  const [selectedConnection, setSelectedConnection] = useState<ProviderConnection | null>(null);
  const [models, setModels] = useState<ProviderModel[]>([]);
  const [localDiscoverySource, setLocalDiscoverySource] = useState<"catalog" | "runtime">("catalog");
  const [localDiscoveryFramework, setLocalDiscoveryFramework] = useState<"all" | "huggingface" | "vllm" | "ollama" | "infinity">("all");
  const [localDiscoveryRole, setLocalDiscoveryRole] = useState<ConfigurableProfileRole>("generation");
  const [localDiscoveryQuery, setLocalDiscoveryQuery] = useState("");
  const [localDiscoveryResults, setLocalDiscoveryResults] = useState<LocalProviderDiscoveryItem[]>([]);
  const [selectedLocalCandidate, setSelectedLocalCandidate] = useState<string | null>(null);
  const [selectedLocalCandidateModelId, setSelectedLocalCandidateModelId] = useState<string | null>(null);
  const [pendingConnectionBaseUrl, setPendingConnectionBaseUrl] = useState<string | null>(null);
  const [pendingConnectionModelId, setPendingConnectionModelId] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<ModelProfile[]>([]);
  const [embeddingIndexes, setEmbeddingIndexes] = useState<EmbeddingIndex[]>([]);
  const [currentConfig, setCurrentConfig] = useState<RuntimeConfiguration | null>(null);
  const [history, setHistory] = useState<RuntimeConfiguration[]>([]);
  const [draft, setDraft] = useState<ConnectionDraft>(freshDraft());
  const [profileName, setProfileName] = useState("");
  const [profileRole, setProfileRole] = useState<ConfigurableProfileRole>("generation");
  const [profileModelId, setProfileModelId] = useState("");
  const [profileSettingsText, setProfileSettingsText] = useState("");
  const [ollamaModelToPull, setOllamaModelToPull] = useState("");
  const [rebuildDimensions, setRebuildDimensions] = useState("768");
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
  const connectionSelectionRequest = useRef(0);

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
  const latestEmbeddingIndex = embeddingIndexes[0] ?? null;
  const runtimeBlockers = [
    !runtimeProfileIds.generation ? "Generation model is not assigned" : null,
    !runtimeProfileIds.embeddings ? "Embedding model is not assigned" : null,
    runtimeProfileIds.embeddings && !latestEmbeddingIndex
      ? "Build an embedding index after assigning embeddings"
      : null,
    !runtimeAcknowledged ? "Privacy scope has not been approved for this release" : null
  ].filter((item): item is string => Boolean(item));
  const roleProfile = (role: ConfigurableProfileRole) => {
    const profileId = runtimeProfileIds[role];
    return profileId ? profiles.find((profile) => profile.id === profileId) ?? null : null;
  };
  const selectingConnection = selectedConnection !== null && working === `select-${selectedConnection.id}`;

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
  }, [pendingConnectionBaseUrl, pendingConnectionModelId, selectedLocalCandidateModelId, selectedProvider]);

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
    if (loading || !accessToken || selectedConnection || connections.length === 0) {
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
      setSelectedConnection(response.connection);
      setDraft(freshDraft(response.connection.deployment_mode));
      await selectConnection(response.connection, { announce: false });
      setNotice("Provider connection saved. Discover models before creating a model profile.");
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
      setNotice(`${response.items.length} model${response.items.length === 1 ? "" : "s"} discovered.`);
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
    setProfileName(`${titleize(localDiscoveryRole)} · ${modelId}`);
    if (item.provider_type === "ollama") {
      // Catalog search returns a candidate only; pulling remains an explicit
      // admin action through the running Ollama API.
      setOllamaModelToPull(modelId);
    }
    setDraft((current) => ({
      ...current,
      deployment_mode: "local",
      name: `${item.display_name} · ${modelId}`,
      values: {
        ...current.values,
        ...(item.base_url ? { base_url: item.base_url } : {}),
        ...(item.provider_type === "hugging_face_local" ? { model_id: modelId } : {})
      }
    }));
    setNotice(`${modelId} selected from the ${item.source === "catalog" ? "public catalog" : "runtime inventory"}. Save the connection, load it in the selected runtime if needed, then discover and validate it before creating its ${titleize(localDiscoveryRole).toLowerCase()} profile.`);
    document.getElementById("provider-connection")?.scrollIntoView({ behavior: "smooth", block: "start" });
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
    setWorking(`validate-${model.id}`);
    setError(null);
    try {
      const response = await apiRequest<{ model: ProviderModel }>(
        `/provider-connections/${selectedConnection.id}/models/${encodeURIComponent(model.provider_model_id)}/validate`,
        { method: "POST", accessToken }
      );
      setModels((current) => current.map((item) => (item.id === response.model.id ? response.model : item)));
      setNotice(`${response.model.display_name} was validated.`);
    } catch (requestError) {
      setError(isApiError(requestError) ? requestError.message : "Unable to validate the model.");
    } finally {
      setWorking(null);
    }
  }

  async function createProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedConnection || !accessToken || !profileName.trim() || !profileModelId) {
      setError("Choose a connection, model, role, and profile name.");
      return;
    }
    setWorking("profile");
    setError(null);
    try {
      const response = await apiRequest<ModelProfileResponse>("/model-profiles", {
        method: "POST",
        accessToken,
        json: {
          name: profileName.trim(),
          role: profileRole,
          provider_connection_id: selectedConnection.id,
          provider_model_id: profileModelId,
          settings: profileSettings(profileSettingsText)
        }
      });
      setProfiles((current) => [...current, response.profile]);
      setRuntimeProfileIds((current) => ({ ...current, [response.profile.role]: response.profile.id }));
      setProfileName("");
      setProfileSettingsText("");
      setNotice("Model profile created. Validate the runtime configuration before activation.");
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : "Unable to create the model profile.";
      setError(isApiError(requestError) ? requestError.message : message);
    } finally {
      setWorking(null);
    }
  }

  async function rebuildEmbeddingIndex() {
    if (!accessToken || !runtimeProfileIds.embeddings) {
      setError("Select an embedding profile before starting a new retrieval index.");
      return;
    }
    const dimensions = Number(rebuildDimensions);
    if (!Number.isInteger(dimensions) || dimensions < 1 || dimensions > 16384) {
      setError("Embedding dimensions must be a whole number between 1 and 16,384.");
      return;
    }
    setWorking("embedding-rebuild");
    setError(null);
    try {
      const response = await apiRequest<EmbeddingIndexResponse>("/embedding-indexes/rebuild", {
        method: "POST",
        accessToken,
        json: {
          embedding_profile_id: runtimeProfileIds.embeddings,
          dimensions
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

  return (
    <div className="space-y-6">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="cura-eyebrow">AI runtime control center · Provider administration</p>
          <StatusBadge tone={currentConfig ? "positive" : "warning"}>
            <Activity className="h-3.5 w-3.5" aria-hidden="true" />
            {currentConfig ? `Serving v${currentConfig.version}` : "Setup required"}
          </StatusBadge>
        </div>
        <h1 className="cura-title mt-2">Configure Cura’s AI runtime</h1>
        <p className="cura-lede mt-3">
          Choose one model for each job, validate the services, and publish one release.
          Draft changes never interrupt the version currently serving patients.
        </p>
      </div>

      <Card id="runtime-overview" className="border-teal/25 bg-gradient-to-br from-teal/10 via-surface to-surface">
        <CardContent className="p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <p className="cura-eyebrow">Runtime overview</p>
              <h2 className="mt-1 text-xl font-bold text-ink">Assign the three model roles</h2>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-ink-muted">
                Generation and embeddings are required. Reranking is optional and can be disabled
                without deleting its saved profile. Each card below is the current release draft.
              </p>
            </div>
            <ServerCog className="h-6 w-6 text-teal" aria-hidden="true" />
          </div>
          <div className="mt-5 grid gap-3 lg:grid-cols-3">
            {configurableProfileRoles.map((role) => {
              const profile = roleProfile(role);
              const required = role !== "reranking";
              const ready = Boolean(profile?.is_enabled);
              return (
                <div key={role} className={cn("rounded-xl border p-4", ready ? "border-teal/40 bg-teal/5" : "border-line/25 bg-surface/70")}>
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="text-sm font-bold text-ink">{titleize(role)}{required ? " · required" : " · optional"}</p>
                      <p className="mt-1 text-xs leading-5 text-ink-muted">{roleDescriptions[role]}</p>
                    </div>
                    <StatusBadge tone={ready ? "positive" : role === "reranking" ? "neutral" : "warning"}>
                      {ready ? "Ready" : role === "reranking" ? "Off" : "Needs setup"}
                    </StatusBadge>
                  </div>
                  <p className="mt-3 min-h-10 text-xs text-ink-muted">
                    {profile ? `${profile.name} · ${profile.provider_model_id}` : "No enabled profile assigned"}
                  </p>
                  <Button
                    type="button"
                    size="small"
                    variant="secondary"
                    className="mt-3"
                    onClick={() => {
                      setProfileRole(role);
                      setLocalDiscoveryRole(role);
                      document.getElementById("model-profiles")?.scrollIntoView({ behavior: "smooth", block: "start" });
                    }}
                  >
                    {profile ? "Change model" : "Configure role"}
                    <ArrowRight className="ml-1.5 h-3.5 w-3.5" aria-hidden="true" />
                  </Button>
                </div>
              );
            })}
          </div>
          <div className="mt-4 grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(16rem,0.65fr)]">
            <div className={cn("rounded-lg border p-3 text-sm", runtimeBlockers.length === 0 ? "border-teal/30 bg-teal/5" : "border-amber-500/30 bg-amber-500/10")}>
              <p className="font-semibold text-ink">{runtimeBlockers.length === 0 ? "Ready to validate" : `${runtimeBlockers.length} item${runtimeBlockers.length === 1 ? "" : "s"} blocking validation`}</p>
              {runtimeBlockers.length > 0 ? <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-ink-muted">{runtimeBlockers.map((blocker) => <li key={blocker}>{blocker}</li>)}</ul> : <p className="mt-1 text-xs text-ink-muted">Validate the draft, then activate it as a new immutable version.</p>}
            </div>
            <div className="rounded-lg border border-line/20 bg-mist/60 p-3 text-xs text-ink-muted">
              <p className="font-semibold text-ink">Current traffic</p>
              <p className="mt-1">{currentConfig ? `Version ${currentConfig.version} · ${titleize(currentConfig.deployment_mode)}` : "No runtime version is active"}</p>
              {latestEmbeddingIndex ? <p className="mt-1">Embedding index v{latestEmbeddingIndex.version} · {latestEmbeddingIndex.status}</p> : null}
            </div>
          </div>
        </CardContent>
      </Card>

      <details id="data-boundary" className="group rounded-xl border border-line/20 bg-surface/70">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4 [&::-webkit-details-marker]:hidden">
          <span>
            <span className="block cura-eyebrow">Step 1 · Data boundary</span>
            <span className="mt-1 block text-lg font-bold text-ink">Where should patient data run?</span>
            <span className="mt-1 block text-sm text-ink-muted">This filters the provider catalog. It does not start containers or silently switch providers.</span>
          </span>
          <span className="text-xs text-ink-muted transition group-open:rotate-180">⌄</span>
        </summary>
        <div className="grid gap-3 border-t border-line/15 p-5 md:grid-cols-3">
          {deploymentIntents.map((intent) => {
            const Icon = intent.icon;
            const selected = draft.deployment_mode === intent.mode;
            return (
              <button
                key={intent.mode}
                type="button"
                aria-pressed={selected}
                onClick={() => changeConnectionDeploymentMode(intent.mode)}
                className={cn(
                  "group rounded-xl border p-4 text-left transition hover:-translate-y-0.5 hover:border-teal/50 hover:shadow-sm",
                  selected ? "border-teal bg-teal/10 shadow-[0_0_0_1px_rgba(20,184,166,0.2)]" : "border-line/30 bg-surface/60"
                )}
              >
                <div className="flex items-start justify-between gap-3">
                  <span className={cn("grid h-9 w-9 place-items-center rounded-lg", selected ? "bg-teal text-white" : "bg-mist text-teal")}><Icon className="h-4 w-4" aria-hidden="true" /></span>
                  {selected ? <CheckCircle2 className="h-4 w-4 text-teal" aria-hidden="true" /> : null}
                </div>
                <p className="mt-3 text-sm font-bold text-ink">{intent.label}</p>
                <p className="mt-1 text-xs leading-5 text-ink-muted">{intent.description}</p>
                <p className="mt-3 text-[0.68rem] font-semibold uppercase tracking-wide text-teal">{intent.detail}</p>
              </button>
            );
          })}
        </div>
      </details>

      <details className="group rounded-xl border border-line/20 bg-surface/70">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4 text-sm font-semibold text-ink [&::-webkit-details-marker]:hidden">
          <span className="flex items-center gap-2"><Info className="h-4 w-4 text-teal" aria-hidden="true" /> What each runtime role controls</span>
          <span className="text-xs text-ink-muted transition group-open:rotate-180">⌄</span>
        </summary>
        <div className="grid gap-3 border-t border-line/15 px-5 py-4 sm:grid-cols-2 xl:grid-cols-4">
          {providerRoles.map((role) => (
            <div key={role} className="rounded-lg bg-mist/70 p-3">
              <div className="flex items-center gap-2 text-sm font-bold text-ink">
                {role === "generation" ? <ServerCog className="h-4 w-4 text-teal" aria-hidden="true" /> : null}
                {role === "embeddings" ? <Database className="h-4 w-4 text-teal" aria-hidden="true" /> : null}
                {role === "reranking" ? <Layers3 className="h-4 w-4 text-teal" aria-hidden="true" /> : null}
                {role === "safety_classifier" ? <ShieldCheck className="h-4 w-4 text-teal" aria-hidden="true" /> : null}
                {titleize(role)}
              </div>
              <p className="mt-1 text-xs leading-5 text-ink-muted">{roleDescriptions[role]}</p>
            </div>
          ))}
        </div>
      </details>

      {error ? <p role="alert" aria-live="assertive" className="cura-alert-danger p-4 text-sm">{error}</p> : null}
      {notice ? <p role="status" aria-live="polite" className="cura-alert-success p-4 text-sm">{notice}</p> : null}

      <div className="grid gap-6 xl:grid-cols-[22rem_minmax(0,1fr)]">
        <div className="space-y-6">
          <Card id="provider-connection">
            <CardHeader>
              <p className="cura-eyebrow">Step 2 · Connection</p>
              <h2 className="text-lg font-bold">Save a provider connection</h2>
              <p className="mt-1 text-sm text-ink-muted">Use this form for a new service. Existing services appear below and can be selected for discovery and role assignment.</p>
            </CardHeader>
            <CardContent>
              {loading ? <p className="text-sm text-ink-muted">Loading provider catalog…</p> : null}
              {!loading ? (
                <form className="space-y-4" onSubmit={(event) => void createConnection(event)}>
                  <label className="block space-y-1.5 text-sm font-medium text-ink">
                    Deployment mode
                    <select
                      className="cura-field"
                      value={draft.deployment_mode}
                      onChange={(event) => changeConnectionDeploymentMode(event.target.value as DeploymentMode)}
                    >
                      {(["local", "cloud", "hybrid"] as DeploymentMode[]).map((mode) => (
                        <option key={mode} value={mode}>{titleize(mode)}</option>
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
                          <option key={provider.provider_type} value={provider.provider_type}>{provider.display_name}</option>
                        ))}
                      </select>
                    </label>
                  ) : (
                    <p role="status" className="rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs leading-5 text-ink-muted">
                      No {titleize(draft.deployment_mode)} provider is enabled for this deployment. An administrator must update the provider allowlist/Compose profile before this mode can be configured.
                    </p>
                  )}
                  {selectedProvider ? (
                    <div className="flex flex-wrap gap-2">
                      <StatusBadge tone={selectedProvider.deployment_modes.includes("local") ? "info" : "warning"}>{selectedProvider.access_tier}</StatusBadge>
                      <StatusBadge tone={policyTone(selectedProvider.sensitive_data_policy)}>{titleize(selectedProvider.sensitive_data_policy)}</StatusBadge>
                    </div>
                  ) : null}
                  <label className="block space-y-1.5 text-sm font-medium text-ink">
                    Connection name
                    <Input value={draft.name} onChange={(event) => setDraft((current) => ({ ...current, name: event.target.value }))} maxLength={200} required />
                  </label>
                  {selectedProvider?.connection_fields.map((field) => (
                    <label key={field.key} className="block space-y-1.5 text-sm font-medium text-ink">
                      {field.label}{field.required ? "" : " (optional)"}
                      <Input
                        type={field.secret && !showSecrets ? "password" : field.type === "url" ? "url" : "text"}
                        autoComplete={field.secret ? "new-password" : undefined}
                        value={draft.values[field.key] ?? ""}
                        onChange={(event) => setDraft((current) => ({
                          ...current,
                          values: { ...current.values, [field.key]: event.target.value }
                        }))}
                        required={field.required}
                      />
                      {field.help_text ? <span className="text-xs font-normal text-ink-soft">{field.help_text}</span> : null}
                    </label>
                  ))}
                  <p className="rounded-md bg-mist p-3 text-xs leading-5 text-ink-muted">
                    Connection settings are saved with this provider connection. Credentials use a
                    separate encrypted field and are cleared from this form after submission.
                  </p>
                  {selectedProvider?.connection_fields.some((field) => field.secret) ? (
                    <Button type="button" size="small" variant="ghost" onClick={() => setShowSecrets((current) => !current)}>
                      {showSecrets ? <EyeOff className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> : <Eye className="mr-1 h-3.5 w-3.5" aria-hidden="true" />}
                      {showSecrets ? "Hide secret fields" : "Show secret fields"}
                    </Button>
                  ) : null}
                  <label className="flex items-start gap-2 text-sm text-ink-muted">
                    <input
                      type="checkbox"
                      checked={draft.privacy_acknowledged}
                      onChange={(event) => setDraft((current) => ({ ...current, privacy_acknowledged: event.target.checked }))}
                      className="mt-1 h-4 w-4 accent-teal"
                    />
                    I understand whether retrieved context may leave this private environment.
                  </label>
                  <label className="flex items-start gap-2 text-sm text-ink-muted">
                    <input
                      type="checkbox"
                      checked={draft.allow_local_to_cloud_fallback}
                      onChange={(event) => setDraft((current) => ({ ...current, allow_local_to_cloud_fallback: event.target.checked }))}
                      className="mt-1 h-4 w-4 accent-teal"
                    />
                    Allow explicitly approved local-to-cloud fallback.
                  </label>
                  <label className="block space-y-1.5 text-sm font-medium text-ink">
                    Sensitive-data policy
                    <select
                      className="cura-field"
                      value={draft.sensitive_data_policy}
                      onChange={(event) => setDraft((current) => ({ ...current, sensitive_data_policy: event.target.value as SensitiveDataPolicy }))}
                    >
                      {policyOptions.map((policy) => <option key={policy} value={policy}>{titleize(policy)}</option>)}
                    </select>
                  </label>
                  <div className="grid gap-2 sm:grid-cols-2">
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
            </CardContent>
          </Card>

          <details id="embedding-migration" className="group">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-xl border border-line/20 bg-surface/80 px-5 py-4 [&::-webkit-details-marker]:hidden">
              <span>
                <span className="block cura-eyebrow">Advanced · Embedding index</span>
                <span className="mt-1 block text-lg font-bold text-ink">Build, inspect, and activate</span>
                <span className="mt-1 block text-sm text-ink-muted">Re-index only when changing the embedding model or dimensions.</span>
              </span>
              <span className="text-xs text-ink-muted transition group-open:rotate-180">⌄</span>
            </summary>
            <Card className="mt-3">
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="text-sm font-semibold text-ink">Index versions</p>
                  <Button type="button" size="small" variant="ghost" onClick={() => void loadEmbeddingIndexes()} disabled={working !== null}>
                    <RefreshCw className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> Refresh
                  </Button>
                </div>
              </CardHeader>
            <CardContent className="space-y-4">
              <p className="text-sm leading-6 text-ink-muted">
                Changing an embedding model creates a new index version. It must finish building and pass integrity checks before activation; active retrieval is never mixed with the candidate vectors.
              </p>
              <div className="flex flex-wrap items-end gap-3">
                <label className="block space-y-1.5 text-sm font-medium text-ink">
                  Expected dimensions
                  <Input type="number" min="1" max="16384" value={rebuildDimensions} onChange={(event) => setRebuildDimensions(event.target.value)} className="w-40" />
                </label>
                <Button type="button" onClick={() => void rebuildEmbeddingIndex()} disabled={!runtimeProfileIds.embeddings || working !== null}>
                  <RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" /> Build new index
                </Button>
              </div>
              {embeddingIndexes.length === 0 ? <p className="text-sm text-ink-muted">No embedding index has been created yet.</p> : null}
              <div className="space-y-2">
                {embeddingIndexes.map((index) => (
                  <div key={index.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line/20 p-3 text-sm">
                    <div>
                      <p className="font-semibold text-ink">Index v{index.version} · {index.model}</p>
                      <p className="mt-1 text-xs text-ink-muted">{index.provider} · {index.dimensions.toLocaleString()} dimensions</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge tone={index.status === "active" ? "positive" : index.status === "failed" ? "danger" : "warning"}>{index.status}</StatusBadge>
                      {index.status === "ready" ? (
                        <Button type="button" size="small" onClick={() => void activateEmbeddingIndex(index)} disabled={working !== null}>Activate</Button>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
            </Card>
          </details>

          <Card id="provider-inventory">
            <CardHeader>
              <p className="cura-eyebrow">Saved connections</p>
              <h2 className="text-lg font-bold">Your model services</h2>
              <p className="mt-1 text-sm text-ink-muted">Select one to load its models and assign roles.</p>
            </CardHeader>
            <CardContent className="space-y-2">
              {connections.length === 0 ? <p className="text-sm text-ink-muted">No provider connections are saved.</p> : null}
              {connections.map((connection) => (
                <div key={connection.id} className={cn("rounded-lg border p-3", selectedConnection?.id === connection.id ? "border-teal bg-teal/5" : "border-line/20")}>
                  <button
                    type="button"
                    className="w-full text-left"
                    aria-pressed={selectedConnection?.id === connection.id}
                    onClick={() => void selectConnection(connection)}
                    disabled={working !== null}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="font-semibold text-ink">{connection.name}</p>
                      <div className="flex items-center gap-2">
                        {selectedConnection?.id === connection.id ? <StatusBadge tone="info">selected</StatusBadge> : null}
                        <StatusBadge tone={connectionTone(connection.status)}>{connection.status}</StatusBadge>
                      </div>
                    </div>
                    <p className="mt-1 text-xs text-ink-muted">{connection.provider_type} · {connection.deployment_mode}</p>
                    <p className="mt-1 text-xs text-ink-soft">Secret {connection.secret_hint ?? "not configured"}</p>
                  </button>
                  <div className="mt-2 flex justify-end">
                    <Button type="button" size="small" variant="ghost" onClick={() => void deleteConnection(connection)} disabled={working !== null}>
                      <Trash2 className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> Delete
                    </Button>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>

        <div className="space-y-6">
          <Card id="model-discovery">
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <p className="cura-eyebrow">Step 3 · Models</p>
                    <h2 className="text-lg font-bold">Find and validate models</h2>
                </div>
                {selectedConnection ? <StatusBadge tone={selectingConnection ? "warning" : "info"}>{selectingConnection ? "Loading models" : "Connection selected"}</StatusBadge> : selectedLocalCandidate ? <StatusBadge tone="warning">Candidate not saved</StatusBadge> : <StatusBadge tone="warning">Select a connection</StatusBadge>}
              </div>
            </CardHeader>
            <CardContent className="space-y-3">
              {selectedConnection ? (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-teal/25 bg-teal/5 p-4">
                  <div className="min-w-0">
                    <p className="text-xs font-semibold uppercase tracking-wide text-teal">Selected connection</p>
                    <p className="mt-1 truncate text-sm font-bold text-ink">{selectedConnection.name}</p>
                    <p className="mt-1 text-xs text-ink-muted">{titleize(selectedConnection.provider_type)} · {titleize(selectedConnection.deployment_mode)} · {titleize(selectedConnection.status)}</p>
                  </div>
                  <Button type="button" size="small" variant="secondary" onClick={() => void discoverModels()} disabled={working !== null}>
                    <RefreshCw className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                    {selectingConnection ? "Loading saved models…" : working === "discover" ? "Discovering…" : "Discover on this connection"}
                  </Button>
                </div>
              ) : selectedLocalCandidate ? (
                <div className="rounded-xl border border-teal/30 bg-teal/5 p-4 text-sm text-ink-muted">
                  <p className="font-semibold text-ink">Candidate selected: {selectedLocalCandidateModelId ?? selectedLocalCandidate}</p>
                  <p className="mt-1 leading-5">This is not a connection yet. Save the pre-filled connection in Step 2, then select it here to discover and validate the model. Only validated models can be assigned to a role.</p>
                  <a className="mt-2 inline-flex font-semibold text-teal underline" href="#provider-connection">Save this candidate as a connection <ArrowRight className="ml-1 h-3.5 w-3.5" aria-hidden="true" /></a>
                </div>
              ) : (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-ink-muted">
                  Select a saved connection in <a className="font-semibold text-teal underline" href="#provider-inventory">Your model services</a> to load and validate its models.
                </div>
              )}
              <div className="rounded-xl border border-teal/20 bg-teal/5 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="text-sm font-semibold text-ink">Find a model before it is loaded</p>
                    <p className="mt-1 text-xs leading-5 text-ink-muted">
                      Search the selected framework&apos;s public catalog or inspect models already exposed
                      by the running service. Catalog results are candidates; save, load, discover, and
                      validate them before activation.
                    </p>
                  </div>
                  <Cpu className="h-5 w-5 text-teal" aria-hidden="true" />
                </div>
                <div className="mt-3 grid gap-2 md:grid-cols-[10rem_11rem_minmax(0,1fr)_auto]">
                  <label className="sr-only" htmlFor="local-discovery-source">Model source</label>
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
                  <label className="sr-only" htmlFor="local-discovery-framework">Local framework</label>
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
                  <label className="sr-only" htmlFor="local-discovery-role">Local model role</label>
                  <select
                    id="local-discovery-role"
                    className="cura-field"
                    value={localDiscoveryRole}
                    onChange={(event) => {
                      const role = event.target.value as ConfigurableProfileRole;
                      setLocalDiscoveryRole(role);
                      setProfileRole(role);
                      setLocalDiscoveryResults([]);
                      clearLocalCandidate();
                    }}
                  >
                    {configurableProfileRoles.map((role) => <option key={role} value={role}>{titleize(role)} model</option>)}
                  </select>
                  <label className="sr-only" htmlFor="local-discovery-query">Search local model names</label>
                  <Input
                    id="local-discovery-query"
                    value={localDiscoveryQuery}
                    onChange={(event) => setLocalDiscoveryQuery(event.target.value)}
                    placeholder="Optional model-name search, e.g. Qwen or gte"
                  />
                  <Button type="button" onClick={() => void discoverLocalModels()} disabled={working !== null}>
                    {working === "local-discovery" ? "Searching…" : localDiscoverySource === "catalog" ? "Search catalogs" : "Inspect runtimes"}
                  </Button>
                </div>
                {localDiscoveryResults.length > 0 ? (
                  <div className="mt-4 space-y-2">
                    {localDiscoveryResults.map((item) => (
                      <article key={`${item.provider_type}:${item.display_name}`} className="rounded-lg border border-line/20 bg-surface/70 p-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div>
                            <p className="text-sm font-semibold text-ink">{item.display_name}</p>
                            <p className="text-xs text-ink-soft">{item.base_url ?? "native local adapter"}</p>
                          </div>
                          <div className="flex items-center gap-2">
                            <StatusBadge tone="info">{item.source === "catalog" ? "catalog" : "runtime"}</StatusBadge>
                            <StatusBadge tone={item.status === "available" ? "positive" : "danger"}>{item.status}</StatusBadge>
                          </div>
                        </div>
                        {item.error ? <p className="mt-2 text-xs text-danger">{item.error}</p> : null}
                        {item.status === "available" && item.models.length === 0 ? <p className="mt-2 text-xs text-ink-muted">No matching models were returned for this role and framework.</p> : null}
                        <div className="mt-2 space-y-2">
                          {item.models.map((model) => {
                            const candidateKey = `${item.provider_type}:${model.provider_model_id}`;
                            return (
                              <div key={candidateKey} className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-mist/70 px-3 py-2">
                                <div>
                                  <p className="text-sm font-medium text-ink">{model.display_name}</p>
                                  <p className="text-xs text-ink-soft">{model.provider_model_id}{model.installed === false ? " · not loaded locally" : ""}</p>
                                </div>
                                <Button type="button" size="small" variant={selectedLocalCandidate === candidateKey ? "primary" : "secondary"} onClick={() => configureLocalCandidate(item, model.provider_model_id)}>
                                  {selectedLocalCandidate === candidateKey ? "Selected" : "Configure this model"}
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
              {selectedConnection?.provider_type === "ollama" ? (
                <div className="rounded-lg border border-teal/20 bg-teal/5 p-3">
                  <p className="text-sm font-semibold text-ink">Pull a local Ollama model</p>
                  <p className="mt-1 text-xs text-ink-muted">This downloads the exact model into Ollama’s private Compose volume. It does not grant the application Docker access.</p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Input
                      value={ollamaModelToPull}
                      onChange={(event) => setOllamaModelToPull(event.target.value)}
                      placeholder="e.g. llama3.2 or nomic-embed-text"
                      aria-label="Ollama model to pull"
                      className="min-w-[16rem] flex-1"
                      disabled={working !== null}
                    />
                    <Button type="button" variant="secondary" onClick={() => void pullOllamaModel()} disabled={working !== null || !ollamaModelToPull.trim()}>
                      {working === "pull-ollama" ? "Pulling…" : "Pull model"}
                    </Button>
                  </div>
                </div>
              ) : null}
              {!selectedConnection && models.length > 0 ? (
                <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs leading-5 text-ink-muted">
                  These are connection-test results. Save the connection to persist the model list,
                  run capability validation, and assign a role profile.
                </p>
              ) : null}
              {selectedConnection && models.length === 0 ? <p className="text-sm text-ink-muted">No models have been discovered for this connection.</p> : null}
              {models.map((model) => (
                <article key={model.id} className="rounded-lg border border-line/20 p-4 text-sm">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <p className="font-semibold text-ink">{model.display_name}</p>
                      <p className="mt-1 text-xs text-ink-soft">{model.provider_model_id}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge tone={model.status === "validated" ? "positive" : "warning"}>{model.status}</StatusBadge>
                      <Button type="button" size="small" variant="secondary" onClick={() => void validateModel(model)} disabled={working !== null || model.status === "validated" || !selectedConnection}>
                        <ShieldCheck className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> {model.status === "validated" ? "Validated" : selectedConnection ? "Validate" : "Save to validate"}
                      </Button>
                    </div>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2 text-xs">
                    {Object.entries(model.capabilities)
                      .filter(([, value]) => value === true)
                      .map(([capability]) => <StatusBadge key={capability} tone="info">{titleize(capability)}</StatusBadge>)}
                    {model.embedding_dimensions ? <StatusBadge tone="neutral">{model.embedding_dimensions} dimensions</StatusBadge> : null}
                    {model.context_window ? <StatusBadge tone="neutral">{model.context_window.toLocaleString()} context</StatusBadge> : null}
                  </div>
                </article>
              ))}
            </CardContent>
          </Card>

          <Card id="model-profiles">
            <CardHeader>
                  <p className="cura-eyebrow">Step 4 · Roles</p>
                  <h2 className="text-lg font-bold">Assign runtime roles</h2>
              <p className="mt-1 text-sm text-ink-muted">
                Each role becomes its own persisted profile. Select a different saved connection in
                the inventory when generation, embeddings, and reranking use different providers.
              </p>
            </CardHeader>
            <CardContent>
              <div className="grid gap-2 sm:grid-cols-3" role="tablist" aria-label="Model profile role">
                {configurableProfileRoles.map((role) => {
                  const enabled = availableProfileRoles.includes(role);
                  return (
                    <button
                      key={role}
                      type="button"
                      role="tab"
                      aria-selected={profileRole === role}
                      onClick={() => {
                        setProfileRole(role);
                        setLocalDiscoveryRole(role);
                        setLocalDiscoveryResults([]);
                        clearLocalCandidate();
                      }}
                      className={cn(
                        "rounded-lg border px-3 py-2 text-left text-sm transition",
                        profileRole === role && enabled
                          ? "border-teal bg-teal/10 text-ink"
                          : "border-line/20 bg-mist/40 text-ink-muted",
                      )}
                    >
                      <span className="block font-semibold">{titleize(role)}</span>
                      <span className="mt-1 block text-xs leading-4">
                        {roleDescriptions[role]}
                      </span>
                    </button>
                  );
                })}
              </div>
              <form className="mt-5 grid gap-4 md:grid-cols-2" onSubmit={(event) => void createProfile(event)}>
                <label className="block space-y-1.5 text-sm font-medium text-ink">
                  {titleize(profileRole)} profile name
                  <Input value={profileName} onChange={(event) => setProfileName(event.target.value)} maxLength={200} required />
                </label>
                <div className="rounded-lg bg-mist p-3 text-sm text-ink-muted">
                  <p className="font-semibold text-ink">Selected connection</p>
                  <p className="mt-1">{selectedConnection ? `${selectedConnection.name} · ${selectedConnection.provider_type}` : selectedLocalCandidate ? `Candidate ${selectedLocalCandidateModelId ?? "selected"} is ready to save in Step 2.` : "Select a saved connection in Provider inventory."}</p>
                </div>
                <label className="block space-y-1.5 text-sm font-medium text-ink md:col-span-2">
                  Validated {titleize(profileRole)} model
                  <select className="cura-field" value={profileModelId} onChange={(event) => setProfileModelId(event.target.value)} disabled={!selectedConnection || roleModels.length === 0}>
                    <option value="">{roleModels.length > 0 ? "Select a validated model" : `No validated ${titleize(profileRole).toLowerCase()} model discovered`}</option>
                    {roleModels.map((model) => <option key={model.id} value={model.provider_model_id}>{model.display_name}</option>)}
                  </select>
                </label>
                <label className="block space-y-1.5 text-sm font-medium text-ink md:col-span-2">
                  Settings JSON (optional)
                  <Textarea value={profileSettingsText} onChange={(event) => setProfileSettingsText(event.target.value)} placeholder={'{"temperature": 0, "max_output_tokens": 800}'} className="min-h-20" />
                </label>
                <div className="md:col-span-2">
                  <Button type="submit" disabled={!selectedConnection || !profileModelId || working !== null}>
                    <Plus className="mr-2 h-4 w-4" aria-hidden="true" /> Create profile
                  </Button>
                </div>
              </form>
              {selectedConnection && roleModels.length === 0 ? (
                <p className="mt-4 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs leading-5 text-ink-muted">
                  Discover models for this connection, then validate one that supports {titleize(profileRole).toLowerCase()}. Discovered-but-unvalidated models cannot be activated in a runtime profile.
                </p>
              ) : null}
              {profiles.length > 0 ? (
                <div className="mt-5 space-y-2">
                  <p className="text-sm font-semibold text-ink">Saved model profiles</p>
                  {profiles.map((profile) => (
                    <div key={profile.id} className="flex flex-wrap items-center justify-between gap-3 rounded-md bg-mist px-3 py-2 text-sm">
                      <div className="min-w-0">
                        <p className="font-semibold text-ink">{profile.name}</p>
                        <p className="mt-1 truncate text-xs text-ink-muted">{titleize(profile.role)} · {profile.provider_model_id}</p>
                      </div>
                      <div className="flex items-center gap-2">
                        <StatusBadge tone={profile.is_enabled ? "positive" : "warning"}>
                          {profile.is_enabled ? "enabled" : "disabled"}
                        </StatusBadge>
                        {profile.role === "reranking" ? (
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
                      </div>
                    </div>
                  ))}
                </div>
              ) : null}
            </CardContent>
          </Card>

          <Card id="runtime-configuration">
            <CardHeader>
              <p className="cura-eyebrow">Step 5 · Release</p>
              <h2 className="text-lg font-bold">Validate and activate</h2>
            </CardHeader>
            <CardContent className="space-y-5">
              <div className="grid gap-4 md:grid-cols-2">
                <label className="block space-y-1.5 text-sm font-medium text-ink">
                  Runtime mode
                  <select
                    className="cura-field"
                    value={runtimeMode}
                    onChange={(event) => changeConnectionDeploymentMode(event.target.value as DeploymentMode)}
                  >
                    {(["local", "cloud", "hybrid"] as DeploymentMode[]).map((mode) => <option key={mode} value={mode}>{titleize(mode)}</option>)}
                  </select>
                </label>
                <div className="rounded-lg bg-mist p-3 text-sm text-ink-muted">
                  <p className="font-semibold text-ink">Current status</p>
                  <p className="mt-1">{currentConfig ? `Version ${currentConfig.version} · ${titleize(currentConfig.deployment_mode)}` : "No runtime configuration is active."}</p>
                </div>
              </div>
              <div className="grid gap-4 md:grid-cols-2">
                {providerRoles.map((role) => {
                  const matchingProfiles = profileChoices(role);
                  return (
                    <label key={role} className="block space-y-1.5 text-sm font-medium text-ink">
                      {titleize(role)} profile{role === "generation" || role === "embeddings" ? " (required)" : " (optional)"}
                      <select className="cura-field" value={runtimeProfileIds[role] ?? ""} onChange={(event) => setRuntimeProfileIds((current) => ({ ...current, [role]: event.target.value }))}>
                        <option value="">Not selected</option>
                        {matchingProfiles.map((profile) => <option key={profile.id} value={profile.id} disabled={!profile.is_enabled}>{profile.name}{profile.is_enabled ? "" : " (disabled)"}</option>)}
                      </select>
                      {role === "reranking" ? <span className="text-xs font-normal text-ink-muted">Leave this unselected to use dense/lexical fusion without a cross-encoder reranker.</span> : null}
                    </label>
                  );
                })}
              </div>
              <label className="flex items-start gap-2 text-sm leading-6 text-ink-muted">
                <input type="checkbox" checked={runtimeAcknowledged} onChange={(event) => setRuntimeAcknowledged(event.target.checked)} className="mt-1 h-4 w-4 accent-teal" />
                I approve the selected privacy scope and understand when retrieved context may leave the private environment.
              </label>
              <label className="flex items-start gap-2 text-sm leading-6 text-ink-muted">
                <input type="checkbox" checked={runtimeFallback} onChange={(event) => setRuntimeFallback(event.target.checked)} className="mt-1 h-4 w-4 accent-teal" />
                Allow approved local-to-cloud fallback for new requests only.
              </label>
              {validation ? (
                <section className={cn("rounded-lg p-4 text-sm", validation.valid ? "cura-alert-success" : "cura-alert-warning")}>
                  <p className="font-semibold">{validation.valid ? "Configuration is valid" : "Configuration needs attention"}</p>
                  {validation.embedding_index_status ? <p className="mt-1">Embedding index: {validation.embedding_index_status}</p> : null}
                  {validation.errors.length > 0 ? <ul className="mt-2 list-disc space-y-1 pl-5">{validation.errors.map((item) => <li key={item}>{item}</li>)}</ul> : null}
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

          <details id="configuration-history" className="group">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-xl border border-line/20 bg-surface/80 px-5 py-4 [&::-webkit-details-marker]:hidden">
              <span>
                <span className="block cura-eyebrow">Advanced · Configuration history</span>
                <span className="mt-1 block text-lg font-bold text-ink">Rollback a validated release</span>
                <span className="mt-1 block text-sm text-ink-muted">Older immutable versions remain available for recovery.</span>
              </span>
              <span className="text-xs text-ink-muted transition group-open:rotate-180">⌄</span>
            </summary>
            <Card className="mt-3">
              <CardContent className="space-y-3">
              {history.length === 0 ? <p className="text-sm text-ink-muted">No configuration versions have been activated.</p> : null}
              {history.map((configuration) => (
                <div key={configuration.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line/20 p-3 text-sm">
                  <div>
                    <p className="font-semibold text-ink">Version {configuration.version}</p>
                    <p className="mt-1 text-xs text-ink-muted">{titleize(configuration.deployment_mode)} · activated {formatDateTime(configuration.activated_at)}</p>
                  </div>
                  <Button type="button" size="small" variant="secondary" onClick={() => void rollback(configuration.version)} disabled={working !== null || currentConfig?.version === configuration.version}>
                    <RotateCcw className="mr-1 h-3.5 w-3.5" aria-hidden="true" /> Roll back
                  </Button>
                </div>
              ))}
              </CardContent>
            </Card>
          </details>
        </div>
      </div>
    </div>
  );
}
