#!/usr/bin/env sh

# Remove containers from profiles that were disabled in .env. Docker Compose
# does not treat a service with an inactive profile as an orphan, so
# --remove-orphans alone can leave a previously started GPU model resident.

set -eu

ENV_FILE=${1:-.env}

if [ ! -f "$ENV_FILE" ]; then
    echo "Missing $ENV_FILE" >&2
    exit 1
fi

profiles=$(awk -F= '
    /^COMPOSE_PROFILES=/ {
        value = substr($0, index($0, "=") + 1)
        gsub(/[[:space:]]/, "", value)
        gsub(/^\"|\"$/, "", value)
        gsub(/^\x27|\x27$/, "", value)
        print value
        exit
    }
' "$ENV_FILE")

has_profile() {
    case ",$profiles," in
        *,"$1",*) return 0 ;;
        *) return 1 ;;
    esac
}

remove_if_disabled() {
    profile=$1
    shift
    if ! has_profile "$profile"; then
        docker compose --env-file "$ENV_FILE" --profile "$profile" rm --stop --force "$@" >/dev/null 2>&1 || true
    fi
}

remove_if_disabled ollama ollama ollama-model-init
remove_if_disabled local-embeddings infinity
remove_if_disabled local-vllm vllm-chat vllm-embeddings vllm-reranker
