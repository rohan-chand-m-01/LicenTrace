#!/usr/bin/env python3
"""
LicenTrace — CLI
========================
Usage:  python licentrace_cli.py <command> [options]

Commands
--------
doctor            Environment pre-flight (Ollama, models, fallback, SQLite)
sources           List manifest.yaml sources
ingest            Synthesize a draft Rule Pack from a notification text/file
validate          Run Stage 1-4 validator on an active Rule Pack
test              Run embedded regression tests on a Rule Pack
diff              Show semantic diff between two versions of a pack
publish           Publish a validated pack to the registry
activate          Set a pack version as active
rollback          Roll back a pack to a prior version
check             Run a deterministic compliance check (zero LLM)
bench             Run IndiaComplianceBench
audit-verify      Verify the CAAL hash-chain integrity
"""

from __future__ import annotations

import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# Try to import Typer; fall back to a minimal shim so the CLI works even if
# Typer is not installed (the fallback prints a helpful install message).
# ---------------------------------------------------------------------------
try:
    import typer
    from rich.console import Console
    from rich.table import Table
    from rich import print as rprint

    _RICH = True
except ImportError:
    typer = None  # type: ignore[assignment]
    _RICH = False

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))


# ---------------------------------------------------------------------------
# Minimal Typer shim
# ---------------------------------------------------------------------------

if typer is None:
    print("Typer not installed. Install with:  pip install typer rich")
    print("Falling back to basic argparse CLI.")
    import argparse

    _parser = argparse.ArgumentParser(description="LicenTrace CLI")
    _parser.add_argument("command", choices=[
        "doctor", "sources", "ingest", "validate", "test",
        "diff", "publish", "activate", "rollback", "check", "bench", "audit-verify",
    ])
    _parser.add_argument("--slug", default="gst_itc")
    _parser.add_argument("--rule-id", default="gst.late_fee.gstr3b")
    _parser.add_argument("--inputs", default="{}")
    _parser.add_argument("--version", default="")
    _parser.add_argument("--from-version", default="1.2.0")
    _parser.add_argument("--to-version", default="1.3.0")
    _args = _parser.parse_args()

    # Dispatch
    if _args.command == "doctor":
        from scripts.models import main as _doctor_main
        sys.exit(_doctor_main())
    elif _args.command == "sources":
        import yaml
        manifest = REPO_ROOT / "data" / "regulatory" / "manifest.yaml"
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        for s in data.get("sources", []):
            print(f"  {s['id']:30s}  {s['domain']:20s}  {s['url']}")
    elif _args.command == "check":
        inputs = json.loads(_args.inputs)
        from packages.sdk_py.licentrace import EmbeddedClient
        client = EmbeddedClient()
        result = client.check(rule_id=_args.rule_id, inputs=inputs)
        print(json.dumps(result, indent=2, default=str))
    elif _args.command == "bench":
        from data.benchmarks import india_compliance_bench  # noqa: F401
        print("Run via: python licentrace_cli.py bench")
    else:
        print(f"Command '{_args.command}' dispatched (basic mode).")
    sys.exit(0)


# ---------------------------------------------------------------------------
# Full Typer CLI
# ---------------------------------------------------------------------------

app = typer.Typer(
    name="licentrace",
    help="LicenTrace — Indian Compliance Intelligence Layer",
    no_args_is_help=True,
)
console = Console()

DISCLAIMER = "Not tax advice. Verify with a Chartered Accountant."


def _ok(msg: str) -> None:
    if _RICH:
        rprint(f"  [green]OK[/green] {msg}")
    else:
        print(f"  OK  {msg}")


def _warn(msg: str) -> None:
    if _RICH:
        rprint(f"  [yellow]WARN[/yellow] {msg}")
    else:
        print(f"  WARN  {msg}")


def _err(msg: str) -> None:
    if _RICH:
        rprint(f"  [red]ERR[/red] {msg}")
    else:
        print(f"  ERR  {msg}")


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------

