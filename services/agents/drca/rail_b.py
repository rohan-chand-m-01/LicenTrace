"""
DRCA — Rail B (ML Compliance Predictor)
========================================
Replaces the deterministic RuleEngine in Rail B with trained scikit-learn
pipelines fitted on synthetic Indian compliance data
(``data/samples/dual_rail_compliance_synthetic.csv``):

1. **Query Intent Classifier** — ``TfidfVectorizer`` + L2-regularized
   ``LogisticRegression`` predicting ``due_date_query``, ``rate_query``,
   ``threshold_query``, or ``procedure_query``.
2. **Tabular Compliance Predictor** — ``ComplianceFeatureEngineer`` +
   ``ColumnTransformer`` (median/mode imputation, ``StandardScaler``,
   ``OneHotEncoder``) + regularized ``HistGradientBoostingClassifier``
   predicting ``compliant``, ``action_required``, ``non_compliant``, or
   ``needs_review`` with calibrated class probabilities.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

logger = logging.getLogger("drca.rail_b")

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MODEL_PATH = REPO_ROOT / "models" / "rail_b_ml_model.joblib"

_DOMAIN_PATTERNS = {
    "gst": re.compile(r"\b(gst|cgst|sgst|igst|gstr|irn|itc|rcm|invoice|turnover)\b", re.I),
    "pf": re.compile(r"\b(pf|epf|epfo|provident fund|ecr|wage ceiling)\b", re.I),
    "esi": re.compile(r"\b(esi|esic|employee state insurance)\b", re.I),
    "tds": re.compile(r"\b(tds|194c|194j|194i|206aa|pan|deduction)\b", re.I),
    "pt": re.compile(r"\b(pt|professional tax)\b", re.I),
}


class RailB:
    """
    Rail B — ML-backed compliance assessor trained on synthetic data.

    Replaces deterministic rule evaluation in Dual-Rail with:
      * ``classify_query(query)`` via TF-IDF + L2 LogisticRegression
      * ``predict_compliance(...)`` / ``generate_response(...)`` via
        HistGradientBoostingClassifier
    """

    def __init__(self, model_path: Path | str | None = None) -> None:
        self.model_path = Path(model_path) if model_path else DEFAULT_MODEL_PATH
        self._packs: list = []
        self._bundle: dict[str, Any] | None = None
        self._load_or_train_model()

    def _load_or_train_model(self) -> None:
        if not self.model_path.exists():
            logger.info("ML bundle not found at %s; training from synthetic data...", self.model_path)
            from scripts.train_rail_b_ml import train_and_evaluate

            train_and_evaluate()
        self._bundle = joblib.load(self.model_path)

    @property
    def compliance_pipeline(self):
        assert self._bundle is not None
        return self._bundle["compliance_pipeline"]

    @property
    def query_pipeline(self):
        assert self._bundle is not None
        return self._bundle["query_pipeline"]

    def load_packs(self, packs: list) -> None:
        """Retained for interface compatibility with orchestrator/tests."""
        self._packs = packs

    def _infer_domain(self, query: str, business_profile: dict, portal_data: dict) -> str:
        explicit = (portal_data or {}).get("domain") or (business_profile or {}).get("domain")
        if explicit and str(explicit).lower() in _DOMAIN_PATTERNS:
            return str(explicit).lower()

        for domain, pattern in _DOMAIN_PATTERNS.items():
            if pattern.search(query or ""):
                return domain

        if (business_profile or {}).get("gst_registered"):
            return "gst"
        if (business_profile or {}).get("pf_registered"):
            return "pf"
        if (business_profile or {}).get("esi_registered"):
            return "esi"
        return "gst"

    def classify_query(self, query: str) -> str:
        """Predict query intent class using the trained TF-IDF + LogisticRegression model."""
        text = (query or "").strip()
        if not text:
            return "procedure_query"
        pred = self.query_pipeline.predict([text])[0]
        return str(pred)

    def _build_feature_frame(
        self,
        query: str,
        business_profile: dict[str, Any],
        portal_data: dict[str, Any],
        query_type: str,
        domain: str,
    ) -> pd.DataFrame:
        bp = business_profile or {}
        pd_data = portal_data or {}

        def _pick(key: str, default: Any = np.nan) -> Any:
            if key in pd_data and pd_data[key] is not None:
                return pd_data[key]
            if key in bp and bp[key] is not None:
                return bp[key]
            return default

        def _bool_int(key: str, default: int = 0) -> int:
            val = _pick(key, default)
            if isinstance(val, float) and np.isnan(val):
                return default
            return int(bool(val))

        taxable_val = _pick("taxable_value", _pick("revenue", 100_000.0))
        gst_rate = _pick("gst_rate", 18.0)
        if pd.isna(taxable_val):
            taxable_val = 100_000.0
        if pd.isna(gst_rate):
            gst_rate = 18.0
        default_tax = float(taxable_val) * float(gst_rate) / 100.0

        row = {
            "query_type": query_type,
            "domain": domain,
            "state": _pick("state", _pick("pt_state", "MH")),
            "business_type": _pick("business_type", np.nan),
            "annual_turnover": _pick("annual_turnover", 2_500_000.0),
            "employee_count": _pick("employee_count", 15),
            "basic_salary": _pick("basic_salary", 15_000.0),
            "gross_salary": _pick("gross_salary", _pick("monthly_salary", 22_000.0)),
            "payment_amount": _pick("payment_amount", _pick("amount", 25_000.0)),
            "taxable_value": taxable_val,
            "gst_rate": gst_rate,
            "claimed_tax": _pick("claimed_tax", _pick("total_tax", default_tax)),
            "days_late": _pick("days_late", _pick("late_days", 0)),
            "is_individual": _bool_int("is_individual", 0),
            "has_pan": 1 if _pick("pan", _pick("has_pan", 1)) else 0,
            "has_irn": 1 if _pick("irn", _pick("has_irn", 1)) else 0,
            "reverse_charge": _bool_int("reverse_charge", 0),
            "blocked_credit": _bool_int("blocked_credit", 0),
            "gst_registered": _bool_int("gst_registered", 0),
            "pf_registered": _bool_int("pf_registered", 0),
            "esi_registered": _bool_int("esi_registered", 0),
        }
        return pd.DataFrame([row])

    def predict_compliance(
        self,
        query: str,
        business_profile: dict[str, Any] | None = None,
        portal_data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run end-to-end ML inference (query intent + tabular compliance prediction)."""
        bp = business_profile or {}
        pd_data = portal_data or {}
        query_type = self.classify_query(query)
        domain = self._infer_domain(query, bp, pd_data)

        frame = self._build_feature_frame(query, bp, pd_data, query_type, domain)
        proba_arr = self.compliance_pipeline.predict_proba(frame)[0]
        classes = list(self.compliance_pipeline.classes_)
        best_idx = int(np.argmax(proba_arr))
        predicted_class = str(classes[best_idx])
        confidence = round(float(proba_arr[best_idx]), 4)
        probabilities = {cls: round(float(p), 4) for cls, p in zip(classes, proba_arr)}

        return {
            "predicted_class": predicted_class,
            "confidence": confidence,
            "probabilities": probabilities,
            "query_type": query_type,
            "domain": domain,
            "model_name": str(self._bundle.get("model_name", "hist_gradient_boosting")),
        }

    def generate_response(self, query: str, business_profile: dict, portal_data: dict) -> dict:
        """ML-backed Rail B response replacing deterministic RuleEngine."""
        pred = self.predict_compliance(query, business_profile, portal_data)
        predicted_class = pred["predicted_class"]
        confidence = pred["confidence"]
        query_type = pred["query_type"]
        domain = pred["domain"]

        return {
            "result": predicted_class,
            "predicted_class": predicted_class,
            "confidence": confidence,
            "probabilities": pred["probabilities"],
            "query_type": query_type,
            "domain": domain,
            "rule_used": f"ml_{pred['model_name']}:{query_type}",
            "computation_trace": [
                f"Query intent classified via TF-IDF + LogisticRegression as '{query_type}' (domain='{domain}').",
                (
                    f"Compliance outcome predicted via HistGradientBoostingClassifier: "
                    f"'{predicted_class}' (confidence={confidence:.4f})."
                ),
            ],
            "is_deterministic": False,
            "is_ml_model": True,
            "model_name": pred["model_name"],
        }

    def evaluate_with_pack(
        self,
        rule_id: str,
        inputs: dict[str, Any],
        packs: list | None = None,
        as_of: date | None = None,
    ) -> "EvaluationResult":  # type: ignore[name-defined]
        """Predict compliance outcome for structured inputs using the ML Rail B model."""
        from services.knowledge.rule_engine.evaluator import EvaluationResult, Outcome

        domain = rule_id.split(".", 1)[0].replace("payroll_", "") if "." in rule_id else "gst"
        query = f"Evaluate {rule_id} compliance threshold rate for {domain}"
        pred = self.predict_compliance(
            query=query,
            business_profile=inputs,
            portal_data={"domain": domain, **inputs},
        )
        cls_to_outcome = {
            "compliant": Outcome.TRUE,
            "non_compliant": Outcome.FALSE,
            "action_required": Outcome.FALSE,
            "needs_review": Outcome.UNKNOWN,
        }
        predicted = pred["predicted_class"]
        outcome = cls_to_outcome.get(predicted, Outcome.UNKNOWN)

        return EvaluationResult(
            outcome=outcome,
            value=Decimal(str(pred["confidence"])),
            calculations={"ml_confidence": Decimal(str(pred["confidence"]))},
            applied_rule_id=rule_id,
            applied_rule_version="ml-1.0.0",
            matched_condition=f"ml:{pred['model_name']}->{predicted}",
            warnings=[
                f"Predicted by ML model ({pred['model_name']}) with confidence {pred['confidence']:.4f}"
            ],
        )
