import os
from collections.abc import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.config import load_backend_environment
from app.database.base import Base

load_backend_environment()
DATABASE_URL = os.getenv("INTENTIQ_DATABASE_URL", "sqlite:///./intentiq.db")

if not DATABASE_URL.startswith("sqlite:"):
    raise ValueError("INTENTIQ_DATABASE_URL must use SQLite.")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _enable_foreign_keys(connection, _record) -> None:
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def _add_ownership_columns(target_engine: Engine) -> None:
    """Add nullable owner references to existing tables without changing their rows."""
    with target_engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            tables = {
                row[0]
                for row in connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                )
            }
            for table_name in ("accounts", "datasets"):
                if table_name not in tables:
                    continue
                columns = {
                    row[1]
                    for row in connection.exec_driver_sql(f"PRAGMA table_info({table_name})")
                }
                if table_name == "accounts" and _has_legacy_website_unique(connection):
                    _rebuild_accounts_for_user_scoped_website(connection, columns)
                    columns.add("owner_user_id")
                if "owner_user_id" not in columns:
                    connection.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN owner_user_id INTEGER REFERENCES users(id)")
                    )
                connection.execute(
                    text(f"CREATE INDEX IF NOT EXISTS ix_{table_name}_owner_user_id ON {table_name}(owner_user_id)")
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise


def _has_legacy_website_unique(connection) -> bool:
    for index in connection.exec_driver_sql("PRAGMA index_list(accounts)"):
        if not index[2]:
            continue
        index_name = index[1].replace("'", "''")
        indexed_columns = [
            column[2]
            for column in connection.exec_driver_sql(f"PRAGMA index_info('{index_name}')")
        ]
        if indexed_columns == ["website"]:
            return True
    return False


def _rebuild_accounts_for_user_scoped_website(connection, columns: set[str]) -> None:
    expected_columns = {
        "id", "company_name", "industry", "website", "employee_count",
        "annual_revenue", "country_region", "created_at", "updated_at",
    }
    if "owner_user_id" in columns:
        expected_columns.add("owner_user_id")
    if columns != expected_columns:
        raise RuntimeError(
            "The accounts table has an unsupported custom schema; back it up and migrate it manually before enabling authentication."
        )

    owner_expression = "owner_user_id" if "owner_user_id" in columns else "NULL"
    connection.exec_driver_sql("""
        CREATE TABLE accounts_auth_migration (
            id INTEGER NOT NULL PRIMARY KEY,
            company_name VARCHAR(255) NOT NULL,
            industry VARCHAR(150),
            website VARCHAR(255),
            employee_count INTEGER,
            annual_revenue NUMERIC(18, 2),
            country_region VARCHAR(100),
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            owner_user_id INTEGER REFERENCES users(id) ON DELETE RESTRICT,
            CONSTRAINT ck_accounts_company_name_nonblank CHECK (length(trim(company_name)) > 0),
            CONSTRAINT ck_accounts_employee_count_nonnegative CHECK (employee_count IS NULL OR employee_count >= 0),
            CONSTRAINT ck_accounts_annual_revenue_nonnegative CHECK (annual_revenue IS NULL OR annual_revenue >= 0),
            CONSTRAINT uq_accounts_owner_website UNIQUE (owner_user_id, website)
        )
    """)
    connection.exec_driver_sql(f"""
        INSERT INTO accounts_auth_migration (
            id, company_name, industry, website, employee_count, annual_revenue,
            country_region, created_at, updated_at, owner_user_id
        )
        SELECT id, company_name, industry, website, employee_count, annual_revenue,
            country_region, created_at, updated_at, {owner_expression}
        FROM accounts
    """)
    connection.exec_driver_sql("DROP TABLE accounts")
    connection.exec_driver_sql("ALTER TABLE accounts_auth_migration RENAME TO accounts")


def initialize_database(target_engine: Engine = engine) -> None:
    """Create new tables and safely add nullable ownership columns to existing SQLite tables."""
    from app.database import models  # noqa: F401 - registers models with Base.metadata

    if target_engine.dialect.name == "sqlite" and not event.contains(
        target_engine, "connect", _enable_foreign_keys
    ):
        event.listen(target_engine, "connect", _enable_foreign_keys)
    Base.metadata.create_all(bind=target_engine)
    _add_ownership_columns(target_engine)


def check_database_connection(target_engine: Engine = engine) -> bool:
    """Return whether the configured database can answer a simple query."""
    try:
        with target_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False


def get_db() -> Generator[Session, None, None]:
    """Provide a request-scoped session and always close it afterward."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