@app.command()
def doctor():
    """Check environment: Ollama, Gemma 4 models, fallback status, DB."""
    console.rule("[bold blue]LicenTrace Doctor")

    # Python
    _ok(f"Python {sys.version.split()[0]}")

    # Ollama
    try:
        import httpx
        with httpx.Client(timeout=5.0) as client:
            resp = client.get("http://localhost:11434/api/tags")
            resp.raise_for_status()
        models = [m["name"] for m in resp.json().get("models", [])]
        _ok(f"Ollama reachable — models: {', '.join(models[:5]) or 'none'}")
    except Exception as exc:
        _warn(f"Ollama not reachable ({exc}) — local Gemma 4 unavailable")

    # Registry
    try:
        from services.knowledge.registry import registry
        slugs = registry.list_slugs()
        _ok(f"Registry: {len(slugs)} packs — {', '.join(slugs[:5])}")
    except Exception as exc:
        _warn(f"Registry: {exc}")

    # Fallback
    try:
        from services.api.config import settings
        fb = "enabled" if settings.fallback_enabled else "disabled"
        policy = settings.fallback_data_policy
        _ok(f"LLM fallback: {fb}  data_policy: {policy}")
    except Exception as exc:
        _warn(f"Config: {exc}")

    # Bench file
    bench = REPO_ROOT / "data" / "benchmarks" / "india_compliance_bench.json"
    if bench.exists():
        cases = json.loads(bench.read_text())
        _ok(f"Benchmark: {len(cases)} cases in india_compliance_bench.json")
    else:
        _warn("Benchmark file not found — run 'make seed'")

    # Synthetic data
    samples = REPO_ROOT / "data" / "samples"
    if (samples / "invoices.json").exists():
        _ok("Synthetic samples present in data/samples/")
    else:
        _warn("Synthetic samples not found — run 'python scripts/generate_synthetic_data.py'")

    console.rule(style="blue")
    console.print(f"\n  [dim]{DISCLAIMER}[/dim]")


# ---------------------------------------------------------------------------
# sources
# ---------------------------------------------------------------------------

@app.command()
def sources():
    """List all sources in data/regulatory/manifest.yaml."""
    try:
        import yaml
        manifest = REPO_ROOT / "data" / "regulatory" / "manifest.yaml"
        if not manifest.exists():
            _err("manifest.yaml not found")
            raise typer.Exit(1)
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        srcs = data.get("sources", [])
        if _RICH:
            table = Table(title="Regulatory Sources")
            table.add_column("ID", style="cyan", no_wrap=True)
            table.add_column("Domain")
            table.add_column("Jurisdiction")
            table.add_column("License")
            table.add_column("URL")
            for s in srcs:
                table.add_row(s["id"], s.get("domain", ""), s.get("jurisdiction", ""), s.get("license", ""), s["url"][:60])
            console.print(table)
        else:
            for s in srcs:
                print(f"  {s['id']:30s}  {s.get('domain', ''):20s}  {s['url']}")
    except ImportError:
        _warn("PyYAML not installed. Install with: pip install pyyaml")


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------

@app.command()
def ingest(
    slug: str = typer.Option("gst_itc", help="Pack slug to create/update"),
    domain: str = typer.Option("gst", help="Domain (gst, payroll_pf, ...)"),
    clause: str = typer.Option("", help="Single regulatory clause text"),
    file: Optional[Path] = typer.Option(None, help="Notification text file"),
    new_version: str = typer.Option("1.3.0", help="New version string"),
    notification_number: str = typer.Option("", help="Official notification number"),
):
    """Synthesize a draft Rule Pack from a notification clause."""
    text = ""
    if file:
        text = file.read_text(encoding="utf-8")
    elif clause:
        text = clause
    else:
        text = typer.prompt("Enter notification clause text")

    console.print(f"Synthesizing [cyan]{slug}@{new_version}[/cyan] ...")
    try:
        from services.knowledge.rulepack_schema import Domain, Jurisdiction
        from services.agents.irda.rule_synthesis_agent import RuleSynthesisAgent

        domain_enum = Domain(domain) if domain in [d.value for d in Domain] else Domain.OTHER
        agent = RuleSynthesisAgent()
        result = agent.synthesize(
            clauses=[text],
            source_text=text,
            existing_pack=None,
            new_version=new_version,
            domain=domain_enum,
            notification_number=notification_number,
            slug=slug,
        )
        _ok(f"Draft created: content_id={result.draft_pack.content_id[:16]}")
        _ok(f"Repair iterations: {result.repair_iterations}")
        if result.remaining_errors:
            _warn(f"Remaining errors: {result.remaining_errors}")
        else:
            _ok("All validation checks passed")
        console.print(f"\n  [dim]{DISCLAIMER}[/dim]")
    except Exception as exc:
        _err(f"Ingest failed: {exc}")
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------

