import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
import os
import sqlite3
from unittest.mock import patch

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database.models import Account, Dataset, DatasetRecord, User
from app.database.session import check_database_connection, get_db, initialize_database
from app.main import health_check


class DatabaseFoundationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temp_dir.name) / "accounts-test.db"
        self.engine = create_engine(
            f"sqlite:///{database_path.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        self.Session = sessionmaker(bind=self.engine)
        initialize_database(self.engine)

    def tearDown(self):
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_initialization_is_repeatable_and_creates_account_table(self):
        initialize_database(self.engine)

        table_names = inspect(self.engine).get_table_names()
        self.assertIn("accounts", table_names)
        self.assertIn("datasets", table_names)
        self.assertIn("dataset_records", table_names)
        self.assertIn("auth_rate_limit_buckets", table_names)
        self.assertTrue(check_database_connection(self.engine))

    def test_database_dependency_yields_and_closes_a_session(self):
        session = self.Session()
        with (
            patch("app.database.session.SessionLocal", return_value=session),
            patch.object(session, "close", wraps=session.close) as close_session,
        ):
            dependency = get_db()
            self.assertIs(next(dependency), session)
            dependency.close()

        close_session.assert_called_once()

    def test_account_can_be_inserted_and_retrieved(self):
        with self.Session() as session:
            account = Account(
                company_name="Example Systems",
                industry="Technology",
                website="https://example.test",
                employee_count=42,
                annual_revenue=Decimal("1250000.50"),
                country_region="United States",
            )
            session.add(account)
            session.commit()
            account_id = account.id

        with self.Session() as session:
            saved = session.get(Account, account_id)

        self.assertIsNotNone(saved)
        self.assertEqual(saved.company_name, "Example Systems")
        self.assertEqual(saved.annual_revenue, Decimal("1250000.50"))
        self.assertIsNotNone(saved.created_at)
        self.assertIsNotNone(saved.updated_at)

    def test_optional_business_fields_may_be_null(self):
        with self.Session() as session:
            account = Account(company_name="Name Only Ltd")
            session.add(account)
            session.commit()
            account_id = account.id

        with self.Session() as session:
            saved = session.get(Account, account_id)
            self.assertIsNone(saved.website)
            self.assertIsNone(saved.employee_count)
            self.assertIsNone(saved.annual_revenue)

    def test_invalid_account_values_are_rejected(self):
        invalid_accounts = (
            Account(company_name=None),
            Account(company_name=""),
            Account(company_name="Negative Staff", employee_count=-1),
            Account(company_name="Negative Revenue", annual_revenue=Decimal("-0.01")),
        )
        for account in invalid_accounts:
            with self.subTest(account=account.company_name):
                with self.Session() as session:
                    session.add(account)
                    with self.assertRaises(IntegrityError):
                        session.commit()
                    session.rollback()

    def test_health_response_reports_database_status_without_details(self):
        with patch("app.main.check_database_connection", return_value=False):
            response = health_check()

        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["database"]["status"], "unavailable")
        self.assertNotIn("error", response)

    def test_duplicate_website_is_rejected_but_null_websites_are_allowed(self):
        with self.Session() as session:
            owner = User(email="website-owner@example.test", display_name="Owner", password_hash="test-hash")
            session.add(owner)
            session.flush()
            session.add_all(
                [
                    Account(company_name="First", website="https://same.test", owner_user_id=owner.id),
                    Account(company_name="Second", website="https://same.test", owner_user_id=owner.id),
                ]
            )
            with self.assertRaises(IntegrityError):
                session.commit()
            session.rollback()

        with self.Session() as session:
            first_owner = User(email="first@example.test", display_name="First", password_hash="test-hash")
            second_owner = User(email="second@example.test", display_name="Second", password_hash="test-hash")
            session.add_all([first_owner, second_owner])
            session.flush()
            session.add_all([
                Account(company_name="Third", website="https://same.test", owner_user_id=first_owner.id),
                Account(company_name="Fourth", website="https://same.test", owner_user_id=second_owner.id),
                Account(company_name="Fifth"),
            ])
            session.commit()

    def test_connection_check_reports_unavailable_database_without_details(self):
        missing_directory = Path(self.temp_dir.name) / "missing" / "unavailable.db"
        unavailable_engine = create_engine(f"sqlite:///{missing_directory.as_posix()}")
        try:
            self.assertFalse(check_database_connection(unavailable_engine))
        finally:
            unavailable_engine.dispose()

    def test_existing_sqlite_rows_survive_ownership_migration_and_can_be_claimed_explicitly(self):
        self.engine.dispose()
        self.temp_dir.cleanup()
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temp_dir.name) / "legacy-auth-migration.db"
        connection = sqlite3.connect(database_path)
        connection.executescript("""
            CREATE TABLE accounts (
                id INTEGER PRIMARY KEY,
                company_name VARCHAR(255) NOT NULL,
                industry VARCHAR(150),
                website VARCHAR(255) UNIQUE,
                employee_count INTEGER,
                annual_revenue NUMERIC(18, 2),
                country_region VARCHAR(100),
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT ck_accounts_company_name_nonblank CHECK (length(trim(company_name)) > 0),
                CONSTRAINT ck_accounts_employee_count_nonnegative CHECK (employee_count IS NULL OR employee_count >= 0),
                CONSTRAINT ck_accounts_annual_revenue_nonnegative CHECK (annual_revenue IS NULL OR annual_revenue >= 0)
            );
            CREATE TABLE datasets (
                id INTEGER PRIMARY KEY,
                original_filename VARCHAR(255) NOT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                original_rows INTEGER NOT NULL,
                cleaned_rows INTEGER NOT NULL,
                duplicate_rows_removed INTEGER NOT NULL,
                original_columns INTEGER NOT NULL,
                cleaned_columns INTEGER NOT NULL,
                column_mapping_json TEXT NOT NULL,
                missing_values_json TEXT NOT NULL,
                invalid_values_json TEXT NOT NULL,
                cleaning_status VARCHAR(32) NOT NULL
            );
            CREATE TABLE dataset_records (
                id INTEGER PRIMARY KEY,
                dataset_id INTEGER NOT NULL REFERENCES datasets(id),
                source_row_number INTEGER NOT NULL,
                cleaned_data_json TEXT NOT NULL,
                CONSTRAINT uq_dataset_records_source_row UNIQUE(dataset_id, source_row_number),
                CONSTRAINT ck_dataset_records_source_row_positive CHECK(source_row_number > 0)
            );
            INSERT INTO accounts (id, company_name, website, employee_count, annual_revenue)
                VALUES (41, 'Legacy Account', 'https://legacy.example', 7, 1234.50);
            INSERT INTO datasets (id, original_filename, original_rows, cleaned_rows, duplicate_rows_removed,
                original_columns, cleaned_columns, column_mapping_json, missing_values_json, invalid_values_json, cleaning_status)
                VALUES (51, 'legacy.csv', 1, 1, 0, 1, 1, '{"Company":"company_name"}', '{}', '{}', 'completed');
            INSERT INTO dataset_records (id, dataset_id, source_row_number, cleaned_data_json)
                VALUES (61, 51, 1, '{"company_name":"Legacy Company"}');
        """)
        connection.commit()
        connection.close()

        self.engine = create_engine(
            f"sqlite:///{database_path.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        self.Session = sessionmaker(bind=self.engine)
        initialize_database(self.engine)

        with self.Session() as session:
            legacy_account = session.get(Account, 41)
            legacy_dataset = session.get(Dataset, 51)
            legacy_record = session.get(DatasetRecord, 61)
            self.assertEqual(legacy_account.company_name, "Legacy Account")
            self.assertIsNone(legacy_account.owner_user_id)
            self.assertEqual(legacy_dataset.original_filename, "legacy.csv")
            self.assertIsNone(legacy_dataset.owner_user_id)
            self.assertEqual(legacy_record.cleaned_data_json, '{"company_name":"Legacy Company"}')

        from app.services import authentication
        with (
            patch.object(authentication, "SessionLocal", self.Session),
            patch.dict(os.environ, {
                "INTENTIQ_BOOTSTRAP_EMAIL": "legacy-owner@example.test",
                "INTENTIQ_BOOTSTRAP_PASSWORD": "legacy-bootstrap-password-1",
            }),
        ):
            authentication.bootstrap_legacy_owner()

        with self.Session() as session:
            owner = session.scalar(select(User).where(User.email == "legacy-owner@example.test"))
            legacy_account = session.get(Account, 41)
            legacy_dataset = session.get(Dataset, 51)
            self.assertIsNotNone(owner)
            self.assertEqual(legacy_account.owner_user_id, owner.id)
            self.assertEqual(legacy_dataset.owner_user_id, owner.id)
            self.assertEqual(session.get(DatasetRecord, 61).dataset_id, 51)


if __name__ == "__main__":
    unittest.main()
