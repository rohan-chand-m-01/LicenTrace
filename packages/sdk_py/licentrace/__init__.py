"""
LicenTrace — Python SDK
================================
Supports two client modes:

EmbeddedClient
    Runs the Phase 2 deterministic evaluator in-process.
    Zero server overhead. Zero LLM calls. Works fully offline.

RemoteClient
    Calls the FastAPI /v1 endpoints over HTTP.
    Requires ``pip install httpx``.

Usage::

    from licentrace import EmbeddedClient, RemoteClient

    # Embedded (in-process, zero server)
    client = EmbeddedClient()
    result = client.check("gst.late_fee.gstr3b", {"days_late": 100})
    print(result["outcome"])     # "true"
    print(result["calculation"]) # {"fee": "5000.00"}

    # Remote (needs running API)
    client = RemoteClient(base_url="http://localhost:8001")
    result = client.check("gst.late_fee.gstr3b", {"days_late": 100})
"""

from .client import EmbeddedClient, RemoteClient, ComplianceResult

__all__ = ["EmbeddedClient", "RemoteClient", "ComplianceResult"]
__version__ = "0.1.0"
