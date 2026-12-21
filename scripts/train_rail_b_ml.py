#!/usr/bin/env python3
"""Train the Rail B models on the synthetic dataset shared with the Colab notebook.

When the bundled CSV is absent, generate a local copy under data/samples/.
Write the model and its metrics to models/.
"""

from __future__ import annotations

import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
)
from sklearn.model_selection import StratifiedKFold, cross_validate, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from services.agents.drca.ml_features import (  # noqa: E402
    ALL_MODEL_NUMERIC_COLS,
    CATEGORICAL_COLS,
    ComplianceFeatureEngineer,
)

CSV_NAME = "dual_rail_compliance_synthetic.csv"
BUNDLED_CSV = REPO_ROOT / "ML code" / CSV_NAME
MODEL_OUTPUT = REPO_ROOT / "models" / "rail_b_ml_model.joblib"
METRICS_OUTPUT = REPO_ROOT / "models" / "rail_b_metrics.json"

SEED = 42
N_ROWS = 3000

STATES = ["MH", "KA", "DL", "TN", "GJ", "WB", "AR", "MZ"]
SPECIAL_STATES = {"AR", "MZ"}
BUSINESS_TYPES = ["it_services", "manufacturing", "retail_trading", "food_business", "logistics"]
DOMAINS = ["gst", "pf", "esi", "tds", "pt"]
QUERY_TYPES = ["due_date_query", "rate_query", "threshold_query", "procedure_query"]

QUERY_TEMPLATES = {
    "due_date_query": [
        "What is the {domain_up} filing due date for {btype} in {state}?",
        "When is the statutory deadline to remit {domain_up} for this period?",
        "Check {domain_up} return due date and late fee cutoff for {state} unit.",
        "Tell me the last date for monthly {domain_up} challan submission.",
        "Is our {domain_up} filing overdue if delayed by {days_late} days?",
    ],
    "rate_query": [
        "What is the applicable {domain_up} tax or contribution rate for {btype}?",
        "Check {domain_up} percentage slab on payment of INR {amount} in {state}.",
        "Verify GST or TDS deduction rate when PAN status is {pan_txt}.",
        "Compute statutory {domain_up} rate and share percentage on salary {salary}.",
        "What percentage applies under {domain_up} for contractor or vendor bills?",
    ],
    "threshold_query": [
        "Is {domain_up} registration mandatory for {btype} with turnover {turnover}?",
        "Check statutory minimum threshold for {domain_up} with {emp} employees in {state}.",
        "Does {state} {btype} cross the {domain_up} exemption limit?",
        "Are employees earning {salary} eligible under the {domain_up} wage ceiling?",
        "Verify whether {domain_up} applicability triggers at {emp} headcount.",
    ],
    "procedure_query": [
        "How do we file and reconcile {domain_up} returns for {btype} in {state}?",
        "Explain the compliance steps for {domain_up} audit and e-invoice IRN verification.",
        "What documents are required to resolve a {domain_up} mismatch notice?",
        "Walk through {domain_up} challan generation and portal verification workflow.",
        "How should {btype} handle reverse charge and blocked credit disclosures?",
    ],
}


