from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("length(trim(company_name)) > 0", name="ck_accounts_company_name_nonblank"),
        CheckConstraint(
            "employee_count IS NULL OR employee_count >= 0",
            name="ck_accounts_employee_count_nonnegative",
        ),
        CheckConstraint(
            "annual_revenue IS NULL OR annual_revenue >= 0",
            name="ck_accounts_annual_revenue_nonnegative",
        ),
        UniqueConstraint("website", name="uq_accounts_website"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    industry: Mapped[str | None] = mapped_column(String(150), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    employee_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    annual_revenue: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    country_region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class Dataset(Base):
    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint("original_rows >= 0", name="ck_datasets_original_rows_nonnegative"),
        CheckConstraint("cleaned_rows >= 0", name="ck_datasets_cleaned_rows_nonnegative"),
        CheckConstraint("duplicate_rows_removed >= 0", name="ck_datasets_duplicates_nonnegative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    original_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    cleaned_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_rows_removed: Mapped[int] = mapped_column(Integer, nullable=False)
    original_columns: Mapped[int] = mapped_column(Integer, nullable=False)
    cleaned_columns: Mapped[int] = mapped_column(Integer, nullable=False)
    column_mapping_json: Mapped[str] = mapped_column(Text, nullable=False)
    missing_values_json: Mapped[str] = mapped_column(Text, nullable=False)
    invalid_values_json: Mapped[str] = mapped_column(Text, nullable=False)
    cleaning_status: Mapped[str] = mapped_column(String(32), nullable=False)


class DatasetRecord(Base):
    __tablename__ = "dataset_records"
    __table_args__ = (
        UniqueConstraint("dataset_id", "source_row_number", name="uq_dataset_records_source_row"),
        CheckConstraint("source_row_number > 0", name="ck_dataset_records_source_row_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(
        ForeignKey("datasets.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    cleaned_data_json: Mapped[str] = mapped_column(Text, nullable=False)
