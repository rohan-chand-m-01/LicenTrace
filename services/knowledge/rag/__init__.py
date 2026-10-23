"""Retrieval and provider integrations for the knowledge layer.

Exports are loaded lazily so deterministic checks do not import vector-store or
LLM dependencies unless a caller actually uses them.
"""

from importlib import import_module

__all__ = [
    "GroqComplianceClient",
    "retrieve_relevant_regulations",
    "build_context_prompt",
    "RegulationVectorStore",
]

_EXPORT_MODULES = {
    "GroqComplianceClient": ".groq_client",
    "retrieve_relevant_regulations": ".retriever",
    "build_context_prompt": ".retriever",
    "RegulationVectorStore": ".vector_store",
}


def __getattr__(name: str):
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(module_name, __name__), name)
