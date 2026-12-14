"""Real scikit-learn training, evaluation, prediction, ranking, and SHAP explanations."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
from typing import Any

import joblib
import numpy as np
import pandas as pd
import shap
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Account, Dataset, DatasetRecord, TrainedModel

IDENTIFIER_COLUMNS = frozenset({
    "company_name",
    "company",
    "account_name",
    "name",
    "website",
    "domain",
    "url",
    "id",
    "account_id",
    "email",
    "source_row_number",
})

_TRUTHY_LABELS = {"1", "1.0", "true", "yes", "y", "won", "converted", "purchased", "high", "positive"}
_FALSY_LABELS = {"0", "0.0", "false", "no", "n", "lost", "not_converted", "unconverted", "low", "negative"}
_MISSING_MARKERS = {"", "null", "none", "n/a", "na", "nan"}
MAX_TRAIN_ROWS = 50_000
MAX_PREDICT_ROWS = 5_000


class MLValidationError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def get_model_dir() -> Path:
    configured = os.getenv("INTENTIQ_MODEL_DIR", "").strip()
    if configured:
        path = Path(configured)
    else:
        path = Path(__file__).resolve().parents[2] / "ml_artifacts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _parse_binary_target(series: pd.Series) -> pd.Series:
    parsed: list[int | None] = []
    for raw in series.tolist():
        if raw is None or (isinstance(raw, float) and np.isnan(raw)):
            parsed.append(None)
            continue
        if isinstance(raw, bool):
            parsed.append(1 if raw else 0)
            continue
        if isinstance(raw, (int, float)) and raw in (0, 1):
            parsed.append(int(raw))
            continue
        text = str(raw).strip().casefold()
        if text in _MISSING_MARKERS:
            parsed.append(None)
        elif text in _TRUTHY_LABELS:
            parsed.append(1)
        elif text in _FALSY_LABELS:
            parsed.append(0)
        else:
            raise MLValidationError(
                422,
                "invalid_target_values",
                f"Target column must contain binary values (e.g. 0/1, true/false, yes/no). Found unsupported value: {raw!r}.",
            )
    return pd.Series(parsed, index=series.index, dtype="float64")


def _load_dataset_dataframe(db: Session, dataset_id: int, owner_user_id: int) -> tuple[Dataset, pd.DataFrame]:
    dataset = db.scalar(
        select(Dataset).where(Dataset.id == dataset_id, Dataset.owner_user_id == owner_user_id)
    )
    if dataset is None:
        raise MLValidationError(404, "dataset_not_found", "Dataset not found.")

    rows: list[dict[str, Any]] = []
    source_rows: list[int] = []
    last_row = 0
    while len(rows) < MAX_TRAIN_ROWS:
        batch = db.execute(
            select(DatasetRecord.source_row_number, DatasetRecord.cleaned_data_json)
            .where(DatasetRecord.dataset_id == dataset_id, DatasetRecord.source_row_number > last_row)
            .order_by(DatasetRecord.source_row_number)
            .limit(1000)
        ).all()
        if not batch:
            break
        for source_row_number, raw_json in batch:
            last_row = source_row_number
            record = json.loads(raw_json)
            if isinstance(record, dict):
                rows.append(record)
                source_rows.append(source_row_number)

    if not rows:
        raise MLValidationError(422, "empty_dataset", "Dataset contains no records for ML processing.")

    df = pd.DataFrame(rows)
    df["_entity_id"] = source_rows
    return dataset, df


def _split_feature_types(df: pd.DataFrame, feature_columns: list[str]) -> tuple[list[str], list[str], pd.DataFrame]:
    work = df[feature_columns].copy()
    numeric_cols: list[str] = []
    categorical_cols: list[str] = []

    for col in feature_columns:
        series = work[col]
        if pd.api.types.is_bool_dtype(series):
            work[col] = series.astype("float64")
            numeric_cols.append(col)
            continue
        cleaned = series.replace({m: np.nan for m in _MISSING_MARKERS})
        coerced = pd.to_numeric(cleaned, errors="coerce")
        non_null_count = int(cleaned.notna().sum())
        numeric_count = int(coerced.notna().sum())
        if non_null_count > 0 and numeric_count / non_null_count >= 0.8:
            work[col] = coerced.astype("float64")
            numeric_cols.append(col)
        else:
            work[col] = cleaned.where(cleaned.notna(), np.nan).astype("object")
            categorical_cols.append(col)

    return numeric_cols, categorical_cols, work


def _build_pipeline(algorithm: str, numeric_cols: list[str], categorical_cols: list[str]) -> Pipeline:
    transformers = []
    if numeric_cols:
        transformers.append((
            "num",
            Pipeline([
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
            ]),
            numeric_cols,
        ))
    if categorical_cols:
        transformers.append((
            "cat",
            Pipeline([
                ("imputer", SimpleImputer(strategy="most_frequent")),
                ("encoder", OneHotEncoder(handle_unknown="ignore", max_categories=25, sparse_output=False)),
            ]),
            categorical_cols,
        ))

    preprocessor = ColumnTransformer(transformers=transformers, remainder="drop")
    if algorithm == "logistic_regression":
        clf = LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42)
    elif algorithm == "gradient_boosting":
        clf = GradientBoostingClassifier(n_estimators=100, learning_rate=0.08, max_depth=3, random_state=42)
    else:
        clf = RandomForestClassifier(
            n_estimators=120,
            max_depth=8,
            min_samples_leaf=2,
            class_weight="balanced",
            random_state=42,
        )

    return Pipeline([("preprocessor", preprocessor), ("classifier", clf)])


def _compute_metrics(y_true: np.ndarray, y_pred: np.ndarray, y_prob: np.ndarray) -> dict[str, Any]:
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist()
    roc_auc = None
    if len(np.unique(y_true)) == 2:
        roc_auc = round(float(roc_auc_score(y_true, y_prob)), 4)
    return {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": roc_auc,
        "confusion_matrix": cm,
    }


def _aggregate_feature_names(preprocessor: ColumnTransformer, numeric_cols: list[str], categorical_cols: list[str]) -> list[str]:
    names: list[str] = []
    for col in numeric_cols:
        names.append(col)
    if categorical_cols:
        encoder: OneHotEncoder = preprocessor.named_transformers_["cat"].named_steps["encoder"]
        for col, cats in zip(categorical_cols, encoder.categories_):
            # handle_unknown='ignore' with max_categories may add infrequent_sklearn category
            n_out = len(cats)
            if getattr(encoder, "infrequent_categories_", None) is not None:
                # Use exact feature_names_out slice length
                pass
            names.extend([col] * n_out)
    # Safer: use get_feature_names_out and map prefixes
    return names


def _transformed_to_original_map(
    preprocessor: ColumnTransformer,
    numeric_cols: list[str],
    categorical_cols: list[str],
) -> list[str]:
    mapping: list[str] = []
    if numeric_cols:
        mapping.extend(numeric_cols)
    if categorical_cols:
        cat_pipe = preprocessor.named_transformers_["cat"]
        raw_names = list(cat_pipe.get_feature_names_out(categorical_cols))
        for feat_name in raw_names:
            matched = next(
                (col for col in sorted(categorical_cols, key=len, reverse=True) if feat_name.startswith(f"{col}_")),
                feat_name,
            )
            mapping.append(matched)
    return mapping


def _compute_shap_matrix(
    pipeline: Pipeline,
    X_work: pd.DataFrame,
    numeric_cols: list[str],
    categorical_cols: list[str],
    background_df: pd.DataFrame,
) -> np.ndarray:
    preprocessor: ColumnTransformer = pipeline.named_steps["preprocessor"]
    clf = pipeline.named_steps["classifier"]
    X_trans = preprocessor.transform(X_work)
    bg_trans = preprocessor.transform(background_df)

    if isinstance(clf, LogisticRegression):
        explainer = shap.LinearExplainer(clf, bg_trans)
        values = explainer.shap_values(X_trans)
    else:
        explainer = shap.TreeExplainer(clf)
        values = explainer.shap_values(X_trans)

    if isinstance(values, list):
        arr = np.asarray(values[1] if len(values) > 1 else values[0], dtype=float)
    else:
        arr = np.asarray(values, dtype=float)
        if arr.ndim == 3:
            arr = arr[:, :, 1] if arr.shape[2] > 1 else arr[:, :, 0]
    return arr


def _build_recommendations(
    top_drivers: list[dict[str, Any]],
    row_dict: dict[str, Any],
    probability: float,
) -> list[str]:
    recs: list[str] = []
    positive = [d for d in top_drivers if d["direction"] == "positive"]
    negative = [d for d in top_drivers if d["direction"] == "negative"]

    if probability >= 0.70:
        recs.append("Prioritize for immediate AE outreach with tailored ROI messaging.")
    elif probability >= 0.40:
        recs.append("Add to active nurture sequence and monitor engagement signals.")
    else:
        recs.append("Keep in automated low-touch awareness cadence until intent rises.")

    if positive:
        top_pos = positive[0]
        recs.append(
            f"Leverage primary buying signal: {top_pos['feature'].replace('_', ' ')} ({top_pos['value']})."
        )
    if negative:
        top_neg = negative[0]
        if top_neg["value"] is None or str(top_neg["value"]).strip() == "":
            recs.append(f"Enrich missing signal '{top_neg['feature'].replace('_', ' ')}' to improve confidence.")
        else:
            recs.append(
                f"Address friction on {top_neg['feature'].replace('_', ' ')} ({top_neg['value']}) during qualification."
            )

    missing_core = [f for f in ("website", "industry", "employee_count", "annual_revenue") if not row_dict.get(f)]
    if missing_core and len(recs) < 3:
        recs.append(f"Enrich core firmographics ({', '.join(missing_core[:2])}).")
    return recs[:3]


def train_intent_model(
    db: Session,
    *,
    dataset_id: int,
    owner_user_id: int,
    target_column: str,
    algorithm: str,
    name: str | None = None,
) -> dict[str, Any]:
    dataset, df = _load_dataset_dataframe(db, dataset_id, owner_user_id)
    if target_column not in df.columns:
        raise MLValidationError(
            422,
            "target_column_not_found",
            f"Target column '{target_column}' does not exist in dataset '{dataset.original_filename}'.",
        )

    y_series = _parse_binary_target(df[target_column])
    valid_mask = y_series.notna()
    labeled_df = df.loc[valid_mask].copy()
    y = y_series.loc[valid_mask].astype(int).to_numpy()

    if len(y) < 12:
        raise MLValidationError(
            422,
            "insufficient_training_rows",
            "At least 12 labeled rows are required to train and validate a model.",
        )

    classes, counts = np.unique(y, return_counts=True)
    if len(classes) < 2 or int(counts.min()) < 2:
        raise MLValidationError(
            422,
            "insufficient_class_balance",
            "Training requires both positive and negative target examples (at least 2 of each).",
        )

    feature_columns = [
        col for col in labeled_df.columns
        if col not in {"_entity_id", target_column} and col.casefold() not in IDENTIFIER_COLUMNS
    ]
    if not feature_columns:
        raise MLValidationError(
            422,
            "no_usable_features",
            "No non-identifier feature columns remain after excluding the target and identifier columns.",
        )

    numeric_cols, categorical_cols, X_work = _split_feature_types(labeled_df, feature_columns)
    if not numeric_cols and not categorical_cols:
        raise MLValidationError(422, "no_usable_features", "No usable numeric or categorical features found.")

    limitations: list[str] = []
    if len(y) < 50:
        limitations.append(f"Small training sample ({len(y)} rows); metrics may have high variance.")

    minority_count = int(counts.min())
    if len(y) >= 25 and minority_count >= 5:
        X_train, X_test, y_train, y_test = train_test_split(
            X_work, y, test_size=0.2, stratify=y, random_state=42
        )
        eval_pipeline = _build_pipeline(algorithm, numeric_cols, categorical_cols)
        eval_pipeline.fit(X_train, y_train)
        y_prob = eval_pipeline.predict_proba(X_test)[:, 1]
        y_pred = (y_prob >= 0.5).astype(int)
        metrics = _compute_metrics(y_test, y_pred, y_prob)
        evaluation_method = "stratified_80_20_split"
        train_rows, test_rows = int(len(y_train)), int(len(y_test))
    else:
        n_splits = min(5, minority_count)
        skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
        oof_prob = np.zeros(len(y), dtype=float)
        for train_idx, test_idx in skf.split(X_work, y):
            fold_pipe = _build_pipeline(algorithm, numeric_cols, categorical_cols)
            fold_pipe.fit(X_work.iloc[train_idx], y[train_idx])
            oof_prob[test_idx] = fold_pipe.predict_proba(X_work.iloc[test_idx])[:, 1]
        oof_pred = (oof_prob >= 0.5).astype(int)
        metrics = _compute_metrics(y, oof_pred, oof_prob)
        evaluation_method = f"stratified_{n_splits}_fold_cv"
        train_rows, test_rows = int(len(y)), int(len(y))
        limitations.append("Evaluated with cross-validation due to limited sample size.")

    final_pipeline = _build_pipeline(algorithm, numeric_cols, categorical_cols)
    final_pipeline.fit(X_work, y)

    preprocessor: ColumnTransformer = final_pipeline.named_steps["preprocessor"]
    col_map = _transformed_to_original_map(preprocessor, numeric_cols, categorical_cols)
    clf = final_pipeline.named_steps["classifier"]
    if hasattr(clf, "feature_importances_"):
        raw_imp = np.asarray(clf.feature_importances_, dtype=float)
    else:
        raw_imp = np.abs(np.asarray(clf.coef_[0], dtype=float))

    agg_imp: dict[str, float] = {col: 0.0 for col in feature_columns}
    for orig_col, val in zip(col_map, raw_imp):
        agg_imp[orig_col] = agg_imp.get(orig_col, 0.0) + float(val)
    total_imp = sum(agg_imp.values()) or 1.0
    feature_importance = [
        {"feature": col, "importance": round(val / total_imp, 4)}
        for col, val in sorted(agg_imp.items(), key=lambda item: item[1], reverse=True)
    ][:12]

    metrics_payload = {
        "evaluation_method": evaluation_method,
        **metrics,
        "positive_rate": round(float(y.mean()), 4),
        "train_rows": train_rows,
        "test_rows": test_rows,
        "feature_importance": feature_importance,
    }
    limitations.append("Predictions reflect patterns in the training dataset only and should not replace human qualification.")

    artifact_filename = f"model_{owner_user_id}_{secrets.token_hex(8)}.joblib"
    artifact_path = get_model_dir() / artifact_filename
    bg_sample = X_work.sample(min(100, len(X_work)), random_state=42)
    joblib.dump({
        "pipeline": final_pipeline,
        "feature_columns": feature_columns,
        "numeric_cols": numeric_cols,
        "categorical_cols": categorical_cols,
        "col_map": col_map,
        "background_df": bg_sample,
    }, artifact_path)

    model_record = TrainedModel(
        owner_user_id=owner_user_id,
        dataset_id=dataset.id,
        name=name or f"{dataset.original_filename} ({algorithm.replace('_', ' ').title()})",
        algorithm=algorithm,
        target_column=target_column,
        feature_columns_json=json.dumps(feature_columns),
        metrics_json=json.dumps(metrics_payload),
        limitations_json=json.dumps(limitations),
        training_rows=int(len(y)),
        artifact_filename=artifact_filename,
    )
    db.add(model_record)
    db.commit()
    db.refresh(model_record)
    return serialize_trained_model(model_record)


def serialize_trained_model(model: TrainedModel) -> dict[str, Any]:
    return {
        "id": model.id,
        "dataset_id": model.dataset_id,
        "name": model.name,
        "algorithm": model.algorithm,
        "target_column": model.target_column,
        "feature_columns": json.loads(model.feature_columns_json),
        "metrics": json.loads(model.metrics_json),
        "limitations": json.loads(model.limitations_json),
        "training_rows": model.training_rows,
        "created_at": model.created_at,
    }


def _load_model_artifact(db: Session, model_id: int, owner_user_id: int) -> tuple[TrainedModel, dict[str, Any]]:
    model = db.scalar(
        select(TrainedModel).where(TrainedModel.id == model_id, TrainedModel.owner_user_id == owner_user_id)
    )
    if model is None:
        raise MLValidationError(404, "model_not_found", "Trained model not found.")
    artifact_path = get_model_dir() / Path(model.artifact_filename).name
    if not artifact_path.exists():
        raise MLValidationError(404, "model_artifact_missing", "Model artifact file is missing; retrain the model.")
    bundle = joblib.load(artifact_path)
    return model, bundle


def _score_dataframe(
    model: TrainedModel,
    bundle: dict[str, Any],
    df: pd.DataFrame,
    *,
    source_type: str,
    source_id: int | None,
) -> dict[str, Any]:
    pipeline: Pipeline = bundle["pipeline"]
    feature_columns: list[str] = bundle["feature_columns"]
    numeric_cols: list[str] = bundle["numeric_cols"]
    categorical_cols: list[str] = bundle["categorical_cols"]
    col_map: list[str] = bundle["col_map"]
    background_df: pd.DataFrame = bundle["background_df"]

    work_full = df.copy()
    for col in feature_columns:
        if col not in work_full.columns:
            work_full[col] = np.nan

    _, _, X_work = _split_feature_types(work_full, feature_columns)
    for col in numeric_cols:
        X_work[col] = pd.to_numeric(X_work[col], errors="coerce").astype("float64")
    for col in categorical_cols:
        X_work[col] = X_work[col].where(X_work[col].notna(), np.nan).astype("object")

    probs = pipeline.predict_proba(X_work)[:, 1]
    shap_matrix = _compute_shap_matrix(pipeline, X_work, numeric_cols, categorical_cols, background_df)

    predictions: list[dict[str, Any]] = []
    tier_counts = {"High": 0, "Medium": 0, "Low": 0}

    for idx in range(len(work_full)):
        row = work_full.iloc[idx].to_dict()
        prob = float(np.clip(probs[idx], 0.0, 1.0))
        tier = "High" if prob >= 0.70 else ("Medium" if prob >= 0.40 else "Low")
        tier_counts[tier] += 1

        row_shap: dict[str, float] = {col: 0.0 for col in feature_columns}
        for orig_col, sv in zip(col_map, shap_matrix[idx]):
            row_shap[orig_col] = row_shap.get(orig_col, 0.0) + float(sv)

        sorted_drivers = sorted(row_shap.items(), key=lambda item: abs(item[1]), reverse=True)[:5]
        top_drivers = [
            {
                "feature": feat,
                "value": None if (row.get(feat) is None or (isinstance(row.get(feat), float) and np.isnan(row.get(feat)))) else row.get(feat),
                "shap_value": round(val, 4),
                "direction": "positive" if val >= 0 else "negative",
            }
            for feat, val in sorted_drivers
        ]
        company_name = str(row.get("company_name") or f"Record #{row.get('_entity_id', idx + 1)}")
        industry = row.get("industry")
        country_region = row.get("country_region")
        predictions.append({
            "entity_id": int(row.get("_entity_id", idx + 1)),
            "company_name": company_name,
            "industry": None if (industry is None or (isinstance(industry, float) and np.isnan(industry))) else str(industry),
            "country_region": None if (country_region is None or (isinstance(country_region, float) and np.isnan(country_region))) else str(country_region),
            "intent_probability": round(prob, 4),
            "intent_score": int(round(prob * 100)),
            "priority_tier": tier,
            "top_drivers": top_drivers,
            "recommendations": _build_recommendations(top_drivers, row, prob),
        })

    predictions.sort(key=lambda item: item["intent_probability"], reverse=True)
    for rank_idx, item in enumerate(predictions, start=1):
        item["rank"] = rank_idx

    return {
        "model_id": model.id,
        "model_name": model.name,
        "algorithm": model.algorithm,
        "source_type": source_type,
        "source_id": source_id,
        "total_scored": len(predictions),
        "tier_counts": tier_counts,
        "predictions": predictions,
    }


def predict_dataset(db: Session, *, model_id: int, dataset_id: int, owner_user_id: int) -> dict[str, Any]:
    model, bundle = _load_model_artifact(db, model_id, owner_user_id)
    _, df = _load_dataset_dataframe(db, dataset_id, owner_user_id)
    if len(df) > MAX_PREDICT_ROWS:
        df = df.iloc[:MAX_PREDICT_ROWS].copy()
    return _score_dataframe(model, bundle, df, source_type="dataset", source_id=dataset_id)


def predict_accounts(db: Session, *, model_id: int, owner_user_id: int) -> dict[str, Any]:
    model, bundle = _load_model_artifact(db, model_id, owner_user_id)
    accounts = list(
        db.scalars(select(Account).where(Account.owner_user_id == owner_user_id).order_by(Account.id)).all()
    )
    if not accounts:
        raise MLValidationError(422, "no_accounts", "No accounts exist to score.")
    rows = [
        {
            "_entity_id": acc.id,
            "company_name": acc.company_name,
            "industry": acc.industry,
            "website": acc.website,
            "employee_count": acc.employee_count,
            "annual_revenue": float(acc.annual_revenue) if acc.annual_revenue is not None else None,
            "country_region": acc.country_region,
        }
        for acc in accounts
    ]
    df = pd.DataFrame(rows)
    return _score_dataframe(model, bundle, df, source_type="accounts", source_id=None)


def delete_trained_model(db: Session, model_id: int, owner_user_id: int) -> bool:
    model = db.scalar(
        select(TrainedModel).where(TrainedModel.id == model_id, TrainedModel.owner_user_id == owner_user_id)
    )
    if model is None:
        return False
    artifact_path = get_model_dir() / Path(model.artifact_filename).name
    db.delete(model)
    db.commit()
    if artifact_path.exists():
        artifact_path.unlink(missing_ok=True)
    return True
