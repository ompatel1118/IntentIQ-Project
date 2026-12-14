import os
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main as app_main
from app.database.session import get_db, initialize_database
from app.services.authentication import hash_password
from app.database.models import User


class MlAndDemoApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_ml.db"
        self.model_dir = Path(self.temp_dir.name) / "models"
        os.environ["INTENTIQ_MODEL_DIR"] = str(self.model_dir)
        os.environ.setdefault("INTENTIQ_RATE_LIMIT_HMAC_KEY", "test-hmac-key-at-least-32-bytes-long-1234")

        self.engine = create_engine(f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False})
        initialize_database(self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)

        def override_get_db():
            db = self.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app_main.app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app_main.app)

    def tearDown(self) -> None:
        app_main.app.dependency_overrides.clear()
        self.engine.dispose()
        os.environ.pop("INTENTIQ_MODEL_DIR", None)
        self.temp_dir.cleanup()

    def _register_user(self, email: str, name: str = "Analyst") -> dict:
        resp = self.client.post(
            "/auth/register",
            json={"display_name": name, "email": email, "password": "StrongPassword123!"},
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        return resp.json()

    def _auth_headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_security_headers_and_auth_cache_control(self) -> None:
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(health.headers.get("x-frame-options"), "DENY")
        self.assertEqual(health.headers.get("referrer-policy"), "strict-origin-when-cross-origin")

        me = self.client.get("/auth/me")
        self.assertEqual(me.status_code, 401)
        self.assertEqual(me.headers.get("cache-control"), "no-store")

    def test_demo_seed_ml_train_shap_predict_and_isolation(self) -> None:
        u1 = self._register_user("owner1@example.com", "Owner One")
        u2 = self._register_user("owner2@example.com", "Owner Two")
        h1 = self._auth_headers(u1["access_token"])
        h2 = self._auth_headers(u2["access_token"])

        # Seed demo workspace for user 1
        seed_resp = self.client.post("/demo/seed", headers=h1)
        self.assertEqual(seed_resp.status_code, 200, seed_resp.text)
        seed_data = seed_resp.json()
        self.assertEqual(seed_data["accounts_created"], 8)
        self.assertEqual(len(seed_data["datasets_created"]), 2)

        # Idempotent re-seed creates 0 duplicates
        seed_again = self.client.post("/demo/seed", headers=h1)
        self.assertEqual(seed_again.status_code, 200)
        self.assertEqual(seed_again.json()["accounts_created"], 0)
        self.assertEqual(seed_again.json()["datasets_created"], [])

        # Locate datasets
        datasets = self.client.get("/datasets", headers=h1).json()["items"]
        train_ds = next(d for d in datasets if d["original_filename"] == "b2b_intent_signals_demo.csv")
        target_ds = next(d for d in datasets if d["original_filename"] == "q4_target_accounts_demo.csv")

        # Train RandomForest model
        train_resp = self.client.post(
            "/ml/train",
            headers=h1,
            json={
                "dataset_id": train_ds["id"],
                "target_column": "converted",
                "algorithm": "random_forest",
                "name": "Q4 Intent Classifier",
            },
        )
        self.assertEqual(train_resp.status_code, 201, train_resp.text)
        model = train_resp.json()
        self.assertEqual(model["training_rows"], 120)
        self.assertIn("accuracy", model["metrics"])
        self.assertIsNotNone(model["metrics"]["roc_auc"])
        self.assertGreater(len(model["metrics"]["feature_importance"]), 0)
        self.assertGreater(len(model["limitations"]), 0)

        # Score target dataset with SHAP explanations & recommendations
        pred_ds_resp = self.client.post(
            f"/ml/models/{model['id']}/predict/dataset/{target_ds['id']}",
            headers=h1,
        )
        self.assertEqual(pred_ds_resp.status_code, 200, pred_ds_resp.text)
        pred_ds = pred_ds_resp.json()
        self.assertEqual(pred_ds["total_scored"], 25)
        self.assertEqual(pred_ds["predictions"][0]["rank"], 1)
        # Sorted descending by probability
        probs = [p["intent_probability"] for p in pred_ds["predictions"]]
        self.assertEqual(probs, sorted(probs, reverse=True))
        self.assertGreater(len(pred_ds["predictions"][0]["top_drivers"]), 0)
        self.assertGreater(len(pred_ds["predictions"][0]["recommendations"]), 0)

        # Score user 1 accounts
        pred_acc_resp = self.client.post(f"/ml/models/{model['id']}/predict/accounts", headers=h1)
        self.assertEqual(pred_acc_resp.status_code, 200, pred_acc_resp.text)
        self.assertEqual(pred_acc_resp.json()["total_scored"], 8)

        # User 2 cannot access or delete user 1's model
        self.assertEqual(self.client.get("/ml/models", headers=h2).json(), [])
        self.assertEqual(
            self.client.post(f"/ml/models/{model['id']}/predict/accounts", headers=h2).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(f"/ml/models/{model['id']}", headers=h2).status_code,
            404,
        )

        # User 1 deletes model
        self.assertEqual(self.client.delete(f"/ml/models/{model['id']}", headers=h1).status_code, 204)
        self.assertEqual(self.client.get("/ml/models", headers=h1).json(), [])

    def test_ml_validation_rejects_missing_target_and_non_binary(self) -> None:
        u1 = self._register_user("mlval@example.com", "ML Validator")
        h1 = self._auth_headers(u1["access_token"])
        self.client.post("/demo/seed", headers=h1)
        datasets = self.client.get("/datasets", headers=h1).json()["items"]
        train_ds = next(d for d in datasets if d["original_filename"] == "b2b_intent_signals_demo.csv")

        missing_target = self.client.post(
            "/ml/train",
            headers=h1,
            json={"dataset_id": train_ds["id"], "target_column": "nonexistent_col", "algorithm": "logistic_regression"},
        )
        self.assertEqual(missing_target.status_code, 422)

        non_binary = self.client.post(
            "/ml/train",
            headers=h1,
            json={"dataset_id": train_ds["id"], "target_column": "industry", "algorithm": "logistic_regression"},
        )
        self.assertEqual(non_binary.status_code, 422)
