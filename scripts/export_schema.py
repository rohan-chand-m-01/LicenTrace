#!/usr/bin/env python3
"""
LicenTrace — Export Rule Pack JSON Schema
==================================================
Generates a Draft 2020-12 JSON Schema for the ``RulePack`` and ``Rule``
Pydantic v2 models and writes it to ``docs/schema/rulepack.schema.json``.

Usage::

    python scripts/export_schema.py

The generated file is committed to the repository so downstream tooling
(form validators, IDE plugins, CI schema-lint) can consume it without
needing a Python runtime.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Ensure repo root is on the path regardless of CWD
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from services.knowledge.rulepack_schema import Rule, RulePack  # noqa: E402

OUTPUT_DIR = REPO_ROOT / "docs" / "schema"
OUTPUT_FILE = OUTPUT_DIR / "rulepack.schema.json"


def build_combined_schema() -> dict:
    """
    Build a single JSON Schema document that contains both the ``RulePack``
    root schema and the ``Rule`` schema as a ``$defs`` entry.

    Pydantic v2 ``model_json_schema`` already emits Draft 2020-12-compatible
    output.  We merge the two schemas and add the required ``$schema`` header.
    """
    rulepack_schema = RulePack.model_json_schema(mode="serialization")
    rule_schema = Rule.model_json_schema(mode="serialization")

    # Merge $defs so all sub-models are in one document
    combined_defs = {}
    combined_defs.update(rulepack_schema.pop("$defs", {}))
    combined_defs.update(rule_schema.pop("$defs", {}))
    # Add Rule itself as a top-level $def
    combined_defs["Rule"] = rule_schema

    rulepack_schema["$defs"] = combined_defs
    rulepack_schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    rulepack_schema["title"] = "LicenTrace RulePack"
    rulepack_schema["description"] = (
        "Immutable, content-addressed Rule Pack artifact for LicenTrace. "
        "All Indian compliance rules (GST, TDS, PF, ESIC, PT, Labour) are expressed "
        "as RulePack documents conforming to this schema."
    )
    return rulepack_schema


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    schema = build_combined_schema()
    with OUTPUT_FILE.open("w", encoding="utf-8") as fh:
        json.dump(schema, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"[OK] Schema written to {OUTPUT_FILE.relative_to(REPO_ROOT)}")
    print(f"     RulePack properties : {len(schema.get('properties', {}))}")
    defs_count = len(schema.get("$defs", {}))
    print(f"     $defs (sub-models)  : {defs_count}")


if __name__ == "__main__":
    main()
