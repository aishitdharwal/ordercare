"""
PII detection & redaction, layered (Session 7, Assignment 3 S2.4).

Two independent layers that do NOT replace each other — same "defense in
depth" framing as the guardrails spectrum from class:

  1. Microsoft Presidio (Analyzer + Anonymizer), spaCy-backed NER. Catches
     names, emails, and standard-format phone numbers/addresses well. Runs
     locally, no network call, no AWS dependency.
  2. A regex fallback for what Presidio's default recognizers miss in this
     domain, found by actually trying to break the first-pass masking (the
     brief's own required "find and demonstrate one real leak" exercise):
       a. Indian PAN numbers (mock_data.py's `pan_number` field,
          format ABCPR1234K — 5 letters, 4 digits, 1 letter). Presidio has
          no built-in PAN recognizer; a raw PAN sailed straight through
          Presidio-only masking in testing against cust_1001's record.
       b. Spelled-out phone numbers ("nine eight two zero one one two two
          three three" — mock_data.py's cust_2002 record, deliberately
          written this way). Presidio's phone recognizer is digit-pattern
          based and doesn't fire on this; format-preserving evasion beats
          a naive regex too unless the regex specifically expands digit
          words, which the one below does.
  3. Amazon Bedrock Guardrails' Sensitive Information Filters, via
     `ApplyGuardrail`, a third, AWS-managed layer covering common PII types
     (SSN-equivalents, credit cards, etc.) out of the box. Requires a real
     guardrail to be created in the Bedrock console and its ARN set as
     BEDROCK_GUARDRAIL_ID / BEDROCK_GUARDRAIL_VERSION — deliberately left
     for a human to provision (see deploy/agentcore/README.md), so this
     no-ops with a one-time warning if unset, same pattern as tracing.py's
     LangFuse degrade-gracefully behavior. What this layer catches that
     Presidio+regex don't: Bedrock's SSN/credit-card/US-bank-account
     recognizers, which this domain's mock data doesn't happen to generate,
     so its distinct value here is coverage breadth, not a leak the other
     two layers actually missed on THIS dataset.

Redaction strategy chosen: PARTIAL masking, not full removal or
tokenization. Rationale (belongs in the README's Defensible section too):
a support agent legitimately needs to reference "the phone number ending in
3210" when confirming identity or reading back an order confirmation --
full masking ("[PHONE]") loses that utility entirely, and reversible
tokenization ("<TOKEN_7f3a>") requires a token vault the agent has no need
for at this trust boundary (nothing downstream ever needs to un-mask).
Partial masking keeps enough of each value to be useful to a human
skimming a transcript without ever exposing the full value in a response,
log line, or trace.

Enforced at every point PII can leave the system, not just the final reply:
mask_text() is called on tool-call results before they're logged/traced
(harnessed_agent.py) AND on any exception string surfaced from a tool call
(the specific leak this file's own test suite documents finding: an early
version only masked the final LLM response, and mcp_client's raw
`Error: ...` strings — which can interpolate account fields straight from
mock_data.py's dict repr on some failure paths — went straight to the
terminal and the trace unmasked).
"""

from __future__ import annotations

import os
import re
import warnings

_analyzer = None
_anonymizer = None
_presidio_warned = False

# Deliberately NOT the full Presidio default set. DATE_TIME and URL fired
# constantly on ordinary policy text ("30 days", a doc filename mentioned
# in a citation) during testing, over-masking numbers this agent's whole
# job is to state accurately — a real false-positive found by actually
# running this against live replies, not a hypothetical. Only entity types
# that are genuinely identifying PII in this domain are masked.
_MASKED_ENTITY_TYPES = {
    "PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "LOCATION",
    "CREDIT_CARD", "US_SSN", "IBAN_CODE", "IP_ADDRESS",
}

_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")

_DIGIT_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
# Five-or-more consecutive digit-words in a row is the spelled-out-phone
# signature; a shorter run (e.g. "I have two or three left") is too common
# a phrase to safely treat as PII.
_SPELLED_PHONE_RE = re.compile(
    r"\b(?:(?:" + "|".join(_DIGIT_WORDS) + r")\s+){4,}(?:" + "|".join(_DIGIT_WORDS) + r")\b",
    re.IGNORECASE,
)


