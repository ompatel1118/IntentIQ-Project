import json
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Dataset, DatasetRecord
from app.services.data_cleaning import MAX_EMPLOYEE_COUNT

FEATURE_BATCH_SIZE = 500
CANONICAL_FIELDS = (
    "company_name",
    "industry",
    "website",
    "employee_count",
    "annual_revenue",
    "country_region",
)
_MISSING_MARKERS = {"", "null", "none", "n/a", "nan"}
_INTEGER = re.compile(r"^[+-]?\d+$")
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_WHITESPACE = re.compile(r"\s+")


class FeatureDatasetNotFound(Exception):
    """The requested dataset does not exist."""


class MalformedFeatureDatasetData(Exception):
    """Persisted dataset metadata or records do not have the expected structure."""


def _is_missing(value: Any) -> bool:
    return value is None or (
        isinstance(value, str) and value.strip().casefold() in _MISSING_MARKERS
    )


def _normalized_text(value: Any) -> tuple[str | None, str]:
    if _is_missing(value):
        return None, "missing"
    if not isinstance(value, str):
        return None, "invalid"
    return _WHITESPACE.sub(" ", value.strip()).casefold(), "valid"


def _employee_count(value: Any) -> tuple[int | None, str]:
    if _is_missing(value):
        return None, "missing"
    if type(value) is int and 0 <= value <= MAX_EMPLOYEE_COUNT:
        return value, "valid"
    if isinstance(value, str) and _INTEGER.fullmatch(value.strip()):
        digits = value.strip().lstrip("+-").lstrip("0") or "0"
        negative = value.strip().startswith("-") and digits != "0"
        if not negative and len(digits) <= len(str(MAX_EMPLOYEE_COUNT)) and (
            len(digits) < len(str(MAX_EMPLOYEE_COUNT)) or digits <= str(MAX_EMPLOYEE_COUNT)
        ):
            return int(digits), "valid"
    return None, "invalid"


def _annual_revenue(value: Any) -> tuple[str | None, Decimal | None, str]:
    if _is_missing(value):
        return None, None, "missing"
    if not isinstance(value, str):
        return None, None, "invalid"
    source = value.strip()
    if not _NUMBER.fullmatch(source):
        return None, None, "invalid"
    try:
        amount = Decimal(source)
    except InvalidOperation:
        return None, None, "invalid"
    if not amount.is_finite() or amount < 0:
        return None, None, "invalid"
    return source, amount, "valid"


