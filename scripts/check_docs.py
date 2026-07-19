#!/usr/bin/env python3
"""Verify that Cura's versioned documentation is present and internally linked."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MARKDOWN_LINK = re.compile(r"!?\[[^]]*]\(([^)]+)\)")
REQUIRED_FILES = (
    Path("README.md"),
    Path("LICENSE"),
    Path("backend/README.md"),
    Path("frontend/design/README.md"),
    Path("docs/api.md"),
    Path("docs/architecture.md"),
    Path("docs/assessment-traceability.md"),
    Path("docs/conversation-memory.md"),
    Path("docs/DEPLOYMENT.md"),
    Path("docs/DEMO_GUIDE.md"),
    Path("docs/evaluation.md"),
    Path("docs/handoff.md"),
    Path("docs/observability.md"),
    Path("docs/provider-design.md"),
    Path("docs/rag-design.md"),
    Path("docs/security.md"),
    Path("docs/TECHNICAL_OVERVIEW.md"),
    Path("docs/TEST_REPORT.md"),
    Path("docs/test-coverage-matrix.md"),
    Path("docs/workflow-audit.md"),
    Path("docs/user-workflows.md"),
)


def documentation_files() -> list[Path]:
    files = set(REQUIRED_FILES)
    for directory in (Path("docs"), Path("evaluation/knowledge_base")):
        source = ROOT / directory
        if source.exists():
            files.update(path.relative_to(ROOT) for path in source.rglob("*.md"))
    return sorted(files)


def is_ignored(path: Path) -> bool:
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "--quiet", str(path)],
        cwd=ROOT,
        check=False,
    )
    if result.returncode not in {0, 1}:
        raise RuntimeError(f"git check-ignore failed for {path}")
    return result.returncode == 0


def linked_local_path(source: Path, destination: str) -> Path | None:
    target = destination.strip().split(maxsplit=1)[0]
    target = target.split("#", maxsplit=1)[0]
    if not target or target.startswith(("https://", "http://", "mailto:", "tel:")):
        return None
    candidate = (source.parent / target).resolve()
    try:
        candidate.relative_to(ROOT)
    except ValueError:
        return None
    return candidate


def main() -> int:
    errors: list[str] = []
    for relative_path in documentation_files():
        path = ROOT / relative_path
        if not path.is_file():
            errors.append(f"Missing required documentation: {relative_path}")
            continue
        if is_ignored(relative_path):
            errors.append(f"Documentation must not be Git-ignored: {relative_path}")
        for destination in MARKDOWN_LINK.findall(path.read_text(encoding="utf-8")):
            linked_path = linked_local_path(path, destination)
            if linked_path is not None and not linked_path.exists():
                errors.append(
                    f"Broken relative documentation link in {relative_path}: {destination}"
                )

    if errors:
        print("Documentation check failed:", file=sys.stderr)
        print("\n".join(f"- {error}" for error in errors), file=sys.stderr)
        return 1

    print(f"Documentation check passed ({len(documentation_files())} Markdown source files).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
