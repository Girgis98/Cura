#!/usr/bin/env bash
# Run Sentrux against a disposable, source-only Git snapshot.
#
# Sentrux v0.5.7 intentionally uses `git ls-files` in a Git checkout. During
# development that omits newly created, unstaged maintained source files. This
# wrapper copies tracked files plus non-ignored working-tree files into a
# temporary Git repository, so the analysis has the same Git-backed discovery
# behavior without changing the caller's index or staging area.

set -euo pipefail

if ! command -v sentrux >/dev/null; then
    echo "Sentrux is required; install the pinned project analysis tool before running this target." >&2
    exit 1
fi

repository_root="$(git rev-parse --show-toplevel)"
cd "$repository_root"

snapshot="$(mktemp -d "${TMPDIR:-/tmp}/cura-sentrux-source.XXXXXX")"
cleanup() {
    rm -rf -- "$snapshot"
}
trap cleanup EXIT

while IFS= read -r -d '' relative_path; do
    # A tracked path can be removed in the working tree before the next commit.
    # Skip it so the snapshot reflects the candidate source tree rather than
    # failing while copying an intentionally deleted module.
    if [[ ! -e "$relative_path" && ! -L "$relative_path" ]]; then
        continue
    fi
    destination="$snapshot/$relative_path"
    mkdir -p "$(dirname "$destination")"
    cp -a -- "$relative_path" "$destination"
done < <(git ls-files -co --exclude-standard -z)

git -C "$snapshot" init --quiet
git -C "$snapshot" add --all

echo "Sentrux source snapshot: $(git -C "$snapshot" ls-files | wc -l | tr -d ' ') files"
(
    cd "$snapshot"
    sentrux check .
)