def generate_dataset_features(
    db: Session,
    dataset_id: int,
    *,
    distribution_limit: int | None = None,
    owner_user_id: int | None = None,
) -> dict[str, Any]:
    """Calculate deterministic features, optionally adding bounded analytics distributions."""
    dataset_query = select(Dataset).where(Dataset.id == dataset_id)
    if owner_user_id is not None:
        dataset_query = dataset_query.where(Dataset.owner_user_id == owner_user_id)
    dataset = db.scalar(dataset_query)
    if dataset is None:
        raise FeatureDatasetNotFound(dataset_id)

    try:
        column_mapping = json.loads(dataset.column_mapping_json)
    except (json.JSONDecodeError, TypeError) as error:
        raise MalformedFeatureDatasetData from error
    if not isinstance(column_mapping, dict) or any(
        not isinstance(original, str) or not isinstance(normalized, str)
        for original, normalized in column_mapping.items()
    ):
        raise MalformedFeatureDatasetData
    stored_columns = set(column_mapping.values())
    available_fields = [field for field in CANONICAL_FIELDS if field in stored_columns]
    available = set(available_fields)
    feature_availability = {
        "employee_count": "employee_count" in available,
        "annual_revenue": "annual_revenue" in available,
        "industry": "industry" in available,
        "country_region": "country_region" in available,
        "website_present": "website" in available,
        "profile_completeness": bool(available),
    }
    feature_types = {
        "employee_count": "integer",
        "annual_revenue": "decimal_string",
        "industry": "string",
        "country_region": "string",
        "website_present": "boolean",
        "profile_completeness": "number",
    }
    missing_values = {field: 0 for field in available_fields}
    invalid_values = {field: 0 for field in available_fields}
    industry_counts: Counter[str] = Counter()
    country_region_counts: Counter[str] = Counter()
    employee_count_valid_count = 0
    employee_count_min: int | None = None
    employee_count_max: int | None = None
    revenue_min: tuple[Decimal, str] | None = None
    revenue_max: tuple[Decimal, str] | None = None
    revenue_valid_count = 0
    website_present_count = 0
    completeness_valid_fields = 0
    complete_records = 0
    total_records = 0
    preview: list[dict[str, Any]] = []
    last_source_row = 0

    while True:
        batch = db.execute(
            select(DatasetRecord.source_row_number, DatasetRecord.cleaned_data_json)
            .where(
                DatasetRecord.dataset_id == dataset_id,
                DatasetRecord.source_row_number > last_source_row,
            )
            .order_by(DatasetRecord.source_row_number)
            .limit(FEATURE_BATCH_SIZE)
        ).all()
        if not batch:
            break

        for source_row_number, data_json in batch:
            last_source_row = source_row_number
            try:
                row = json.loads(data_json)
            except (json.JSONDecodeError, TypeError) as error:
                raise MalformedFeatureDatasetData from error
            if not isinstance(row, dict):
                raise MalformedFeatureDatasetData
            total_records += 1
            if distribution_limit is not None:
                for field, counts in (
                    ("industry", industry_counts),
                    ("country_region", country_region_counts),
                ):
                    if field in available:
                        normalized, state = _normalized_text(row.get(field))
                        if state == "valid":
                            counts[normalized] += 1
            quality: dict[str, str] = {}
            features: dict[str, Any] = {}
            valid_fields = 0

            if "company_name" in available:
                _, state = _normalized_text(row.get("company_name"))
                quality["company_name"] = state
                if state == "missing":
                    missing_values["company_name"] += 1
                    # The cleaning contract also marks an empty required company name invalid.
                    invalid_values["company_name"] += 1
                elif state == "invalid":
                    invalid_values["company_name"] += 1
                else:
                    valid_fields += 1

            for field in ("industry", "country_region"):
                if field not in available:
                    continue
                normalized, state = _normalized_text(row.get(field))
                quality[field] = state
                features[field] = normalized
                if state == "missing":
                    missing_values[field] += 1
                elif state == "invalid":
                    invalid_values[field] += 1
                else:
                    valid_fields += 1

            if "website" in available:
                value = row.get("website")
                _, state = _normalized_text(value)
                quality["website"] = state
                website_present = isinstance(value, str) and not _is_missing(value)
                features["website_present"] = website_present
                if state == "missing":
                    missing_values["website"] += 1
                elif state == "invalid":
                    invalid_values["website"] += 1
                else:
                    valid_fields += 1
                if website_present:
                    website_present_count += 1

            if "employee_count" in available:
                employee_count, state = _employee_count(row.get("employee_count"))
                quality["employee_count"] = state
                features["employee_count"] = employee_count
                if state == "missing":
                    missing_values["employee_count"] += 1
                elif state == "invalid":
                    invalid_values["employee_count"] += 1
                else:
                    valid_fields += 1
                    employee_count_valid_count += 1
                    employee_count_min = employee_count if employee_count_min is None else min(employee_count_min, employee_count)
                    employee_count_max = employee_count if employee_count_max is None else max(employee_count_max, employee_count)

            if "annual_revenue" in available:
                revenue_text, revenue_amount, state = _annual_revenue(row.get("annual_revenue"))
                quality["annual_revenue"] = state
                features["annual_revenue"] = revenue_text
                if state == "missing":
                    missing_values["annual_revenue"] += 1
                elif state == "invalid":
                    invalid_values["annual_revenue"] += 1
                else:
                    valid_fields += 1
                    revenue_valid_count += 1
                    if revenue_min is None or revenue_amount < revenue_min[0]:
                        revenue_min = (revenue_amount, revenue_text)
                    if revenue_max is None or revenue_amount > revenue_max[0]:
                        revenue_max = (revenue_amount, revenue_text)

            if available:
                completeness_valid_fields += valid_fields
                completeness = valid_fields / len(available)
                features["profile_completeness"] = round(completeness, 6)
                if valid_fields == len(available):
                    complete_records += 1

            if len(preview) < 5:
                preview.append({
                    "source_row_number": source_row_number,
                    "features": features,
                    "quality": quality,
                })

    if total_records != dataset.cleaned_rows:
        raise MalformedFeatureDatasetData

    statistics: dict[str, dict[str, Any]] = {}
    if feature_availability["employee_count"]:
        statistics["employee_count"] = {
            "valid_count": employee_count_valid_count,
            "minimum": employee_count_min,
            "maximum": employee_count_max,
        }
    if feature_availability["annual_revenue"]:
        statistics["annual_revenue"] = {
            "valid_count": revenue_valid_count,
            "minimum": revenue_min[1] if revenue_min else None,
            "maximum": revenue_max[1] if revenue_max else None,
        }
    if feature_availability["website_present"]:
        statistics["website_present"] = {
            "present_count": website_present_count
        }
    if feature_availability["profile_completeness"]:
        denominator = total_records * len(available)
        statistics["profile_completeness"] = {
            "average": round(completeness_valid_fields / denominator, 6) if denominator else None,
            "complete_records": complete_records,
            "fields_available": len(available),
        }

    report = {
        "dataset_id": dataset_id,
        "available_canonical_fields": available_fields,
        "feature_availability": feature_availability,
        "unavailable_features": [name for name, is_available in feature_availability.items() if not is_available],
        "feature_types": {name: type_name for name, type_name in feature_types.items() if feature_availability[name]},
        "total_processed_records": total_records,
        "missing_values": missing_values,
        "invalid_values": invalid_values,
        "aggregate_statistics": statistics,
        "preview": preview,
    }
    if distribution_limit is not None:
        def distribution(field: str, counts: Counter[str]) -> dict[str, Any] | None:
            if field not in available:
                return None
            ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            return {
                "items": [
                    {"value": value, "count": count}
                    for value, count in ordered[:distribution_limit]
                ],
                "distinct_values": len(ordered),
                "omitted_distinct_values": max(0, len(ordered) - distribution_limit),
            }

        employee = report["aggregate_statistics"].get("employee_count")
        revenue = report["aggregate_statistics"].get("annual_revenue")
        website = report["aggregate_statistics"].get("website_present")
        completeness = report["aggregate_statistics"].get("profile_completeness")
        report["analytics"] = {
            "record_counts": {
                "original_rows": dataset.original_rows,
                "retained_rows": total_records,
                "duplicate_rows_removed": dataset.duplicate_rows_removed,
            },
            "available_fields": available_fields,
            "data_quality": {
                "missing_values": missing_values,
                "invalid_values": invalid_values,
            },
            "employee_count": (
                {
                    **employee,
                    "missing_count": missing_values["employee_count"],
                    "invalid_count": invalid_values["employee_count"],
                }
                if employee is not None else None
            ),
            "annual_revenue": (
                {
                    **revenue,
                    "missing_count": missing_values["annual_revenue"],
                    "invalid_count": invalid_values["annual_revenue"],
                }
                if revenue is not None else None
            ),
            "website": (
                {
                    "present_count": website["present_count"],
                    "missing_count": missing_values["website"],
                    "invalid_count": invalid_values["website"],
                }
                if website is not None else None
            ),
            "profile_completeness": completeness,
            "industry_distribution": distribution("industry", industry_counts),
            "country_region_distribution": distribution("country_region", country_region_counts),
        }
    return report


def generate_dataset_analytics(
    db: Session,
    dataset_id: int,
    limit: int = 10,
    *,
    owner_user_id: int | None = None,
) -> dict[str, Any]:
    """Calculate dataset-scoped descriptive analytics in the same bounded record scan."""
    report = generate_dataset_features(
        db,
        dataset_id,
        distribution_limit=limit,
        owner_user_id=owner_user_id,
    )
    return report["analytics"] | {"dataset_id": report["dataset_id"]}
