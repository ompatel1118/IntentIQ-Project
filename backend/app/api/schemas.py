from datetime import datetime
from decimal import Decimal
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AccountCreate(BaseModel):
    company_name: str = Field(min_length=1, max_length=255)
    industry: str | None = Field(default=None, max_length=150)
    website: str | None = Field(default=None, max_length=255)
    employee_count: int | None = Field(default=None, ge=0)
    annual_revenue: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    country_region: str | None = Field(default=None, max_length=100)

    @field_validator("company_name")
    @classmethod
    def company_name_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Company name cannot be blank.")
        return value

    @field_validator("website")
    @classmethod
    def empty_website_becomes_null(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class AccountUpdate(AccountCreate):
    """Full replacement payload; omitted optional fields are reset to null."""


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_name: str
    industry: str | None
    website: str | None
    employee_count: int | None
    annual_revenue: Decimal | None
    country_region: str | None
    created_at: datetime
    updated_at: datetime


def _normalize_email(value: str) -> str:
    normalized = value.strip().casefold()
    if len(normalized) > 254 or normalized.count("@") != 1:
        raise ValueError("Enter a valid email address.")
    local, domain = normalized.split("@", maxsplit=1)
    labels = domain.split(".")
    if (
        not local
        or len(local) > 64
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+", local)
        or len(labels) < 2
        or any(
            not label
            or len(label) > 63
            or not label[0].isalnum()
            or not label[-1].isalnum()
            or not re.fullmatch(r"[a-z0-9-]+", label)
            for label in labels
        )
    ):
        raise ValueError("Enter a valid email address.")
    return normalized


class AuthRegisterRequest(BaseModel):
    display_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("display_name")
    @classmethod
    def display_name_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 2:
            raise ValueError("Name must contain at least two characters.")
        return normalized

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return _normalize_email(value)


class AuthLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return _normalize_email(value)


class AuthUserRead(BaseModel):
    id: int
    email: str
    display_name: str
    created_at: datetime


class AuthSessionResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user: AuthUserRead


class CsvUploadReport(BaseModel):
    original_filename: str
    rows: int
    columns: int
    column_names: list[str]
    column_types: dict[str, str]
    preview: list[dict[str, str | None]]
    missing_values: dict[str, int]
    duplicate_rows: int


class CsvCleanReport(BaseModel):
    original_rows: int
    cleaned_rows: int
    original_columns: int
    cleaned_columns: int
    duplicate_rows_removed: int
    missing_values: dict[str, int]
    invalid_values: dict[str, int]
    invalid_examples: dict[str, list[dict[str, Any]]]
    column_mapping: dict[str, str]
    status: Literal["completed", "completed_with_errors"]
    preview: list[dict[str, Any]]


class DatasetSummary(BaseModel):
    id: int
    original_filename: str
    created_at: datetime
    original_rows: int
    cleaned_rows: int
    duplicate_rows_removed: int
    original_columns: int
    cleaned_columns: int
    column_mapping: dict[str, str]
    missing_values: dict[str, int]
    invalid_values: dict[str, int]
    status: Literal["completed", "completed_with_errors"]


class DatasetImportResponse(DatasetSummary):
    invalid_examples: dict[str, list[dict[str, Any]]]
    preview: list[dict[str, Any]]


class DatasetListItem(BaseModel):
    id: int
    original_filename: str
    created_at: datetime
    original_rows: int
    cleaned_rows: int
    duplicate_rows_removed: int
    original_columns: int
    cleaned_columns: int
    status: Literal["completed", "completed_with_errors"]


class DatasetListResponse(BaseModel):
    items: list[DatasetListItem]
    total: int
    limit: int
    offset: int


class DatasetRecordRead(BaseModel):
    source_row_number: int
    data: dict[str, Any]


class DatasetRecordsResponse(BaseModel):
    dataset_id: int
    total: int
    limit: int
    offset: int
    records: list[DatasetRecordRead]


class FeaturePreviewRecord(BaseModel):
    source_row_number: int
    features: dict[str, Any]
    quality: dict[str, str]


class FeatureEngineeringResponse(BaseModel):
    dataset_id: int
    available_canonical_fields: list[str]
    feature_availability: dict[str, bool]
    unavailable_features: list[str]
    feature_types: dict[str, str]
    total_processed_records: int
    missing_values: dict[str, int]
    invalid_values: dict[str, int]
    aggregate_statistics: dict[str, dict[str, Any]]
    preview: list[FeaturePreviewRecord]


class DatasetAnalyticsRecordCounts(BaseModel):
    original_rows: int
    retained_rows: int
    duplicate_rows_removed: int


class DatasetAnalyticsQuality(BaseModel):
    missing_values: dict[str, int]
    invalid_values: dict[str, int]


class DatasetAnalyticsNumericStats(BaseModel):
    valid_count: int
    minimum: int | str | None
    maximum: int | str | None
    missing_count: int
    invalid_count: int


class DatasetAnalyticsWebsiteStats(BaseModel):
    present_count: int
    missing_count: int
    invalid_count: int


class DatasetAnalyticsCompleteness(BaseModel):
    average: float | None
    complete_records: int
    fields_available: int


class DatasetAnalyticsCategory(BaseModel):
    value: str
    count: int


class DatasetAnalyticsDistribution(BaseModel):
    items: list[DatasetAnalyticsCategory]
    distinct_values: int
    omitted_distinct_values: int


class DatasetAnalyticsResponse(BaseModel):
    dataset_id: int
    record_counts: DatasetAnalyticsRecordCounts
    available_fields: list[str]
    data_quality: DatasetAnalyticsQuality
    employee_count: DatasetAnalyticsNumericStats | None
    annual_revenue: DatasetAnalyticsNumericStats | None
    website: DatasetAnalyticsWebsiteStats | None
    profile_completeness: DatasetAnalyticsCompleteness | None
    industry_distribution: DatasetAnalyticsDistribution | None
    country_region_distribution: DatasetAnalyticsDistribution | None


class ModelTrainRequest(BaseModel):
    dataset_id: int = Field(gt=0)
    target_column: str = Field(min_length=1, max_length=128)
    algorithm: Literal["logistic_regression", "random_forest", "gradient_boosting"] = "random_forest"
    name: str | None = Field(default=None, max_length=150)

    @field_validator("target_column")
    @classmethod
    def clean_target(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Target column is required.")
        return cleaned

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class ModelMetricsRead(BaseModel):
    evaluation_method: str
    accuracy: float
    precision: float
    recall: float
    f1: float
    roc_auc: float | None
    positive_rate: float
    train_rows: int
    test_rows: int
    confusion_matrix: list[list[int]]
    feature_importance: list[dict[str, Any]]


class TrainedModelRead(BaseModel):
    id: int
    dataset_id: int | None
    name: str
    algorithm: str
    target_column: str
    feature_columns: list[str]
    metrics: ModelMetricsRead
    limitations: list[str]
    training_rows: int
    created_at: datetime


class ShapFactorRead(BaseModel):
    feature: str
    value: Any
    shap_value: float
    direction: Literal["positive", "negative"]


class RankedPredictionRead(BaseModel):
    rank: int
    entity_id: int
    company_name: str
    industry: str | None
    country_region: str | None
    intent_probability: float
    intent_score: int
    priority_tier: Literal["High", "Medium", "Low"]
    top_drivers: list[ShapFactorRead]
    recommendations: list[str]


class PredictionBatchResponse(BaseModel):
    model_id: int
    model_name: str
    algorithm: str
    source_type: Literal["dataset", "accounts"]
    source_id: int | None
    total_scored: int
    tier_counts: dict[str, int]
    predictions: list[RankedPredictionRead]


class DemoSeedResponse(BaseModel):
    accounts_created: int
    datasets_created: list[str]
    message: str
