import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database.models import Account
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
            session.add_all(
                [
                    Account(company_name="First", website="https://same.test"),
                    Account(company_name="Second", website="https://same.test"),
                ]
            )
            with self.assertRaises(IntegrityError):
                session.commit()
            session.rollback()

        with self.Session() as session:
            session.add_all([Account(company_name="Third"), Account(company_name="Fourth")])
            session.commit()

    def test_connection_check_reports_unavailable_database_without_details(self):
        missing_directory = Path(self.temp_dir.name) / "missing" / "unavailable.db"
        unavailable_engine = create_engine(f"sqlite:///{missing_directory.as_posix()}")
        try:
            self.assertFalse(check_database_connection(unavailable_engine))
        finally:
            unavailable_engine.dispose()


if __name__ == "__main__":
    unittest.main()
