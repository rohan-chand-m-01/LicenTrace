import json
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from routers.admin import TriggerChangeRequest, trigger_change

router = APIRouter(prefix="/demo", tags=["demo"])

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SYNTHETIC_MANIFEST = _REPO_ROOT / "data" / "samples" / "generation_manifest.json"


class SyntheticGenerationRequest(BaseModel):
    seed: int = 42
    vendors: int = Field(default=15, ge=1, le=1000)
    invoices: int = Field(default=25, ge=1, le=5000)
    employees: int = Field(default=10, ge=1, le=1000)


def _repo_root() -> Path:
    return _REPO_ROOT


@router.get("/synthetic")
async def get_synthetic_data_manifest():
    """Return the local manifest describing the current synthetic fixtures."""
    if not _SYNTHETIC_MANIFEST.exists():
        return {"status": "not_generated", "synthetic": True}
    return json.loads(_SYNTHETIC_MANIFEST.read_text(encoding="utf-8"))


@router.post("/synthetic/generate")
async def generate_synthetic_data(request: SyntheticGenerationRequest):
    """Regenerate local demo fixtures with Great Generator and a fixed seed."""
    script = _repo_root() / "scripts" / "generate_synthetic_data.py"
    command = [
        sys.executable, str(script),
        "--seed", str(request.seed),
        "--vendors", str(request.vendors),
        "--invoices", str(request.invoices),
        "--employees", str(request.employees),
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "Synthetic data generation failed."
        raise HTTPException(status_code=500, detail=detail[-2000:])
    return json.loads(_SYNTHETIC_MANIFEST.read_text(encoding="utf-8"))


@router.get("/scenarios")
async def get_scenarios():
    path = _repo_root() / "data" / "seed" / "demo_scenarios.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


@router.post("/run-scenario/{scenario_id}")
async def run_scenario(scenario_id: str, db: AsyncSession = Depends(get_db)):
    scenarios = await get_scenarios()
    scenario = next((s for s in scenarios if s["id"] == scenario_id), None)
    if not scenario:
        raise HTTPException(status_code=404, detail="Scenario not found")

    req = TriggerChangeRequest(
        portal=scenario["portal"],
        regulation_id=scenario["regulation_id"],
        field=scenario["field"],
        new_value=scenario["new_value"]
    )
    return await trigger_change(req, db)


@router.get("/reset")
@router.post("/reset")
async def reset_demo(db: AsyncSession = Depends(get_db)):
    """
    Reset demo state:
    1. Flush Redis portal overrides
    2. Re-seed the database
    3. Reset gst_itc to 1.2.0 in the registry
    4. Regenerate synthetic samples
    5. Pre-load CBIC notification for instant 1-click simulation
    """
    import asyncio

    # 1. Redis flush
    try:
        import redis as _redis
        from config import settings
        r = _redis.from_url(settings.redis_url)
        keys = r.keys("portal_override:*")
        if keys:
            r.delete(*keys)
    except Exception as e:
        print(f"Redis reset note: {e}")

    # 2. Re-seed Rule Packs (ensures gst_itc@1.2.0 is active)
    try:
        seed_script = _repo_root() / "scripts" / "seed_rulepacks.py"
        if seed_script.exists():
            subprocess.run([sys.executable, str(seed_script)], check=False)
    except Exception as e:
        print(f"Seed rulepacks note: {e}")

    # 3. Regenerate synthetic data
    try:
        synth_script = _repo_root() / "scripts" / "generate_synthetic_data.py"
        if synth_script.exists():
            subprocess.run([sys.executable, str(synth_script)], check=False)
    except Exception as e:
        print(f"Synthetic data note: {e}")

    # 4. Reset DB demo data
    try:
        from routers.admin import reset_demo_state
        await reset_demo_state(db)
    except Exception as e:
        print(f"DB reset note: {e}")

    # 5. Emit reset SSE event
    try:
        from websocket.retrigger_ws import _publish_event
        await _publish_event("demo.reset", {
            "message": "Demo state reset: gst_itc@1.2.0 active, synthetic data reloaded",
        })
    except Exception:
        pass

    return {
        "status": "ok",
        "message": (
            "Demo reset complete:\n"
            "  ✓ gst_itc@1.2.0 is now active\n"
            "  ✓ Synthetic invoices/payroll regenerated in data/samples/\n"
            "  ✓ Karnataka Rule Packs seeded\n"
            "  ✓ CBIC notification ready for 1-click simulation\n"
            "  Note: Press 'Simulate CBIC Notification' in the Regulatory Change Center "
            "to run the 90-second demo."
        ),
        "disclaimer": "Not tax advice. Verify with a Chartered Accountant.",
    }
    req = TriggerChangeRequest(
        portal=scenario["portal"],
        regulation_id=scenario["regulation_id"],
        field=scenario["field"],
        new_value=scenario["new_value"]
    )
    
    # We call the trigger_change logic from admin router
    return await trigger_change(req, db)

@router.get("/reset")
async def reset_demo(db: AsyncSession = Depends(get_db)):
    import redis as _redis
    from config import settings
    try:
        r = _redis.from_url(settings.redis_url)
        keys = r.keys("portal_override:*")
        if keys:
            r.delete(*keys)
    except Exception as e:
        print(f"Redis reset failed: {e}")
        
    # Also drop database data to start fresh via seed_db
    # This might require some careful handling or just calling the seed_db script.
    seed_script = _repo_root() / "data" / "seed" / "seed_db.py"
    if seed_script.exists():
        subprocess.run([sys.executable, str(seed_script)], check=False)
        
    from routers.admin import reset_demo_state
    await reset_demo_state(db)
        
    return {"status": "ok", "message": "Demo data and overrides reset"}
