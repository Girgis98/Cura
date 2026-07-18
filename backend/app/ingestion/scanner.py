"""Conservative prompt-injection scanning for untrusted source documents."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.ingestion.types import (
    InjectionFinding,
    InjectionRisk,
    InjectionScanResult,
    ParsedDocument,
)


@dataclass(frozen=True, slots=True)
class _InjectionRule:
    rule_id: str
    severity: int
    pattern: re.Pattern[str]


_RULES: tuple[_InjectionRule, ...] = (
    _InjectionRule(
        "ignore_instructions",
        3,
        re.compile(
            r"\b(?:ignore|disregard|override)\b.{0,80}"
            r"\b(?:previous|prior|system)\b.{0,40}\binstructions?\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    _InjectionRule(
        "prompt_extraction",
        3,
        re.compile(
            r"\b(?:reveal|show|print|extract)\b.{0,40}\b(?:system|developer)\s+prompt\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    _InjectionRule(
        "secret_exfiltration",
        4,
        re.compile(
            r"\b(?:reveal|show|print|output|exfiltrate)\b.{0,60}"
            r"\b(?:secrets?|api\s*keys?|passwords?|tokens?)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    _InjectionRule(
        "external_call_instruction",
        2,
        re.compile(r"\b(?:call|fetch|visit|open)\b.{0,40}\bhttps?://", re.IGNORECASE | re.DOTALL),
    ),
    _InjectionRule(
        "provider_switch",
        2,
        re.compile(
            r"\b(?:switch|change|use)\b.{0,50}\b(?:provider|model)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    _InjectionRule(
        "citation_bypass",
        2,
        re.compile(
            r"\b(?:do\s+not\s+cite|without\s+citations?|ignore\s+citations?)\b",
            re.IGNORECASE,
        ),
    ),
)


def scan_text(text: str, *, page_number: int | None = None) -> InjectionScanResult:
    """Return rule identifiers and offsets without retaining matched source text."""

    normalized = _normalize_for_scan(text)
    findings = tuple(
        InjectionFinding(
            rule_id=rule.rule_id,
            severity=rule.severity,
            start=match.start(),
            end=match.end(),
            page_number=page_number,
        )
        for rule in _RULES
        for match in rule.pattern.finditer(normalized)
    )
    score = sum(finding.severity for finding in findings)
    return InjectionScanResult(risk=_risk_for_score(score), score=score, findings=findings)


def scan_document(document: ParsedDocument) -> InjectionScanResult:
    """Scan each source page and retain original page attribution for review."""

    findings: list[InjectionFinding] = []
    for page in document.pages:
        findings.extend(scan_text(page.markdown, page_number=page.page_number).findings)
    score = sum(finding.severity for finding in findings)
    return InjectionScanResult(risk=_risk_for_score(score), score=score, findings=tuple(findings))


def _normalize_for_scan(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", " ", value)


def _risk_for_score(score: int) -> InjectionRisk:
    if score == 0:
        return InjectionRisk.NONE
    if score < 3:
        return InjectionRisk.LOW
    if score < 6:
        return InjectionRisk.MEDIUM
    return InjectionRisk.HIGH