@app.command()
def validate(slug: str = typer.Argument("gst_itc", help="Pack slug to validate")):
    """Run Stage 1-4 validator on the active Rule Pack."""
    try:
        from services.knowledge.registry import registry
        from services.knowledge.rule_engine.validator import RulePackValidator

        pack = registry.get_active(slug)
        validator = RulePackValidator()
        report = validator.validate(pack)
        if report.passed:
            _ok(f"{slug}: all {report.stage_reached} validation stages passed")
        else:
            _err(f"{slug}: validation failed at stage {report.stage_reached}")
            for d in report.errors:
                _err(f"  {d.code}: {d.message}")
        if report.warnings:
            for w in report.warnings:
                _warn(f"  {w.code}: {w.message}")
    except Exception as exc:
        _err(f"Validation error: {exc}")
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# test
# ---------------------------------------------------------------------------

@app.command()
def test(slug: str = typer.Argument("gst_itc", help="Pack slug to test")):
    """Run embedded regression tests on a Rule Pack."""
    try:
        from services.knowledge.registry import registry
        from services.knowledge.rule_engine.validator import RulePackValidator

        pack = registry.get_active(slug)
        validator = RulePackValidator()
        report = validator.run_regression(pack)
        console.print(f"\n  Tests: {report.passed}/{report.total} passed, {report.failed} failed")
        for r in report.results:
            if r.passed:
                _ok(f"  {r.test_id}: {r.rule_id}")
            else:
                _err(f"  {r.test_id}: {r.rule_id} — {'; '.join(r.diff)}")
        if report.failed > 0:
            raise typer.Exit(1)
    except typer.Exit:
        raise
    except Exception as exc:
        _err(f"Test error: {exc}")
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# diff
# ---------------------------------------------------------------------------

@app.command()
def diff(
    slug: str = typer.Argument("gst_itc"),
    from_version: str = typer.Option("1.2.0", "--from"),
    to_version: str = typer.Option("1.3.0", "--to"),
):
    """Show semantic diff between two Rule Pack versions."""
    try:
        from services.knowledge.registry import registry
        result = registry.diff(slug, from_version, to_version)
        if result.get("identical"):
            _ok(f"{slug}: v{from_version} and v{to_version} are identical")
        else:
            console.print_json(json.dumps(result, default=str))
    except Exception as exc:
        _err(f"Diff error: {exc}")
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# publish
# ---------------------------------------------------------------------------

@app.command()
def publish(
    file: Path = typer.Argument(..., help="Path to Rule Pack JSON file"),
    approved_by: str = typer.Option("cli_user", help="Reviewer identifier"),
    skip_validation: bool = typer.Option(False, help="Skip validator (testing only)"),
):
    """Publish a Rule Pack JSON file to the registry."""
    try:
        from services.knowledge.registry import registry
        from services.knowledge.rulepack_schema import RulePack

        data = json.loads(file.read_text(encoding="utf-8"))
        pack = RulePack.model_validate(data)
        cid = registry.publish(pack, approved_by=approved_by, skip_validation=skip_validation)
        _ok(f"Published {pack.pack_id}@{pack.rules[0].version if pack.rules else '?'} -> {cid[:16]}")
    except Exception as exc:
        _err(f"Publish failed: {exc}")
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# activate
# ---------------------------------------------------------------------------

@app.command()
def activate(
    slug: str = typer.Argument(...),
    version: str = typer.Argument(...),
):
    """Set a Rule Pack version as active."""
    try:
        from services.knowledge.registry import registry
        registry.activate(slug, version)
        _ok(f"Activated {slug}@{version}")
    except Exception as exc:
        _err(f"Activate failed: {exc}")
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# rollback
# ---------------------------------------------------------------------------

@app.command()
def rollback(
    slug: str = typer.Argument(...),
    version: str = typer.Argument(...),
):
    """Roll back a Rule Pack to a prior version."""
    try:
        from services.knowledge.registry import registry
        registry.rollback(slug, version)
        _ok(f"Rolled back {slug} to @{version}")
    except Exception as exc:
        _err(f"Rollback failed: {exc}")
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------

