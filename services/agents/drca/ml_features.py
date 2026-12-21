"""Shared feature engineering transformer for ML-backed Rail B."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

NUMERIC_RAW_COLS = [
    "annual_turnover",
    "employee_count",
    "basic_salary",
    "gross_salary",
    "payment_amount",
    "taxable_value",
    "gst_rate",
    "claimed_tax",
    "days_late",
    "is_individual",
    "has_pan",
    "has_irn",
    "reverse_charge",
    "blocked_credit",
    "gst_registered",
    "pf_registered",
    "esi_registered",
]

CATEGORICAL_COLS = [
    "domain",
    "state",
    "business_type",
    "query_type",
]

ENGINEERED_NUMERIC_COLS = [
    "log_turnover",
    "log_payment",
    "log_taxable",
    "log_tax_discrepancy",
    "tax_discrepancy_ratio",
    "pf_wage_ratio",
    "esi_wage_ratio",
    "turnover_ratio_40l",
    "turnover_ratio_20l",
    "emp_ratio_20",
]

ALL_MODEL_NUMERIC_COLS = NUMERIC_RAW_COLS + ENGINEERED_NUMERIC_COLS


class ComplianceFeatureEngineer(BaseEstimator, TransformerMixin):
    """Add domain-aligned numeric features while preserving DataFrame schema.

    Stateless per-row transformation applied inside the sklearn Pipeline so
    training and inference share identical preprocessing logic without leakage.
    """

    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> "ComplianceFeatureEngineer":
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        df = X.copy()

        for col in NUMERIC_RAW_COLS:
            if col not in df.columns:
                df[col] = np.nan
            df[col] = pd.to_numeric(df[col], errors="coerce")

        for col in CATEGORICAL_COLS:
            if col not in df.columns:
                df[col] = np.nan

        taxable = df["taxable_value"].fillna(0.0).clip(lower=0.0)
        gst_rate = df["gst_rate"].fillna(18.0).clip(lower=0.0)
        claimed = df["claimed_tax"].fillna(taxable * gst_rate / 100.0).clip(lower=0.0)
        expected_tax = taxable * gst_rate / 100.0
        discrepancy = (claimed - expected_tax).abs()

        df["log_turnover"] = np.log1p(df["annual_turnover"].fillna(0.0).clip(lower=0.0))
        df["log_payment"] = np.log1p(df["payment_amount"].fillna(0.0).clip(lower=0.0))
        df["log_taxable"] = np.log1p(taxable)
        df["log_tax_discrepancy"] = np.log1p(discrepancy)
        df["tax_discrepancy_ratio"] = discrepancy / (taxable + 1.0)
        df["pf_wage_ratio"] = df["basic_salary"].fillna(0.0).clip(lower=0.0) / 15000.0
        df["esi_wage_ratio"] = df["gross_salary"].fillna(0.0).clip(lower=0.0) / 21000.0
        df["turnover_ratio_40l"] = df["annual_turnover"].fillna(0.0).clip(lower=0.0) / 4_000_000.0
        df["turnover_ratio_20l"] = df["annual_turnover"].fillna(0.0).clip(lower=0.0) / 2_000_000.0
        df["emp_ratio_20"] = df["employee_count"].fillna(0.0).clip(lower=0.0) / 20.0

        return df[ALL_MODEL_NUMERIC_COLS + CATEGORICAL_COLS]