def generate_synthetic_compliance_dataset(n_rows: int = N_ROWS, seed: int = SEED) -> pd.DataFrame:
    """Create a realistic combined synthetic compliance dataset with boundary cases."""
    rng = random.Random(seed)
    np_rng = np.random.default_rng(seed)

    rows: list[dict] = []
    for idx in range(n_rows):
        domain = DOMAINS[idx % len(DOMAINS)]
        state = rng.choice(STATES)
        btype = rng.choice(BUSINESS_TYPES)
        qtype = rng.choice(QUERY_TYPES)

        # Sample turnover with extra density near 20L and 40L statutory GST thresholds
        if rng.random() < 0.25:
            annual_turnover = float(rng.choice([19_50_000, 20_50_000, 39_00_000, 41_00_000]) + rng.randint(-150_000, 150_000))
        else:
            annual_turnover = float(round(np.exp(np_rng.uniform(np.log(5_00_000), np.log(9_00_00_000))), -2))

        # Sample employee count with boundary density near 10 (ESI) and 20 (PF)
        if rng.random() < 0.28:
            employee_count = int(max(1, rng.choice([10, 20]) + rng.randint(-3, 3)))
        else:
            employee_count = int(np_rng.integers(2, 160))

        # Sample salary with boundary density near 15,000 (PF) and 21,000 (ESI)
        if rng.random() < 0.30:
            basic_salary = float(rng.choice([14_500, 15_500, 18_000]) + rng.randint(-1_000, 1_000))
        else:
            basic_salary = float(rng.randint(9_000, 65_000))
        gross_salary = float(round(basic_salary * rng.uniform(1.12, 1.55), 2))
        if rng.random() < 0.20:
            gross_salary = float(rng.choice([20_500, 21_500]) + rng.randint(-800, 800))

        # TDS / payment amount with boundary density near 30,000
        if rng.random() < 0.25:
            payment_amount = float(30_000 + rng.randint(-4_000, 6_000))
        else:
            payment_amount = float(rng.randint(5_000, 4_50_000))

        taxable_value = float(rng.randint(10_000, 5_00_000))
        gst_rate = float(rng.choice([5, 12, 18, 28]))
        expected_tax = round(taxable_value * gst_rate / 100.0, 2)

        tax_mismatch_flag = domain == "gst" and rng.random() < 0.24
        if tax_mismatch_flag:
            delta = rng.choice([-1, 1]) * rng.randint(250, 4500)
            claimed_tax = round(max(0.0, expected_tax + delta), 2)
        else:
            # Small realistic rounding variation +/- 1 INR
            claimed_tax = round(max(0.0, expected_tax + rng.uniform(-0.8, 0.8)), 2)

        days_late = int(rng.randint(1, 35)) if rng.random() < 0.22 else 0
        is_individual = int(rng.random() < 0.45)
        has_pan = int(rng.random() < 0.88)
        has_irn = int(rng.random() < 0.84)
        reverse_charge = int(domain == "gst" and rng.random() < 0.12)
        blocked_credit = int(domain == "gst" and rng.random() < 0.12)

        gst_thresh = 20_00_000 if (state in SPECIAL_STATES or btype == "food_business") else 40_00_000
        gst_req = annual_turnover > gst_thresh
        pf_req = employee_count >= 20
        esi_req = employee_count >= 10 and gross_salary <= 21_000

        # Realistic registration alignment (most businesses aligned, some unregistered gaps)
        gst_registered = int(gst_req and rng.random() < 0.72) if gst_req else int(rng.random() < 0.15)
        pf_registered = int(pf_req and rng.random() < 0.72) if pf_req else int(rng.random() < 0.10)
        esi_registered = int(esi_req and rng.random() < 0.70) if esi_req else int(rng.random() < 0.10)

        # Determine ground-truth synthetic label with realistic borderline cases
        gst_near_boundary = abs(annual_turnover - gst_thresh) / gst_thresh < 0.05
        pf_near_boundary = abs(employee_count - 20) <= 1
        esi_near_boundary = abs(gross_salary - 21_000) <= 500
        tds_near_boundary = abs(payment_amount - 30_000) <= 1_500

        if (
            days_late > 0
            or (domain == "gst" and (abs(claimed_tax - expected_tax) > 25 or blocked_credit or (not has_irn and taxable_value > 50_000)))
            or (domain == "tds" and not has_pan and payment_amount > 30_000)
        ):
            label = "non_compliant"
        elif (
            (domain == "gst" and reverse_charge)
            or (domain == "gst" and gst_near_boundary)
            or (domain == "pf" and pf_near_boundary)
            or (domain == "esi" and esi_near_boundary)
            or (domain == "tds" and tds_near_boundary)
        ):
            label = "needs_review"
        elif (
            (domain == "gst" and gst_req and not gst_registered)
            or (domain == "pf" and pf_req and not pf_registered)
            or (domain == "esi" and esi_req and not esi_registered)
            or (domain == "tds" and payment_amount > 30_000 and has_pan)
            or (domain == "pt" and gross_salary >= 15_000 and state in {"MH", "KA", "TN", "WB", "GJ"})
        ):
            label = "action_required"
        else:
            label = "compliant"

        # Inject 2.5% realistic label noise near ambiguous records so model cannot memorize trivially
        if rng.random() < 0.025:
            label = rng.choice(["compliant", "action_required", "non_compliant", "needs_review"])

        template = rng.choice(QUERY_TEMPLATES[qtype])
        query_text = template.format(
            domain_up=domain.upper(),
            btype=btype.replace("_", " "),
            state=state,
            days_late=days_late,
            amount=int(payment_amount),
            pan_txt="valid" if has_pan else "missing",
            salary=int(gross_salary),
            turnover=int(annual_turnover),
            emp=employee_count,
        )

        rows.append(
            {
                "record_id": f"COMP_{idx + 1:04d}",
                "query_text": query_text,
                "query_type": qtype,
                "domain": domain,
                "state": state,
                "business_type": btype,
                "annual_turnover": annual_turnover,
                "employee_count": employee_count,
                "basic_salary": basic_salary,
                "gross_salary": gross_salary,
                "payment_amount": payment_amount,
                "taxable_value": taxable_value,
                "gst_rate": gst_rate,
                "claimed_tax": claimed_tax,
                "days_late": days_late,
                "is_individual": is_individual,
                "has_pan": has_pan,
                "has_irn": has_irn,
                "reverse_charge": reverse_charge,
                "blocked_credit": blocked_credit,
                "gst_registered": gst_registered,
                "pf_registered": pf_registered,
                "esi_registered": esi_registered,
                "compliance_status": label,
            }
        )

    df = pd.DataFrame(rows)

    # Inject ~3% realistic missing values in selected columns so SimpleImputer is actively used
    for col in ["days_late", "gst_rate", "claimed_tax", "business_type"]:
        mask = np_rng.random(len(df)) < 0.03
        df.loc[mask, col] = np.nan

    return df


