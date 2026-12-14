import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import sessionmaker

from app.database.models import Account
from app.database.session import check_database_connection, get_db, initialize_database
from app.main import app


class AccountApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(cls.temp_dir.name) / "accounts-api-test.db"
        cls.engine = create_engine(
            f"sqlite:///{database_path.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        cls.session_factory = sessionmaker(bind=cls.engine)

        def override_get_db():
            with cls.session_factory() as session:
                yield session

        cls.previous_overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = override_get_db
        cls.initialize_patch = patch(
            "app.main.initialize_database",
            side_effect=lambda: initialize_database(cls.engine),
        )
        cls.connection_patch = patch(
            "app.main.check_database_connection",
            side_effect=lambda: check_database_connection(cls.engine),
        )
        cls.bootstrap_patch = patch("app.main.bootstrap_legacy_owner")
        cls.rate_key_patch = patch.dict(
            "os.environ",
            {"INTENTIQ_RATE_LIMIT_HMAC_KEY": "test-only-rate-limit-hmac-key-0123456789"},
        )
        cls.initialize_patch.start()
        cls.connection_patch.start()
        cls.bootstrap_patch.start()
        cls.rate_key_patch.start()
        cls.client = TestClient(app)
        cls.client.__enter__()
        registration = cls.client.post("/auth/register", json={
            "display_name": "Accounts Test User",
            "email": "accounts-test@example.test",
            "password": "test-password-strong-1",
        })
        if registration.status_code != 201:
            raise AssertionError(registration.text)
        cls.test_user_id = registration.json()["user"]["id"]
        cls.client.headers.update({"Authorization": f"Bearer {registration.json()['access_token']}"})

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        app.dependency_overrides.clear()
        app.dependency_overrides.update(cls.previous_overrides)
        cls.connection_patch.stop()
        cls.bootstrap_patch.stop()
        cls.rate_key_patch.stop()
        cls.initialize_patch.stop()
        cls.engine.dispose()
        cls.temp_dir.cleanup()

    def setUp(self):
        with self.session_factory() as session:
            session.execute(delete(Account))
            session.commit()

    def create_payload(self, **overrides):
        payload = {
            "company_name": "Northstar Analytics",
            "industry": "Technology",
            "website": "https://northstar.example",
            "employee_count": 42,
            "annual_revenue": "1250000.50",
            "country_region": "United States",
        }
        payload.update(overrides)
        return payload

    def create_account(self, **overrides):
        return self.client.post("/accounts", json=self.create_payload(**overrides))

    def test_create_account_returns_201_and_persisted_fields(self):
        response = self.create_account()

        self.assertEqual(response.status_code, 201)
        account = response.json()
        self.assertGreater(account["id"], 0)
        self.assertEqual(account["company_name"], "Northstar Analytics")
        self.assertEqual(Decimal(account["annual_revenue"]), Decimal("1250000.50"))
        self.assertTrue(account["created_at"])
        self.assertTrue(account["updated_at"])

    def test_list_accounts_returns_empty_list_and_then_all_accounts(self):
        self.assertEqual(self.client.get("/accounts").json(), [])

        self.create_account()
        self.create_account(company_name="Contoso Research", website=None)
        response = self.client.get("/accounts")

        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["company_name"] for item in response.json()], [
            "Northstar Analytics",
            "Contoso Research",
        ])

    def test_get_account_and_nonexistent_account(self):
        account_id = self.create_account().json()["id"]

        response = self.client.get(f"/accounts/{account_id}")
        missing = self.client.get("/accounts/99999")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], account_id)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["detail"]["code"], "account_not_found")

    def test_update_account_replaces_fields_and_returns_updated_account(self):
        account_id = self.create_account().json()["id"]
        payload = self.create_payload(
            company_name="Northstar Intelligence",
            industry="Business software",
            website="https://northstar-intelligence.example",
            employee_count=75,
            annual_revenue="2500000.00",
            country_region="Canada",
        )

        response = self.client.put(f"/accounts/{account_id}", json=payload)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["company_name"], "Northstar Intelligence")
        self.assertEqual(response.json()["country_region"], "Canada")
        self.assertEqual(Decimal(response.json()["annual_revenue"]), Decimal("2500000.00"))

        replacement = self.client.put(
            f"/accounts/{account_id}",
            json={"company_name": "Northstar Minimal"},
        )
        self.assertEqual(replacement.status_code, 200)
        self.assertIsNone(replacement.json()["industry"])
        self.assertIsNone(replacement.json()["website"])

    def test_delete_account_returns_204_and_removes_account(self):
        account_id = self.create_account().json()["id"]

        response = self.client.delete(f"/accounts/{account_id}")

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(self.client.get(f"/accounts/{account_id}").status_code, 404)

    def test_update_and_delete_nonexistent_account_return_404(self):
        missing_update = self.client.put("/accounts/99999", json=self.create_payload())
        missing_delete = self.client.delete("/accounts/99999")

        self.assertEqual(missing_update.status_code, 404)
        self.assertEqual(missing_delete.status_code, 404)

    def test_invalid_fields_and_account_ids_return_422(self):
        invalid_payloads = (
            self.create_payload(company_name="   "),
            self.create_payload(employee_count=-1),
            self.create_payload(annual_revenue="-0.01"),
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                self.assertEqual(self.client.post("/accounts", json=payload).status_code, 422)

        missing_name = self.create_payload()
        missing_name.pop("company_name")
        self.assertEqual(self.client.post("/accounts", json=missing_name).status_code, 422)

        self.assertEqual(self.client.get("/accounts/not-an-id").status_code, 422)
        self.assertEqual(self.client.get("/accounts/0").status_code, 422)

    def test_duplicate_website_is_rejected_on_create_and_update(self):
        self.create_account()
        duplicate_create = self.create_account(company_name="Duplicate Account")
        second = self.create_account(
            company_name="Second Account",
            website="https://second.example",
        )
        duplicate_update = self.client.put(
            f"/accounts/{second.json()['id']}",
            json=self.create_payload(company_name="Second Account", website="https://northstar.example"),
        )

        self.assertEqual(duplicate_create.status_code, 409)
        self.assertEqual(duplicate_create.json()["detail"]["code"], "account_conflict")
        self.assertEqual(duplicate_update.status_code, 409)

    def test_health_endpoint_remains_available_with_database_status(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertEqual(response.json()["database"]["status"], "connected")


if __name__ == "__main__":
    unittest.main()
