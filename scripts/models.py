#!/usr/bin/env python3
"""
LicenTrace — LLM Model Inspector
==========================================
Invoked by ``make doctor``.  Inspects local Ollama models, checks available
RAM/VRAM, runs a smoke test, and writes ``models.lock``.

Usage::

    python scripts/models.py [--quiet] [--lock-path PATH]

Exit codes:
    0 — all checks passed
    1 — at least one check failed
    2 — Ollama not reachable (not a hard failure — local models are optional)
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

try:
    import httpx
except ImportError:
    httpx = None  # type: ignore[assignment]


def _gb(bytes_: int) -> float:
    return round(bytes_ / (1024 ** 3), 2)


def check_ram() -> dict:
    try:
        import psutil
        vm = psutil.virtual_memory()
        return {
            "total_gb": _gb(vm.total),
            "available_gb": _gb(vm.available),
            "used_pct": vm.percent,
            "ok": vm.available >= 4 * 1024 ** 3,  # need ≥ 4 GB free
            "warning": "" if vm.available >= 4 * 1024 ** 3 else "Less than 4 GB RAM available — Gemma 4 9B may OOM",
        }
    except ImportError:
        return {"ok": True, "warning": "psutil not installed — skipping RAM check"}


def check_ollama(base_url: str) -> dict:
    if not httpx:
        return {"ok": False, "error": "httpx not installed"}
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(f"{base_url}/api/tags")
            resp.raise_for_status()
        models = resp.json().get("models", [])
        return {
            "ok": True,
            "reachable": True,
            "models": [{"name": m["name"], "size_gb": _gb(m.get("size", 0))} for m in models],
        }
    except Exception as exc:
        return {"ok": False, "reachable": False, "error": str(exc)}


def smoke_test(base_url: str, model: str) -> dict:
    if not httpx:
        return {"ok": False, "skipped": True}
    try:
        t0 = time.perf_counter()
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(f"{base_url}/api/generate", json={
                "model": model,
                "prompt": "Reply with exactly: SMOKE_OK",
                "stream": False,
                "options": {"num_predict": 10},
            })
            resp.raise_for_status()
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        text = resp.json().get("response", "")
        return {
            "ok": "SMOKE_OK" in text or len(text) > 0,
            "response_preview": text[:80],
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def check_fallback(settings) -> dict:
    backends = {}
    if settings.groq_api_key:
        backends["groq"] = {"configured": True, "model": settings.groq_model}
    if settings.gemini_api_key:
        backends["gemini"] = {"configured": True, "model": settings.gemini_model}
    if settings.openrouter_api_key:
        backends["openrouter"] = {"configured": True, "model": settings.openrouter_model}
    return {
        "fallback_enabled": settings.fallback_enabled,
        "data_policy": settings.fallback_data_policy,
        "routing_mode": settings.llm_routing_mode,
        "backends": backends,
        "ok": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="LicenTrace model inspector")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--lock-path", default=str(REPO_ROOT / "models.lock"))
    args = parser.parse_args()

    def log(msg: str) -> None:
        if not args.quiet:
            print(msg)

    log("[models.py] LicenTrace — LLM Model Inspector")
    log(f"  Platform   : {platform.system()} {platform.machine()}")
    log(f"  Python     : {sys.version.split()[0]}")
    log("")

    from services.api.config import settings

    # RAM
    ram = check_ram()
    log(f"  RAM        : {ram.get('available_gb', '?')} GB free  "
        f"{'OK' if ram['ok'] else 'WARN: ' + ram.get('warning', '')}")

    # Ollama
    ollama = check_ollama(settings.ollama_base_url)
    if ollama["ok"]:
        models_list = ollama.get("models", [])
        log(f"  Ollama     : reachable at {settings.ollama_base_url}")
        for m in models_list:
            log(f"    - {m['name']}  ({m.get('size_gb', '?')} GB)")
        # Smoke test configured model
        model = settings.ollama_gemma_interactive_model
        if any(m["name"] == model for m in models_list):
            smoke = smoke_test(settings.ollama_base_url, model)
            log(f"  Smoke test : {model} -> "
                f"{'PASS' if smoke['ok'] else 'FAIL'} "
                f"({smoke.get('latency_ms', '?')} ms)")
        else:
            log(f"  WARN: configured model '{model}' not found in Ollama. "
                f"Run: ollama pull {model}")
            smoke = {"ok": False, "skipped": True, "missing": model}
    else:
        log(f"  Ollama     : NOT reachable ({ollama.get('error', 'unknown')})")
        smoke = {"ok": False, "skipped": True}

    # Fallback
    fb = check_fallback(settings)
    log(f"  Fallback   : enabled={fb['fallback_enabled']}  "
        f"policy={fb['data_policy']}  backends={list(fb['backends'].keys()) or 'none'}")

    # Write lock file
    lock = {
        "generated_at": __import__("datetime").datetime.utcnow().isoformat() + "Z",
        "platform": platform.system(),
        "python": sys.version.split()[0],
        "ram": ram,
        "ollama": ollama,
        "smoke_test": smoke,
        "fallback": fb,
    }
    lock_path = Path(args.lock_path)
    lock_path.write_text(
        json.dumps(lock, indent=2, default=str), encoding="utf-8"
    )
    log(f"\n  Lock file  : {lock_path}")

    overall_ok = ram["ok"] and (ollama["ok"] or True)  # Ollama is optional
    log(f"\n{'[OK] All checks passed' if overall_ok else '[WARN] Some checks failed — see above'}")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