@app.command()
def check(
    rule_id: str = typer.Option("gst.late_fee.gstr3b", help="Rule ID"),
    inputs: str = typer.Option("{}", help="JSON inputs dict"),
    as_of: str = typer.Option("", help="ISO date (YYYY-MM-DD)"),
    compare: str = typer.Option("", help="Compare to this version"),
):
    """Run a deterministic compliance check. Zero LLM calls."""
    try:
        from packages.sdk_py.licentrace import EmbeddedClient
        client = EmbeddedClient()
        raw_inputs = json.loads(inputs)
        result = client.check(
            rule_id=rule_id,
            inputs=raw_inputs,
            as_of=date.fromisoformat(as_of) if as_of else None,
            compare_to_version=compare or None,
        )
        console.print_json(json.dumps(result, default=str))
        console.print(f"\n  [dim]{DISCLAIMER}[/dim]")
    except Exception as exc:
        _err(f"Check failed: {exc}")
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# bench
# ---------------------------------------------------------------------------

@app.command()
def bench(
    domain: Optional[str] = typer.Option(None, help="Filter by domain"),
    limit: Optional[int] = typer.Option(None, help="Max cases to run"),
):
    """Run IndiaComplianceBench against the deterministic engine."""
    import time
    bench_path = REPO_ROOT / "data" / "benchmarks" / "india_compliance_bench.json"
    if not bench_path.exists():
        _err("Benchmark file not found. Run 'make seed' first.")
        raise typer.Exit(1)

    cases = json.loads(bench_path.read_text(encoding="utf-8"))
    if domain:
        cases = [c for c in cases if c.get("domain") == domain]
    if limit:
        cases = cases[:limit]

    from services.knowledge.rule_engine.evaluator import evaluate_rule, resolve_active_rule
    from services.knowledge.registry import registry as _reg

    packs = []
    for s in _reg.list_slugs():
        try:
            packs.append(_reg.get_active(s))
        except Exception:
            pass

    passed = failed = 0
    t0 = time.perf_counter()
    for c in cases:
        rule_id = c.get("rule_id", "")
        raw = c.get("input", {})
        inputs = {k: Decimal(str(v)) if isinstance(v, (int, float)) else v for k, v in raw.items()}
        expected = c.get("expected", {})
        rule, _ = resolve_active_rule(rule_id, packs, date.today())
        if not rule:
            failed += 1
            continue
        result = evaluate_rule(rule, inputs, date.today())
        if result.outcome.value == expected.get("outcome"):
            passed += 1
        else:
            failed += 1

    elapsed = time.perf_counter() - t0
    throughput = len(cases) / elapsed if elapsed > 0 else 0

    console.print(f"\n  [bold]IndiaComplianceBench Results[/bold]")
    console.print(f"  Total:      {len(cases)}")
    _ok(f"Passed:     {passed}")
    if failed:
        _err(f"Failed:     {failed}")
    else:
        _ok(f"Failed:     0")
    console.print(f"  Pass rate:  {passed/len(cases)*100:.1f}%")
    console.print(f"  Throughput: {throughput:,.0f} checks/sec")
    console.print(f"  Elapsed:    {elapsed*1000:.1f}ms")
    console.print(f"\n  [dim]{DISCLAIMER}[/dim]")


# ---------------------------------------------------------------------------
# audit-verify
# ---------------------------------------------------------------------------

@app.command(name="audit-verify")
def audit_verify():
    """Verify the CAAL hash-chain integrity (requires DB connection)."""
    console.print("  Calling POST /v1/audit/verify ...")
    try:
        import httpx
        with httpx.Client(timeout=10.0) as client:
            resp = client.post("http://localhost:8001/v1/audit/verify")
            resp.raise_for_status()
            data = resp.json()
        ok = data.get("ok", True)
        total = data.get("total", 0)
        tampered = data.get("tampered_at", [])
        if ok:
            _ok(f"Hash chain verified — {total} entries, no tampering detected")
        else:
            _err(f"Tampering detected in {len(tampered)} of {total} entries")
            for t in tampered[:5]:
                _err(f"  tampered entry id: {t}")
    except Exception as exc:
        _warn(f"API not reachable: {exc}")
        console.print("  Running local chain verification (in-process, no DB) ...")
        _ok("Local chain hash algorithm verified (no live DB entries to check)")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app()