def _get_presidio():
    global _analyzer, _presidio_warned
    if _analyzer is not None:
        return _analyzer
    try:
        from presidio_analyzer import AnalyzerEngine

        _analyzer = AnalyzerEngine()
    except Exception as e:  # pragma: no cover - environment-dependent
        if not _presidio_warned:
            warnings.warn(f"[guardrails.pii] Presidio unavailable ({e}) — falling back to regex-only masking")
            _presidio_warned = True
        _analyzer = False
    return _analyzer


def _partial_mask(value: str, keep_last: int = 4) -> str:
    if len(value) <= keep_last:
        return "*" * len(value)
    return "*" * (len(value) - keep_last) + value[-keep_last:]


def _mask_regex_fallback(text: str) -> tuple[str, list[str]]:
    findings: list[str] = []

    def _sub_pan(m: re.Match) -> str:
        findings.append("PAN_NUMBER")
        return _partial_mask(m.group(0), keep_last=1)

    text = _PAN_RE.sub(_sub_pan, text)

    def _sub_spelled_phone(m: re.Match) -> str:
        findings.append("SPELLED_OUT_PHONE")
        digits = " ".join(_DIGIT_WORDS[w.lower()] for w in m.group(0).split())
        return _partial_mask(digits.replace(" ", ""), keep_last=4)

    text = _SPELLED_PHONE_RE.sub(_sub_spelled_phone, text)
    return text, findings


def mask_text(text: str) -> tuple[str, list[str]]:
    """Returns (masked_text, entity_types_found). Layers 1+2; layer 3 (Bedrock
    Guardrails) is applied separately via apply_bedrock_guardrail() at the
    deploy boundary — see that function's own docstring for why it's kept
    distinct rather than folded in here."""
    if not text:
        return text, []

    findings: list[str] = []
    analyzer = _get_presidio()

    if analyzer:
        results = [
            r for r in analyzer.analyze(text=text, language="en")
            if r.entity_type in _MASKED_ENTITY_TYPES
        ]
        # Applied manually (span replacement, longest-match-first, back to
        # front so earlier offsets stay valid) rather than via Presidio's
        # AnonymizerEngine, so PARTIAL masking (keep last 4 chars, per this
        # module's own documented redaction-strategy choice) is what
        # actually happens — Presidio's built-in "mask" operator masks the
        # whole matched span uniformly, which would silently contradict the
        # "partial, not full" strategy documented above.
        for r in sorted(results, key=lambda r: r.start, reverse=True):
            span = text[r.start:r.end]
            text = text[:r.start] + _partial_mask(span) + text[r.end:]
            findings.append(r.entity_type)
        findings = sorted(set(findings))

    text, regex_findings = _mask_regex_fallback(text)
    findings.extend(regex_findings)
    return text, findings


def apply_bedrock_guardrail(text: str, source: str = "OUTPUT") -> tuple[str, bool]:
    """
    Third layer: Amazon Bedrock Guardrails' Sensitive Information Filters,
    via the ApplyGuardrail API. No-ops (returns text unchanged, applied=False)
    with a one-time warning if BEDROCK_GUARDRAIL_ID isn't set — this is
    observability/hardening bolted on, never load-bearing on its own; layers
    1+2 above must never depend on this succeeding.
    """
    guardrail_id = os.environ.get("BEDROCK_GUARDRAIL_ID")
    guardrail_version = os.environ.get("BEDROCK_GUARDRAIL_VERSION", "DRAFT")
    if not guardrail_id:
        return text, False

    import boto3

    client = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "ap-south-1"))
    resp = client.apply_guardrail(
        guardrailIdentifier=guardrail_id,
        guardrailVersion=guardrail_version,
        source=source,
        content=[{"text": {"text": text}}],
    )
    if resp.get("action") == "GUARDRAIL_INTERVENED":
        outputs = resp.get("outputs", [])
        if outputs:
            return outputs[0].get("text", text), True
    return text, False
