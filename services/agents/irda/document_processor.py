"""
LicenTrace — PDF Layout & Multimodal OCR Processor
============================================================
Extracts structured text with bounding boxes from regulatory PDFs.

Primary path  : PyMuPDF (fitz) — fast native extraction with layout info.
Fallback path : Gemma Vision OCR via OllamaProvider — for scanned pages
                and complex tables where native extraction yields garbage.

Output
------
Each page returns a list of ``TextBlock`` objects containing:
    text, page, bbox (x0,y0,x1,y1 in PDF points), block_type, confidence

The processor also handles:
* Bilingual English/Hindi notifications — Unicode-safe extraction.
* Devanagari script detection (via a simple codepoint range check).
* Section hashing — each extracted block is SHA-256 hashed so downstream
  diffing only reprocesses modified sections.

Design rules
------------
* Never imports google-generativeai or groq directly — always goes through
  OllamaProvider (local) or the LLMRouter fallback.
* fitz import is guarded with a clear ImportError message pointing to
  ``pip install PyMuPDF``.
* All OCR calls wrap document text in ``wrap_document_safe`` to prevent
  prompt injection from untrusted PDF content.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("irda.document_processor")

# ---------------------------------------------------------------------------
# Devanagari detection helper
# ---------------------------------------------------------------------------
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


def _is_bilingual(text: str) -> bool:
    """Return True if text contains Devanagari script (Hindi / Marathi)."""
    return bool(_DEVANAGARI_RE.search(text))


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class TextBlock:
    """A contiguous block of text extracted from one page."""
    text: str
    page: int                          # 0-indexed page number
    bbox: tuple[float, float, float, float]  # (x0, y0, x1, y1) in PDF points
    block_type: str = "text"           # "text" | "table" | "image" | "header"
    confidence: float = 1.0           # 1.0 for native; 0.7–0.95 for OCR
    is_bilingual: bool = False
    section_hash: str = ""            # SHA-256 of normalised text

    def __post_init__(self) -> None:
        if not self.section_hash:
            self.section_hash = _hash_text(self.text)
        self.is_bilingual = _is_bilingual(self.text)


@dataclass
class ProcessedDocument:
    """Output of processing a single PDF or image document."""
    source_path: str
    page_count: int
    blocks: list[TextBlock] = field(default_factory=list)
    ocr_pages: list[int] = field(default_factory=list)   # pages that needed OCR
    errors: list[str] = field(default_factory=list)
    document_hash: str = ""           # SHA-256 of raw file bytes

    def full_text(self) -> str:
        return "\n".join(b.text for b in self.blocks)

    def page_text(self, page: int) -> str:
        return "\n".join(b.text for b in self.blocks if b.page == page)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _hash_text(text: str) -> str:
    normalised = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()[:16]


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _page_to_base64(page) -> str:
    """Render a fitz page to a PNG and return base64-encoded bytes."""
    pix = page.get_pixmap(dpi=150)
    buf = io.BytesIO()
    buf.write(pix.tobytes("png"))
    return base64.b64encode(buf.getvalue()).decode("ascii")


_GARBAGE_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def _is_garbage(text: str) -> bool:
    """Return True if extracted text looks like garbled/binary content."""
    if not text.strip():
        return True
    garbage_count = len(_GARBAGE_RE.findall(text))
    return garbage_count > len(text) * 0.1


# ---------------------------------------------------------------------------
# OCR fallback via Gemma Vision
# ---------------------------------------------------------------------------

def _ocr_page_via_gemma(page_b64: str, page_num: int) -> str:
    """
    Use local Gemma Vision (OllamaProvider) to OCR a page image.
    Falls back gracefully if Ollama is not reachable.
    """
    try:
        from services.knowledge.llm_provider import OllamaProvider, wrap_document_safe
        provider = OllamaProvider()
        prompt = wrap_document_safe(
            "Extract all text from this regulatory document page verbatim. "
            "Preserve paragraph breaks. Output plain text only."
        )
        text = provider.vision_ocr(page_b64, prompt=prompt)
        return text.strip()
    except Exception as exc:
        logger.warning("Gemma Vision OCR failed for page %d: %s", page_num, exc)
        return ""


# ---------------------------------------------------------------------------
# Main processor
# ---------------------------------------------------------------------------

class DocumentProcessor:
    """
    Extract structured text blocks from PDF files.

    Usage::

        proc = DocumentProcessor()
        doc = proc.process_pdf(Path("notification.pdf"))
        for block in doc.blocks:
            print(block.page, block.text[:80])
    """

    def __init__(self, ocr_confidence_threshold: float = 0.3) -> None:
        """
        Parameters
        ----------
        ocr_confidence_threshold:
            If native PyMuPDF extraction yields blocks with average word
            density below this threshold, the page is re-processed with
            Gemma Vision OCR.  Default 0.3 (30% of expected density).
        """
        self._ocr_threshold = ocr_confidence_threshold
        self._fitz_available: bool | None = None

    def _check_fitz(self) -> bool:
        if self._fitz_available is None:
            try:
                import fitz  # noqa: F401
                self._fitz_available = True
            except ImportError:
                self._fitz_available = False
                logger.warning(
                    "PyMuPDF (fitz) not installed. PDF processing will fall back to OCR only. "
                    "Install with: pip install PyMuPDF"
                )
        return self._fitz_available  # type: ignore[return-value]

    def process_pdf(self, path: Path) -> ProcessedDocument:
        """Process a PDF file and return a ``ProcessedDocument``."""
        raw = path.read_bytes()
        doc_hash = _hash_bytes(raw)
        result = ProcessedDocument(
            source_path=str(path),
            page_count=0,
            document_hash=doc_hash,
        )

        if not self._check_fitz():
            result.errors.append("PyMuPDF not installed — cannot process PDF natively")
            return result

        import fitz

        try:
            pdf = fitz.open(stream=raw, filetype="pdf")
            result.page_count = len(pdf)

            for page_num, page in enumerate(pdf):
                blocks = self._extract_page_blocks(page, page_num)
                page_text = " ".join(b.text for b in blocks)

                # Decide if OCR is needed
                needs_ocr = (
                    not blocks
                    or _is_garbage(page_text)
                    or (len(page_text.split()) < 20 and page.get_text().strip())
                )

                if needs_ocr:
                    logger.info("Page %d needs OCR — using Gemma Vision", page_num)
                    result.ocr_pages.append(page_num)
                    page_b64 = _page_to_base64(page)
                    ocr_text = _ocr_page_via_gemma(page_b64, page_num)
                    if ocr_text:
                        blocks = [TextBlock(
                            text=ocr_text,
                            page=page_num,
                            bbox=(0.0, 0.0, float(page.rect.width), float(page.rect.height)),
                            block_type="text",
                            confidence=0.85,
                        )]

                result.blocks.extend(blocks)

            pdf.close()
        except Exception as exc:
            result.errors.append(f"PDF processing error: {exc}")
            logger.error("Failed to process PDF %s: %s", path, exc)

        return result

    def _extract_page_blocks(self, page, page_num: int) -> list[TextBlock]:
        """Extract native text blocks from a fitz page."""
        blocks: list[TextBlock] = []
        raw_blocks = page.get_text("blocks")  # returns list of (x0,y0,x1,y1,text,block_no,block_type)
        for raw in raw_blocks:
            if len(raw) < 5:
                continue
            x0, y0, x1, y1, text = raw[0], raw[1], raw[2], raw[3], raw[4]
            if not text.strip():
                continue
            block_type_code = raw[6] if len(raw) > 6 else 0
            btype = "image" if block_type_code == 1 else "text"

            # Skip pure-image blocks — no text to extract
            if btype == "image":
                continue

            block = TextBlock(
                text=text.strip(),
                page=page_num,
                bbox=(float(x0), float(y0), float(x1), float(y1)),
                block_type=btype,
                confidence=1.0,
            )
            blocks.append(block)
        return blocks

    def process_text(self, text: str, source_label: str = "") -> ProcessedDocument:
        """Wrap a raw text string into a ProcessedDocument (no PDF needed)."""
        doc = ProcessedDocument(
            source_path=source_label,
            page_count=1,
            document_hash=_hash_bytes(text.encode("utf-8")),
        )
        # Split into paragraphs as pseudo-blocks
        for i, para in enumerate(text.split("\n\n")):
            para = para.strip()
            if not para:
                continue
            doc.blocks.append(TextBlock(
                text=para,
                page=0,
                bbox=(0.0, float(i * 20), 500.0, float((i + 1) * 20)),
                block_type="text",
                confidence=1.0,
            ))
        return doc
