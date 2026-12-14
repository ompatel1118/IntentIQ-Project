import hashlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker

from app.database.models import Account, AuthRateLimitBucket, AuthSession, Dataset, DatasetRecord, User
from app.database.session import check_database_connection, get_db, initialize_database
from app.main import app


class AuthenticationApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(cls.temp_dir.name) / "auth-api-test.db"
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

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        app.dependency_overrides.clear()
        app.dependency_overrides.update(cls.previous_overrides)
        cls.initialize_patch.stop()
        cls.bootstrap_patch.stop()
        cls.connection_patch.stop()
        cls.rate_key_patch.stop()
        cls.engine.dispose()
        cls.temp_dir.cleanup()

    def setUp(self):
        with self.session_factory() as session:
            session.execute(delete(DatasetRecord))
            session.execute(delete(Dataset))
            session.execute(delete(Account))
            session.execute(delete(AuthSession))
            session.execute(delete(AuthRateLimitBucket))
            session.execute(delete(User))
            session.commit()

    def register(self, email="owner@example.test", name="IntentIQ Owner", password="correct-horse-battery-1"):
        return self.client.post("/auth/register", json={
            "display_name": name,
            "email": email,
            "password": password,
        })

    @staticmethod
    def headers(token):
        return {"Authorization": f"Bearer {token}"}

    def test_registration_hashes_password_and_returns_a_server_session(self):
        response = self.register(email="Owner@Example.test")

        self.assertEqual(response.status_code, 201, response.text)
        payload = response.json()
        self.assertEqual(payload["user"]["email"], "owner@example.test")
        self.assertEqual(payload["token_type"], "bearer")
        self.assertGreater(len(payload["access_token"]), 40)
        self.assertNotIn("password", payload)
        self.assertNotIn("password_hash", payload["user"])
        expires_at = datetime.fromisoformat(payload["expires_at"].replace("Z", "+00:00"))
        self.assertGreater(expires_at, datetime.now(timezone.utc))

        with self.session_factory() as session:
            user = session.scalar(select(User).where(User.email == "owner@example.test"))
            auth_session = session.scalar(select(AuthSession).where(AuthSession.user_id == user.id))
            self.assertTrue(user.password_hash.startswith("$argon2id$"))
            self.assertNotEqual(user.password_hash, "correct-horse-battery-1")
            self.assertEqual(auth_session.token_hash, hashlib.sha256(payload["access_token"].encode()).hexdigest())
            self.assertNotEqual(auth_session.token_hash, payload["access_token"])

        current = self.client.get("/auth/me", headers=self.headers(payload["access_token"]))
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.json()["id"], payload["user"]["id"])

    def test_login_invalid_credentials_duplicate_users_and_password_validation(self):
        registered = self.register()
        self.assertEqual(registered.status_code, 201)

        successful = self.client.post("/auth/login", json={
            "email": " OWNER@EXAMPLE.TEST ",
            "password": "correct-horse-battery-1",
        })
        self.assertEqual(successful.status_code, 200, successful.text)

        wrong_password = self.client.post("/auth/login", json={
            "email": "owner@example.test",
            "password": "incorrect-password",
        })
        unknown_user = self.client.post("/auth/login", json={
            "email": "missing@example.test",
            "password": "incorrect-password",
        })
        self.assertEqual(wrong_password.status_code, 401)
        self.assertEqual(unknown_user.status_code, 401)
        self.assertEqual(wrong_password.json(), unknown_user.json())

        duplicate = self.register(email="OWNER@example.test")
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["detail"]["code"], "email_already_registered")

        weak_password = self.client.post("/auth/register", json={
            "display_name": "Short Pass",
            "email": "short@example.test",
            "password": "short",
        })
        self.assertEqual(weak_password.status_code, 422)

    def test_login_failed_attempt_limit_and_successful_login_resets_email_counter(self):
        registration = self.register(email="limited@example.test")
        self.assertEqual(registration.status_code, 201)

        with patch("app.api.auth.verify_password", return_value=False):
            for _ in range(4):
                response = self.client.post("/auth/login", json={
                    "email": " LIMITED@example.test ",
                    "password": "wrong-password",
                })
                self.assertEqual(response.status_code, 401, response.text)

        success = self.client.post("/auth/login", json={
            "email": "limited@example.test",
            "password": "correct-horse-battery-1",
        })
        self.assertEqual(success.status_code, 200, success.text)

        with patch("app.api.auth.verify_password", return_value=False):
            for _ in range(5):
                response = self.client.post("/auth/login", json={
                    "email": "limited@example.test",
                    "password": "wrong-password",
                })
                self.assertEqual(response.status_code, 401, response.text)
            blocked_again = self.client.post("/auth/login", json={
                "email": "limited@example.test",
                "password": "wrong-password",
            })
        self.assertEqual(blocked_again.status_code, 429)
        self.assertGreater(int(blocked_again.headers["Retry-After"]), 0)

    def test_unknown_email_bucket_is_independent_and_registration_limits_apply(self):
        with patch("app.api.auth.verify_unknown_user_password"):
            for _ in range(5):
                response = self.client.post("/auth/login", json={
                    "email": "unknown-one@example.test",
                    "password": "wrong-password",
                })
                self.assertEqual(response.status_code, 401)
            blocked_email = self.client.post("/auth/login", json={
                "email": "unknown-one@example.test",
                "password": "wrong-password",
            })
            other_email = self.client.post("/auth/login", json={
                "email": "unknown-two@example.test",
                "password": "wrong-password",
            })
        self.assertEqual(blocked_email.status_code, 429)
        self.assertEqual(other_email.status_code, 401)

        repeated_email = "registration-limit@example.test"
        self.assertEqual(self.register(email=repeated_email).status_code, 201)
        self.assertEqual(self.register(email=repeated_email).status_code, 409)
        self.assertEqual(self.register(email=repeated_email).status_code, 409)
        email_limited = self.register(email=repeated_email)
        self.assertEqual(email_limited.status_code, 429)
        self.assertGreater(int(email_limited.headers["Retry-After"]), 0)

    def test_registration_ip_limit_counts_distinct_emails(self):
        for index in range(5):
            response = self.register(email=f"ip-limit-{index}@example.test")
            self.assertEqual(response.status_code, 201, response.text)

        response = self.register(email="ip-limit-final@example.test")
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response.headers["Retry-After"]), 0)

    def test_login_ip_limit_applies_across_distinct_unknown_emails(self):
        with patch("app.api.auth.verify_unknown_user_password"):
            for index in range(30):
                response = self.client.post("/auth/login", json={
                    "email": f"unknown-ip-limit-{index}@example.test",
                    "password": "wrong-password",
                })
                self.assertEqual(response.status_code, 401, response.text)

            blocked = self.client.post("/auth/login", json={
                "email": "another-unknown-ip-limit@example.test",
                "password": "wrong-password",
            })

        self.assertEqual(blocked.status_code, 429)
        self.assertGreater(int(blocked.headers["Retry-After"]), 0)

    def test_all_account_and_dataset_routes_reject_missing_or_invalid_tokens(self):
        account_payload = {"company_name": "Unauthorized Account"}
        csv = {"file": ("records.csv", b"company_name\nHidden\n", "text/csv")}
        requests = [
            self.client.get("/accounts"),
            self.client.post("/accounts", json=account_payload),
            self.client.get("/accounts/1"),
            self.client.put("/accounts/1", json=account_payload),
            self.client.delete("/accounts/1"),
            self.client.post("/datasets/upload", files=csv),
            self.client.post("/datasets/clean", files=csv),
            self.client.post("/datasets", files=csv),
            self.client.get("/datasets"),
            self.client.get("/datasets/1"),
            self.client.get("/datasets/1/records"),
            self.client.get("/datasets/1/features"),
            self.client.get("/datasets/1/analytics"),
            self.client.delete("/datasets/1"),
        ]
        for response in requests:
            with self.subTest(path=response.request.url.path, method=response.request.method):
                self.assertEqual(response.status_code, 401, response.text)
                self.assertEqual(response.json()["detail"]["code"], "authentication_required")

        bad_token = self.client.get("/accounts", headers=self.headers("not-a-session"))
        self.assertEqual(bad_token.status_code, 401)
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_users_cannot_list_read_update_or_delete_each_others_data(self):
        user_a = self.register(email="a@example.test").json()
        token_a = user_a["access_token"]
        account = self.client.post(
            "/accounts",
            headers=self.headers(token_a),
            json={"company_name": "Private A", "website": "https://private-a.example"},
        )
        self.assertEqual(account.status_code, 201, account.text)
        dataset = self.client.post(
            "/datasets",
            headers=self.headers(token_a),
            files={"file": ("private-a.csv", b"company_name,industry\nPrivate A,Technology\n", "text/csv")},
        )
        self.assertEqual(dataset.status_code, 201, dataset.text)

        user_b = self.register(email="b@example.test").json()
        token_b = user_b["access_token"]
        headers_b = self.headers(token_b)
        account_id = account.json()["id"]
        dataset_id = dataset.json()["id"]

        self.assertEqual(self.client.get("/accounts", headers=headers_b).json(), [])
        self.assertEqual(self.client.get("/datasets", headers=headers_b).json()["total"], 0)
        separate_account = self.client.post(
            "/accounts",
            headers=headers_b,
            json={"company_name": "Private B", "website": "https://private-a.example"},
        )
        self.assertEqual(separate_account.status_code, 201, separate_account.text)
        self.assertEqual(self.client.get(f"/accounts/{account_id}", headers=headers_b).status_code, 404)
        self.assertEqual(self.client.put(
            f"/accounts/{account_id}", headers=headers_b, json={"company_name": "Takeover"}
        ).status_code, 404)
        self.assertEqual(self.client.delete(f"/accounts/{account_id}", headers=headers_b).status_code, 404)

        for suffix in ("", "/records", "/features", "/analytics"):
            with self.subTest(dataset_suffix=suffix):
                self.assertEqual(self.client.get(f"/datasets/{dataset_id}{suffix}", headers=headers_b).status_code, 404)
        self.assertEqual(self.client.delete(f"/datasets/{dataset_id}", headers=headers_b).status_code, 404)
        self.assertEqual(self.client.get(f"/datasets/{dataset_id}", headers=self.headers(token_a)).status_code, 200)
        self.assertEqual(self.client.get(f"/accounts/{account_id}", headers=self.headers(token_a)).status_code, 200)

    def test_logout_revokes_session_and_expired_sessions_are_rejected(self):
        registered = self.register().json()
        token = registered["access_token"]
        headers = self.headers(token)
        self.assertEqual(self.client.post("/auth/logout", headers=headers).status_code, 204)
        self.assertEqual(self.client.get("/auth/me", headers=headers).status_code, 401)

        second_token = self.register(email="second@example.test").json()["access_token"]
        token_hash = hashlib.sha256(second_token.encode()).hexdigest()
        with self.session_factory() as session:
            auth_session = session.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash))
            auth_session.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            session.commit()

        expired_response = self.client.get("/accounts", headers=self.headers(second_token))
        self.assertEqual(expired_response.status_code, 401)
        with self.session_factory() as session:
            auth_session = session.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash))
            self.assertIsNotNone(auth_session.revoked_at)


if __name__ == "__main__":
    unittest.main()
