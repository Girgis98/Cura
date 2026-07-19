import type { IsoDateTime } from "@/lib/contracts/common";

export type DeploymentMode = "local" | "cloud" | "hybrid";
export type SensitiveDataPolicy =
  | "approved"
  | "deidentified_only"
  | "demo_only"
  | "blocked"
  | "unreviewed";
export type AccessTier =
  | "local"
  | "permanent_free"
  | "free_tier"
  | "trial_credit"
  | "paid"
  | "unknown";
export type ProviderRole =
  | "generation"
  | "embeddings"
  | "reranking"
  | "safety_classifier"
  | "query_rewrite"
  | "conversation_summary";

export interface ModelCapabilities {
  chat: boolean | null;
  streaming: boolean | null;
  embeddings: boolean | null;
  reranking: boolean | null;
  structured_output: boolean | null;
  tool_calling: boolean | null;
  vision: boolean | null;
  context_window: number | null;
  max_output_tokens: number | null;
  embedding_dimensions: number | null;
  input_cost_per_million: number | null;
  output_cost_per_million: number | null;
  capability_source: string;
  last_verified_at: IsoDateTime | null;
}

export interface ProviderFormField {
  key: string;
  label: string;
  type: string;
  required: boolean;
  help_text: string | null;
  secret: boolean;
  default_value: string | number | boolean | null;
}

export interface ProviderCatalogEntry {
  provider_type: string;
  display_name: string;
  deployment_modes: DeploymentMode[];
  access_tier: AccessTier;
  sensitive_data_policy: SensitiveDataPolicy;
  roles: ProviderRole[];
  connection_fields: ProviderFormField[];
}

export interface ProviderModel {
  id: string;
  provider_model_id: string;
  display_name: string;
  capabilities: ModelCapabilities;
  context_window: number | null;
  embedding_dimensions: number | null;
  pricing: Record<string, unknown>;
  last_validated_at: IsoDateTime | null;
  status: string;
}

export interface ProviderConnection {
  id: string;
  name: string;
  provider_type: string;
  deployment_mode: DeploymentMode;
  base_url: string | null;
  connection_settings: Record<string, string | number | boolean>;
  secret_hint: string | null;
  status: string;
  sensitive_data_policy: SensitiveDataPolicy;
  access_tier: AccessTier;
  last_validated_at: IsoDateTime | null;
  last_error_code: string | null;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface ProviderConnectionResponse {
  connection: ProviderConnection;
}

export interface ProviderModelsResponse {
  items: ProviderModel[];
}

export type ConfigurableProfileRole = "generation" | "embeddings" | "reranking";

export interface LocalDiscoveredModel {
  provider_type: string;
  provider_display_name: string;
  provider_model_id: string;
  display_name: string;
  capabilities: ModelCapabilities;
  context_window: number | null;
  embedding_dimensions: number | null;
  source: "runtime" | "catalog";
  installed: boolean | null;
}

export interface LocalProviderDiscoveryItem {
  provider_type: string;
  display_name: string;
  base_url: string | null;
  framework: "huggingface" | "vllm" | "ollama" | "infinity";
  source: "runtime" | "catalog";
  roles: ProviderRole[];
  status: "available" | "unavailable";
  error: string | null;
  models: LocalDiscoveredModel[];
}

export interface LocalProviderDiscoveryResponse {
  items: LocalProviderDiscoveryItem[];
}

export interface ModelProfileListResponse {
  items: ModelProfile[];
}

export interface EmbeddingIndex {
  id: string;
  version: number;
  provider: string;
  model: string;
  dimensions: number;
  status: "building" | "ready" | "active" | "retired" | "failed";
  configuration_hash: string;
  activated_at: IsoDateTime | null;
  retired_at: IsoDateTime | null;
  documents_total?: number | null;
  documents_completed?: number | null;
  chunks_expected?: number | null;
  chunks_embedded?: number | null;
  progress_percent?: number | null;
}

export interface EmbeddingIndexResponse {
  index: EmbeddingIndex;
}

export interface EmbeddingIndexListResponse {
  items: EmbeddingIndex[];
}

export interface ModelProfile {
  id: string;
  name: string;
  role: ProviderRole;
  provider_connection_id: string;
  provider_model_id: string;
  settings: Record<string, unknown>;
  is_enabled: boolean;
  embedding_dimensions?: number | null;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface ModelProfileResponse {
  profile: ModelProfile;
}

export interface RuntimeConfiguration {
  id: string;
  version: number;
  deployment_mode: DeploymentMode;
  generation_profile_id: string | null;
  embedding_profile_id: string | null;
  reranking_profile_id: string | null;
  safety_profile_id: string | null;
  context_leaves_private_environment: boolean;
  local_to_cloud_fallback_allowed: boolean;
  embedding_index_status: "ready" | "building" | "active" | "retired" | "failed" | null;
  activated_at: IsoDateTime | null;
  retired_at: IsoDateTime | null;
}

export interface RuntimeConfigurationValidation {
  valid: boolean;
  errors: string[];
  context_leaves_private_environment: boolean;
  embedding_index_status: RuntimeConfiguration["embedding_index_status"];
}

export interface RuntimeConfigurationResponse {
  configuration: RuntimeConfiguration | null;
}

export interface RuntimeConfigurationListResponse {
  items: RuntimeConfiguration[];
}

export interface ServiceStatus {
  ready: boolean;
  deployment_mode: DeploymentMode | null;
  context_leaves_private_environment: boolean;
  sensitive_data_policy: SensitiveDataPolicy | null;
}
