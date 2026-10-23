"""
Obligation Graph — Node Schema
================================
Defines the core graph node dataclasses used by the obligation graph builder
and all downstream agents.

Backwards-compatibility re-exports
------------------------------------
The LicenTrace Rule Pack schema lives in ``services/knowledge/rulepack_schema``.
Key types are re-exported here so existing code that imports from this module
continues to work without changes::

    from services.knowledge.obligation_graph.node_schema import (
        ObligationNode,
        CrossDomainEdge,
        # NEW — Rule Pack types (re-exported for convenience)
        RulePack,
        Rule,
        Domain,
        RuleStatus,
        Jurisdiction,
    )
"""

from dataclasses import dataclass, field
from typing import Any, List

# ---------------------------------------------------------------------------
# Re-exports from the canonical Rule Pack schema module
# ---------------------------------------------------------------------------
# These imports make Phase-1 types available from the existing import path
# so that agents and routers written before Phase 1 continue to work.
from services.knowledge.rulepack_schema import (  # noqa: F401  (re-export)
    ASTNode,
    Domain,
    Jurisdiction,
    Rule,
    RulePack,
    RuleStatus,
    canonical_json,
    compute_content_id,
    compute_rule_hash,
    diff_rulepacks,
    generate_keys,
    sign_rulepack,
    verify_rulepack,
)


# ---------------------------------------------------------------------------
# Core graph node dataclasses  (unchanged from pre-Phase-1)
# ---------------------------------------------------------------------------

@dataclass
class ObligationNode:
    """A single node in the Obligation Knowledge Graph."""
    node_id: str
    domain: str
    title: str
    description: str
    regulation_id: str
    threshold_type: str
    threshold_value: Any
    threshold_operator: str
    applies_to_business_types: List[str]
    applies_to_states: List[str]
    due_date_rule: str
    amount_formula: str
    version: int
    effective_date: str
    source_portal: str
    parent_nodes: List[str] = field(default_factory=list)
    child_nodes: List[str] = field(default_factory=list)


@dataclass
class CrossDomainEdge:
    """A directed edge connecting obligation nodes across compliance domains."""
    source_node_id: str
    target_node_id: str
    trigger_event: str
    edge_type: str
    description: str
