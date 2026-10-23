"""
LicenTrace — Verbatim Citation Verifier
=================================================
Every extracted regulatory claim, rate, or threshold MUST carry a
``quote_span`` (verbatim phrase from the source) and a ``page`` number.
This module verifies those citations against the actual source text.

Verification algorithm
----------------------
1. Normalise both the source text and the quote span (collapse whitespace,
   lowercase, strip punctuation differences).
2. Try exact substring match first (fast path).
3. If no exact match, slide a window of the same length across the source
   and compute character-level Jaccard similarity.  Accept if >= threshold
   (default 0.90).
4. Any claim that fails verification is set to ``VerificationStatus.REJECTED``
   and flagged for HITL review.

Design rules
------------
* Pure Python — no LLM calls, no network.
* O(n * m) worst case but source pages are typically < 10 KB so it is fast.
* Used by the ingest pipeline before any Rule Pack entry is written.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ---------------------------------------------------------------------------
# Status enum
# ---------------------------------------------------------------------------

class VerificationStatus(str, Enum):
    VERIFIED = "verified"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    REJECTED = "rejected"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class CitationClaim:
    """A single claim extracted from a regulatory document."""
    claim_id: str
    quote_span: str           # verbatim phrase from source
    page: int                 # 0-indexed page number in source doc
    claim_text: str = ""      # the machine-extracted threshold / rate / date
    source_ref: str = ""      # e.g. "Section 47, CGST Act 2017"


@dataclass
class VerificationResult:
    """Result of verifying one citation claim."""
    claim_id: str
    status: VerificationStatus
    similarity: float           # 0.0 – 1.0
    matched_span: str = ""      # the actual substring found in source
    rejection_reason: str = ""
    needs_hitl: bool = False


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------

def _normalise(text: str) -> str:
    """Lowercase, NFC-normalise, collapse whitespace, strip punctuation."""
    text = unicodedata.normalize("NFC", text.lower())
    text = re.sub(r"['''\"""„‟]", "'", text)          # smart quotes → straight
    text = re.sub(r"\s+", " ", text)                    # collapse whitespace
    text = re.sub(r"[^\w\s'%-]", " ", text)             # strip most punctuation
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _char_set_similarity(a: str, b: str) -> float:
    """
    Character-level Jaccard similarity between two strings.
    Fast proxy for fuzzy matching on short spans.
    """
    if not a or not b:
        return 0.0
    set_a = set(a)
    set_b = set(b)
    inter = len(set_a & set_b)
    union = len(set_a | set_b)
    return inter / union if union else 0.0


def _ngram_similarity(a: str, b: str, n: int = 3) -> float:
    """
    Character n-gram Jaccard similarity.
    Better than char set for word-order sensitivity.
    """
    def ngrams(s: str, n: int) -> set[str]:
        return {s[i: i + n] for i in range(len(s) - n + 1)}

    ng_a = ngrams(a, n)
    ng_b = ngrams(b, n)
    if not ng_a or not ng_b:
        return _char_set_similarity(a, b)
    inter = len(ng_a & ng_b)
    union = len(ng_a | ng_b)
    return inter / union if union else 0.0


# ---------------------------------------------------------------------------
# Core verifier
# ---------------------------------------------------------------------------

class CitationVerifier:
    """
    Verifies that a ``quote_span`` actually exists (or near-exists) in the
    source document text.

    Usage::

        verifier = CitationVerifier(similarity_threshold=0.90)
        result = verifier.verify_citation(
            source_text=full_page_text,
            page=3,
            quote_span="the maximum late fee shall not exceed five thousand rupees",
        )
        assert result.status == VerificationStatus.VERIFIED
    """

    def __init__(
        self,
        similarity_threshold: float = 0.90,
        min_quote_length: int = 10,
    ) -> None:
        self._threshold = similarity_threshold
        self._min_quote_len = min_quote_length

    def verify_citation(
        self,
        source_text: str,
        page: int,
        quote_span: str,
        claim_id: str = "claim",
    ) -> VerificationResult:
        """
        Verify a single citation claim.

        Parameters
        ----------
        source_text:
            The full text of the source page (or document).
        page:
            Page number where the quote is claimed to appear (informational).
        quote_span:
            The verbatim phrase that should be present in source_text.
        claim_id:
            Optional identifier for the claim (used in rejection messages).
        """
        if not quote_span or not quote_span.strip():
            return VerificationResult(
                claim_id=claim_id,
                status=VerificationStatus.REJECTED,
                similarity=0.0,
                rejection_reason="quote_span is empty",
                needs_hitl=True,
            )

        if len(quote_span.strip()) < self._min_quote_len:
            return VerificationResult(
                claim_id=claim_id,
                status=VerificationStatus.NEEDS_HUMAN_REVIEW,
                similarity=0.0,
                rejection_reason=f"quote_span too short (< {self._min_quote_len} chars) to verify",
                needs_hitl=True,
            )

        norm_source = _normalise(source_text)
        norm_quote = _normalise(quote_span)

        # --- Fast path: exact substring ---
        if norm_quote in norm_source:
            return VerificationResult(
                claim_id=claim_id,
                status=VerificationStatus.VERIFIED,
                similarity=1.0,
                matched_span=quote_span,
            )

        # --- Sliding window n-gram similarity ---
        best_sim, best_window = self._sliding_window_search(
            norm_source, norm_quote
        )

        if best_sim >= self._threshold:
            return VerificationResult(
                claim_id=claim_id,
                status=VerificationStatus.VERIFIED,
                similarity=round(best_sim, 4),
                matched_span=best_window,
            )

        # --- Below threshold: reject with HITL flag ---
        if best_sim >= 0.70:
            return VerificationResult(
                claim_id=claim_id,
                status=VerificationStatus.NEEDS_HUMAN_REVIEW,
                similarity=round(best_sim, 4),
                matched_span=best_window,
                rejection_reason=(
                    f"Similarity {best_sim:.2%} is below verification threshold "
                    f"{self._threshold:.0%} — human review required"
                ),
                needs_hitl=True,
            )

        return VerificationResult(
            claim_id=claim_id,
            status=VerificationStatus.REJECTED,
            similarity=round(best_sim, 4),
            rejection_reason=(
                f"Quote span not found in source (best similarity: {best_sim:.2%}). "
                "Possible hallucination — claim rejected."
            ),
            needs_hitl=True,
        )

    def verify_batch(
        self,
        source_text: str,
        claims: list[CitationClaim],
    ) -> list[VerificationResult]:
        """Verify multiple claims against the same source text."""
        return [
            self.verify_citation(
                source_text=source_text,
                page=c.page,
                quote_span=c.quote_span,
                claim_id=c.claim_id,
            )
            for c in claims
        ]

    def filter_verified(
        self,
        results: list[VerificationResult],
    ) -> tuple[list[VerificationResult], list[VerificationResult]]:
        """
        Split results into (verified, rejected_or_review).
        Returns (passed, failed).
        """
        passed = [r for r in results if r.status == VerificationStatus.VERIFIED]
        failed = [r for r in results if r.status != VerificationStatus.VERIFIED]
        return passed, failed

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _sliding_window_search(
        self, source: str, query: str
    ) -> tuple[float, str]:
        """
        Slide a window of len(query) ± 20% across source and return
        (best_similarity, best_window_text).
        """
        q_len = len(query)
        if q_len == 0 or len(source) < q_len:
            return _ngram_similarity(source, query), source[:q_len]

        step = max(1, q_len // 4)   # coarse step for speed
        best_sim = 0.0
        best_win = ""

        for start in range(0, len(source) - q_len + 1, step):
            window = source[start: start + q_len]
            sim = _ngram_similarity(window, query)
            if sim > best_sim:
                best_sim = sim
                best_win = window
                if best_sim >= 1.0:
                    break

        # Fine-grained search around the best position
        if best_win:
            best_start = source.find(best_win)
            fine_start = max(0, best_start - step)
            fine_end = min(len(source) - q_len, best_start + step)
            for start in range(fine_start, fine_end + 1):
                window = source[start: start + q_len]
                sim = _ngram_similarity(window, query)
                if sim > best_sim:
                    best_sim = sim
                    best_win = window

        return best_sim, best_win