def build_tabular_preprocessor() -> ColumnTransformer:
    numeric_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]
    )
    categorical_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]
    )
    return ColumnTransformer(
        transformers=[
            ("num", numeric_pipeline, ALL_MODEL_NUMERIC_COLS),
            ("cat", categorical_pipeline, CATEGORICAL_COLS),
        ],
        remainder="drop",
    )


def build_compliance_pipeline(estimator) -> Pipeline:
    return Pipeline(
        steps=[
            ("feature_engineering", ComplianceFeatureEngineer()),
            ("preprocess", build_tabular_preprocessor()),
            ("model", estimator),
        ]
    )


def train_and_evaluate() -> dict:
    MODEL_OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    dataset_path = BUNDLED_CSV
    if dataset_path.is_file():
        df = pd.read_csv(dataset_path, float_precision="round_trip")
    else:
        dataset_path = REPO_ROOT / "data" / "samples" / CSV_NAME
        dataset_path.parent.mkdir(parents=True, exist_ok=True)
        df = generate_synthetic_compliance_dataset(N_ROWS, SEED)
        df.to_csv(dataset_path, index=False)
    print(f"[OK] Synthetic dataset: {dataset_path} ({len(df)} rows, {len(df.columns)} cols)")

    # ------------------------------------------------------------------
    # 1. Stratified 70% Train / 15% Validation / 15% Test split BEFORE any fitting
    # ------------------------------------------------------------------
    feature_cols = [c for c in df.columns if c not in {"record_id", "query_text", "compliance_status"}]
    X = df[feature_cols]
    y = df["compliance_status"]

    X_train, X_temp, y_train, y_temp, q_train, q_temp = train_test_split(
        X, y, df[["query_text", "query_type"]],
        test_size=0.30,
        stratify=y,
        random_state=SEED,
    )
    X_val, X_test, y_val, y_test, q_val, q_test = train_test_split(
        X_temp, y_temp, q_temp,
        test_size=0.50,
        stratify=y_temp,
        random_state=SEED,
    )

    # ------------------------------------------------------------------
    # 2. Query-intent text classifier (replaces keyword classify_query)
    # ------------------------------------------------------------------
    query_pipeline = Pipeline(
        steps=[
            (
                "tfidf",
                TfidfVectorizer(
                    lowercase=True,
                    ngram_range=(1, 2),
                    min_df=2,
                    max_df=0.95,
                    max_features=300,
                    sublinear_tf=True,
                ),
            ),
            (
                "clf",
                LogisticRegression(
                    C=1.0,
                    max_iter=1000,
                    class_weight="balanced",
                    random_state=SEED,
                ),
            ),
        ]
    )
    query_pipeline.fit(q_train["query_text"], q_train["query_type"])
    q_train_acc = accuracy_score(q_train["query_type"], query_pipeline.predict(q_train["query_text"]))
    q_test_acc = accuracy_score(q_test["query_type"], query_pipeline.predict(q_test["query_text"]))
    q_test_f1 = f1_score(q_test["query_type"], query_pipeline.predict(q_test["query_text"]), average="macro")
    print(f"[OK] Query classifier — Train Acc: {q_train_acc:.4f} | Test Acc: {q_test_acc:.4f} | Test Macro-F1: {q_test_f1:.4f}")

    # ------------------------------------------------------------------
    # 3. Benchmark candidate tabular algorithms with 5-fold Stratified CV
    # ------------------------------------------------------------------
    candidates = {
        "dummy_majority": DummyClassifier(strategy="most_frequent"),
        "logistic_regression_l2": LogisticRegression(
            C=1.0, max_iter=1000, class_weight="balanced", random_state=SEED
        ),
        "decision_tree_unpruned": DecisionTreeClassifier(random_state=SEED),
        "random_forest_regularized": RandomForestClassifier(
            n_estimators=200,
            max_depth=10,
            min_samples_leaf=8,
            max_features="sqrt",
            class_weight="balanced",
            random_state=SEED,
            n_jobs=-1,
        ),
        "hist_gradient_boosting": HistGradientBoostingClassifier(
            max_iter=300,
            learning_rate=0.05,
            max_depth=5,
            max_leaf_nodes=23,
            min_samples_leaf=25,
            l2_regularization=2.0,
            class_weight="balanced",
            early_stopping=True,
            validation_fraction=0.15,
            n_iter_no_change=12,
            random_state=SEED,
        ),
    }

    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=SEED)
    benchmark_results: dict[str, dict] = {}
    best_name = "hist_gradient_boosting"
    trained_pipelines: dict[str, Pipeline] = {}

    for name, est in candidates.items():
        pipe = build_compliance_pipeline(est)
        cv_scores = cross_validate(
            pipe,
            X_train,
            y_train,
            cv=cv,
            scoring=["accuracy", "f1_macro"],
            return_train_score=True,
        )
        pipe.fit(X_train, y_train)
        trained_pipelines[name] = pipe

        train_f1 = float(f1_score(y_train, pipe.predict(X_train), average="macro"))
        val_pred = pipe.predict(X_val)
        val_f1 = float(f1_score(y_val, val_pred, average="macro"))
        val_acc = float(accuracy_score(y_val, val_pred))

        benchmark_results[name] = {
            "cv_train_f1_macro_mean": round(float(np.mean(cv_scores["train_f1_macro"])), 4),
            "cv_val_f1_macro_mean": round(float(np.mean(cv_scores["test_f1_macro"])), 4),
            "cv_val_f1_macro_std": round(float(np.std(cv_scores["test_f1_macro"])), 4),
            "cv_val_accuracy_mean": round(float(np.mean(cv_scores["test_accuracy"])), 4),
            "holdout_val_accuracy": round(val_acc, 4),
            "holdout_val_f1_macro": round(val_f1, 4),
            "train_val_f1_gap": round(train_f1 - val_f1, 4),
        }
        print(
            f"  [{name}] CV F1={benchmark_results[name]['cv_val_f1_macro_mean']:.4f} "
            f"(+-{benchmark_results[name]['cv_val_f1_macro_std']:.4f}) | "
            f"Val F1={val_f1:.4f} | Gap={benchmark_results[name]['train_val_f1_gap']:+.4f}"
        )

    best_pipe = trained_pipelines[best_name]
    test_pred = best_pipe.predict(X_test)
    test_proba = best_pipe.predict_proba(X_test)
    train_pred = best_pipe.predict(X_train)

    test_acc = float(accuracy_score(y_test, test_pred))
    test_f1 = float(f1_score(y_test, test_pred, average="macro"))
    train_acc = float(accuracy_score(y_train, train_pred))
    train_f1 = float(f1_score(y_train, train_pred, average="macro"))
    test_logloss = float(log_loss(y_test, test_proba, labels=best_pipe.classes_))

    report = classification_report(y_test, test_pred, output_dict=True)
    cm = confusion_matrix(y_test, test_pred, labels=list(best_pipe.classes_)).tolist()

    bundle = {
        "compliance_pipeline": best_pipe,
        "query_pipeline": query_pipeline,
        "feature_columns": feature_cols,
        "classes": list(best_pipe.classes_),
        "query_classes": list(query_pipeline.classes_),
        "model_name": best_name,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "dataset_path": dataset_path.relative_to(REPO_ROOT).as_posix(),
        "dataset_rows": len(df),
    }
    joblib.dump(bundle, MODEL_OUTPUT)
    print(f"[OK] Saved ML bundle: {MODEL_OUTPUT}")

    metrics = {
        "selected_model": best_name,
        "dataset": {
            "path": dataset_path.relative_to(REPO_ROOT).as_posix(),
            "rows": int(len(df)),
            "features": feature_cols,
            "class_distribution": df["compliance_status"].value_counts().to_dict(),
            "missing_values_per_col": {k: int(v) for k, v in df.isna().sum().items() if v > 0},
            "split": {"train_rows": int(len(X_train)), "val_rows": int(len(X_val)), "test_rows": int(len(X_test))},
        },
        "query_classifier": {
            "algorithm": "TfidfVectorizer + LogisticRegression(L2, C=1.0, balanced)",
            "train_accuracy": round(float(q_train_acc), 4),
            "test_accuracy": round(float(q_test_acc), 4),
            "test_f1_macro": round(float(q_test_f1), 4),
        },
        "final_test_metrics": {
            "train_accuracy": round(train_acc, 4),
            "test_accuracy": round(test_acc, 4),
            "train_f1_macro": round(train_f1, 4),
            "test_f1_macro": round(test_f1, 4),
            "train_test_f1_gap": round(train_f1 - test_f1, 4),
            "test_log_loss": round(test_logloss, 4),
            "early_stopping_n_iter": int(best_pipe.named_steps["model"].n_iter_),
            "classes": list(best_pipe.classes_),
            "confusion_matrix": cm,
            "classification_report": report,
        },
        "benchmark_5fold_cv": benchmark_results,
    }
    METRICS_OUTPUT.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(f"[OK] Saved metrics report: {METRICS_OUTPUT}")
    print(
        f"[FINAL] {best_name} — Train F1={train_f1:.4f}, Test F1={test_f1:.4f}, "
        f"Test Acc={test_acc:.4f}, Gap={train_f1 - test_f1:+.4f}, "
        f"Stopped at iter={best_pipe.named_steps['model'].n_iter_}/300"
    )
    return metrics


if __name__ == "__main__":
    train_and_evaluate()
