import tempfile
import unittest
import asyncio
import csv
import threading
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from fastapi import HTTPException
from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.database.models import Account, Dataset, DatasetRecord
from app.database.session import check_database_connection, get_db, initialize_database
from app.api.datasets import READ_CHUNK_BYTES, upload_dataset
from app.main import DatasetRequestSizeLimit, MAX_UPLOAD_REQUEST_BYTES, app
from app.services.csv_inspection import MAX_COLUMNS, MAX_FIELD_CHARS, MAX_UPLOAD_BYTES
from app.services.data_cleaning import MAX_EMPLOYEE_COUNT, clean_csv, normalize_column_name
import app.services.dataset_storage as dataset_storage


class DatasetUploadApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(cls.temp_dir.name) / "dataset-api-test.db"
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
            "display_name": "Dataset Test User",
            "email": "datasets-test@example.test",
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
            session.execute(delete(DatasetRecord))
            session.execute(delete(Dataset))
            session.execute(delete(Account))
            session.commit()

    def upload(self, content, filename="accounts.csv", content_type="text/csv"):
        return self.client.post(
            "/datasets/upload",
            files={"file": (filename, content, content_type)},
        )

    def import_dataset(self, content, filename="accounts.csv"):
        return self.client.post(
            "/datasets",
            files={"file": (filename, content, "text/csv")},
        )

    def assert_upload_error(self, response, status_code, error_code):
        self.assertEqual(response.status_code, status_code)
        self.assertEqual(response.json()["detail"]["code"], error_code)

    def test_valid_csv_returns_summary_types_and_first_five_rows(self):
        content = (
            "company_name,employees,revenue,active,notes\n"
            "Acme,42,10.50,true,\n"
            "Beta,7,2.00,false,growing\n"
            "Cedar,12,4.25,true,steady\n"
            "Delta,5,1.00,false,small\n"
            "Elm,30,8.00,true,large\n"
            "Fjord,8,3.00,false,last row\n"
        ).encode("utf-8")

        response = self.upload(content, content_type="application/octet-stream")

        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertEqual(report["original_filename"], "accounts.csv")
        self.assertEqual(report["rows"], 6)
        self.assertEqual(report["columns"], 5)
        self.assertEqual(report["column_names"], ["company_name", "employees", "revenue", "active", "notes"])
        self.assertEqual(report["column_types"], {
            "company_name": "string",
            "employees": "integer",
            "revenue": "number",
            "active": "boolean",
            "notes": "string",
        })
        self.assertEqual(len(report["preview"]), 5)
        self.assertEqual(report["preview"][0]["company_name"], "Acme")
        self.assertIsNone(report["preview"][0]["notes"])
        self.assertNotIn("Fjord", str(report["preview"]))
        self.assertEqual(report["missing_values"]["notes"], 1)
        self.assertEqual(report["duplicate_rows"], 0)
        self.assertEqual(self.client.get("/accounts").json(), [])

    def test_clean_api_normalizes_columns_values_and_reports_mapping(self):
        content = (
            '" Company Name ",Employee-Count,Annual Revenue,Website,Custom Field\n'
            '" Acme Inc ",0007,001.2300," https://example.com "," retained "\n'
            '" Acme Inc ",0007,001.2300," https://example.com "," retained "\n'
            'Acme Inc,7,001.2300,https://example.com,retained\n'
            '   ,-1,not-money, site ,null\n'
        ).encode()

        response = self.client.post(
            "/datasets/clean",
            files={"file": ("accounts.csv", content, "text/csv")},
        )

        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["original_rows"], 4)
        self.assertEqual(report["cleaned_rows"], 2)
        self.assertEqual(report["duplicate_rows_removed"], 2)
        self.assertEqual(report["column_mapping"], {
            " Company Name ": "company_name",
            "Employee-Count": "employee_count",
            "Annual Revenue": "annual_revenue",
            "Website": "website",
            "Custom Field": "custom_field",
        })
        self.assertEqual(report["missing_values"]["custom_field"], 1)
        self.assertEqual(report["invalid_values"]["company_name"], 1)
        self.assertEqual(report["invalid_values"]["employee_count"], 1)
        self.assertEqual(report["invalid_values"]["annual_revenue"], 1)
        self.assertEqual(report["status"], "completed_with_errors")
        self.assertEqual(report["preview"][0], {
            "company_name": "Acme Inc",
            "employee_count": 7,
            "annual_revenue": "001.2300",
            "website": "https://example.com",
            "custom_field": "retained",
        })
        self.assertIsNone(report["preview"][1]["company_name"])
        self.assertEqual(report["preview"][1]["employee_count"], "-1")
        self.assertEqual(report["preview"][1]["annual_revenue"], "not-money")
        self.assertIn("row_number", report["invalid_examples"]["employee_count"][0])
        self.assertEqual(self.client.get("/accounts").json(), [])

    def test_column_normalization_handles_spaces_hyphens_and_repeated_underscores(self):
        self.assertEqual(normalize_column_name(" Annual--Revenue__ "), "annual_revenue_")

    def test_normalized_column_collisions_are_rejected(self):
        response = self.client.post(
            "/datasets/clean",
            files={"file": ("accounts.csv", b"Company Name,company-name\nAcme,Other\n", "text/csv")},
        )
        self.assert_upload_error(response, 422, "normalized_column_collision")

    def test_cleaning_preserves_unknown_columns_and_trims_text_conservatively(self):
        report = clean_csv(
            b"company_name,website,country,region,custom\n Acme , www.example.com , US , west , NA \n",
            "input.csv",
        )
        record = report["preview"][0]
        self.assertEqual(record["website"], "www.example.com")
        self.assertEqual(record["country"], "US")
        self.assertEqual(record["region"], "west")
        self.assertEqual(record["custom"], "NA")

    def test_cleaning_does_not_require_optional_account_columns(self):
        report = clean_csv(b"Account Tier,External ID\n Gold ,X-17\n", "input.csv")
        self.assertEqual(report["column_mapping"], {"Account Tier": "account_tier", "External ID": "external_id"})
        self.assertEqual(report["preview"], [{"account_tier": "Gold", "external_id": "X-17"}])
        self.assertEqual(report["status"], "completed")

    def test_annual_revenue_validation_preserves_high_precision_source_text(self):
        amount = "123456789012345678901234567890.123456789"
        report = clean_csv(f"company_name,annual_revenue\nAcme,{amount}\n".encode(), "input.csv")
        self.assertEqual(report["preview"][0]["annual_revenue"], amount)
        self.assertEqual(report["invalid_values"]["annual_revenue"], 0)

    def test_negative_annual_revenue_is_reported_and_preserved(self):
        report = clean_csv(b"company_name,annual_revenue\nAcme,-12.50\n", "input.csv")
        self.assertEqual(report["invalid_values"]["annual_revenue"], 1)
        self.assertEqual(report["preview"][0]["annual_revenue"], "-12.50")
        self.assertEqual(report["status"], "completed_with_errors")

    def test_fractional_employee_count_is_reported_and_preserved(self):
        report = clean_csv(b"company_name,employee_count\nAcme,12.5\n", "input.csv")
        self.assertEqual(report["invalid_values"]["employee_count"], 1)
        self.assertEqual(report["preview"][0]["employee_count"], "12.5")
        self.assertEqual(report["invalid_examples"]["employee_count"][0]["reason"], "must be a whole number")

    def test_employee_count_uses_sqlite_integer_range_and_bounded_conversion(self):
        huge = "9" * 100_000
        content = (
            f"company_name,employee_count\nBoundary,{MAX_EMPLOYEE_COUNT}\n"
            f"TooLarge,{MAX_EMPLOYEE_COUNT + 1}\nHuge,{huge}\nLeadingZeros,{('0' * 5000) + '7'}\n"
        ).encode()
        report = clean_csv(content, "input.csv")
        self.assertEqual(report["invalid_values"]["employee_count"], 2)
        self.assertEqual(report["preview"][0]["employee_count"], MAX_EMPLOYEE_COUNT)
        self.assertIsInstance(report["preview"][1]["employee_count"], str)
        self.assertEqual(report["preview"][3]["employee_count"], 7)
        self.assertIn("SQLite integer range", report["invalid_examples"]["employee_count"][0]["reason"])

    def test_nan_revenue_is_a_documented_missing_marker(self):
        report = clean_csv(b"company_name,annual_revenue\nAcme,NaN\n", "input.csv")
        self.assertEqual(report["missing_values"]["annual_revenue"], 1)
        self.assertEqual(report["invalid_values"]["annual_revenue"], 0)
        self.assertIsNone(report["preview"][0]["annual_revenue"])
        self.assertEqual(report["status"], "completed")

    def test_positive_and_negative_infinity_revenue_are_invalid(self):
        report = clean_csv(
            b"company_name,annual_revenue\nPositive,Infinity\nNegative,-Infinity\n",
            "input.csv",
        )
        self.assertEqual(report["invalid_values"]["annual_revenue"], 2)
        self.assertEqual(report["preview"][0]["annual_revenue"], "Infinity")
        self.assertEqual(report["preview"][1]["annual_revenue"], "-Infinity")

    def test_rows_equal_after_missing_value_normalization_are_duplicates(self):
        report = clean_csv(
            b"company_name,notes\nAcme,\nAcme,null\nAcme,N/A\n",
            "input.csv",
        )
        self.assertEqual(report["original_rows"], 3)
        self.assertEqual(report["cleaned_rows"], 1)
        self.assertEqual(report["duplicate_rows_removed"], 2)
        self.assertEqual(report["missing_values"]["notes"], 1)

    def test_multiple_distinct_and_repeated_invalid_records_are_counted(self):
        report = clean_csv(
            b"company_name,employee_count,annual_revenue\n"
            b" ,1.5,bad\n"
            b" ,1.5,bad\n"
            b"Acme,-2,Infinity\n",
            "input.csv",
        )
        self.assertEqual(report["original_rows"], 3)
        self.assertEqual(report["cleaned_rows"], 2)
        self.assertEqual(report["duplicate_rows_removed"], 1)
        self.assertEqual(report["invalid_values"], {
            "company_name": 1,
            "employee_count": 2,
            "annual_revenue": 2,
        })
        self.assertEqual(report["status"], "completed_with_errors")

    def test_all_duplicate_records_leave_first_cleaned_record(self):
        report = clean_csv(b"company_name\nAcme\nAcme\nAcme\n", "input.csv")
        self.assertEqual(report["original_rows"], 3)
        self.assertEqual(report["cleaned_rows"], 1)
        self.assertEqual(report["duplicate_rows_removed"], 2)
        self.assertEqual(report["preview"], [{"company_name": "Acme"}])

    def test_unicode_business_values_are_preserved(self):
        report = clean_csv("company_name,industry\n Société 東京 , テクノロジー \n".encode(), "input.csv")
        self.assertEqual(report["preview"], [{"company_name": "Société 東京", "industry": "テクノロジー"}])

    def test_clean_endpoint_reports_malformed_csv_and_invalid_encoding(self):
        malformed = self.client.post(
            "/datasets/clean",
            files={"file": ("input.csv", b'company_name\n"Acme\n', "text/csv")},
        )
        invalid_encoding = self.client.post(
            "/datasets/clean",
            files={"file": ("input.csv", b"company_name\n\xff\n", "text/csv")},
        )
        self.assert_upload_error(malformed, 400, "malformed_csv")
        self.assert_upload_error(invalid_encoding, 400, "invalid_encoding")

    def test_cleaning_sqlite_index_closes_after_csv_failure(self):
        import app.services.data_cleaning as cleaning_service

        original_connect = cleaning_service.sqlite3.connect
        connections = []

        class TrackedConnection:
            def __init__(self, connection):
                self.connection = connection
                self.closed = False

            def execute(self, *args, **kwargs):
                return self.connection.execute(*args, **kwargs)

            def close(self):
                self.closed = True
                self.connection.close()

        def tracked_connect(*args, **kwargs):
            connection = TrackedConnection(original_connect(*args, **kwargs))
            connections.append(connection)
            return connection

        with patch("app.services.data_cleaning.sqlite3.connect", side_effect=tracked_connect):
            response = self.client.post(
                "/datasets/clean",
                files={"file": ("input.csv", b"company_name,industry\nAcme,Tech\nBroken\n", "text/csv")},
            )
        self.assert_upload_error(response, 400, "malformed_csv")
        self.assertEqual(len(connections), 1)
        self.assertTrue(connections[0].closed)

    def test_concurrent_cleaning_restores_shared_csv_field_limit(self):
        original_limit = csv.field_size_limit()
        payloads = [f"company_name,notes\nCompany {index},{'x' * 100_000}\n".encode() for index in range(4)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            reports = list(executor.map(lambda data: clean_csv(data, "input.csv"), payloads))
        self.assertEqual([report["cleaned_rows"] for report in reports], [1, 1, 1, 1])
        self.assertEqual(csv.field_size_limit(), original_limit)

    def test_cleaning_rejects_empty_and_header_only_csv(self):
        for content in (b"", b"company_name,industry\n"):
            response = self.client.post(
                "/datasets/clean",
                files={"file": ("accounts.csv", content, "text/csv")},
            )
            self.assertIn(response.status_code, {400})

    def test_cleaned_preview_is_limited_to_five_rows(self):
        content = "company_name\n" + "\n".join(f"Company {index}" for index in range(7)) + "\n"
        report = clean_csv(content.encode(), "accounts.csv")
        self.assertEqual(report["cleaned_rows"], 7)
        self.assertEqual(len(report["preview"]), 5)

    def test_clean_endpoint_reuses_upload_size_limit(self):
        content = b"x" * (MAX_UPLOAD_BYTES + 1)
        response = self.client.post(
            "/datasets/clean",
            files={"file": ("accounts.csv", content, "text/csv")},
        )
        self.assert_upload_error(response, 413, "file_too_large")

    def test_dataset_import_persists_cleaned_rows_and_summary(self):
        response = self.import_dataset(
            b"Company Name,Employee Count,Annual Revenue,Extra Field\nAcme,12,123.4500,kept\nAcme,12,123.4500,kept\nBeta,nope,NaN,unknown\n",
            r"C:\\private\\accounts.csv",
        )
        self.assertEqual(response.status_code, 201, response.text)
        saved = response.json()
        self.assertEqual(saved["original_filename"], "accounts.csv")
        self.assertEqual(saved["original_rows"], 3)
        self.assertEqual(saved["cleaned_rows"], 2)
        self.assertEqual(saved["duplicate_rows_removed"], 1)
        self.assertEqual(saved["status"], "completed_with_errors")
        self.assertEqual(len(saved["preview"]), 2)
        self.assertEqual(saved["preview"][0]["annual_revenue"], "123.4500")
        self.assertEqual(saved["preview"][1]["employee_count"], "nope")
        records = self.client.get(f"/datasets/{saved['id']}/records").json()["records"]
        self.assertEqual([row["source_row_number"] for row in records], [1, 3])
        self.assertEqual(records[1]["data"]["extra_field"], "unknown")
        self.assertEqual(records[1]["data"]["annual_revenue"], None)

    def test_import_preview_is_limited_to_five_records(self):
        content = ("company_name\n" + "\n".join(f"Company {index}" for index in range(8)) + "\n").encode()
        response = self.import_dataset(content)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["cleaned_rows"], 8)
        self.assertEqual(len(response.json()["preview"]), 5)

    def test_dataset_import_reuses_csv_validation_rules(self):
        cases = (
            ("input.txt", b"company_name\nAcme\n", 415, "unsupported_file_type"),
            ("input.csv", b"", 400, "empty_file"),
            ("input.csv", b'company_name\n"Acme\n', 400, "malformed_csv"),
            ("input.csv", b"company_name\n\xff\n", 400, "invalid_encoding"),
            ("input.csv", b"company_name\nAcme,Other\n", 400, "malformed_csv"),
        )
        for filename, content, code, error_code in cases:
            with self.subTest(filename=filename, error=error_code):
                self.assert_upload_error(self.import_dataset(content, filename), code, error_code)

        duplicate_columns = self.import_dataset(b"Company Name,company-name\nA,B\n")
        self.assert_upload_error(duplicate_columns, 422, "normalized_column_collision")
        oversized_field = self.import_dataset(
            ("company_name,notes\nAcme," + "x" * (MAX_FIELD_CHARS + 1) + "\n").encode()
        )
        self.assert_upload_error(oversized_field, 400, "field_too_large")
        too_many_columns = self.import_dataset((",".join(f"c{i}" for i in range(MAX_COLUMNS + 1)) + "\n" + ",".join("x" for _ in range(MAX_COLUMNS + 1)) + "\n").encode())
        self.assert_upload_error(too_many_columns, 422, "too_many_columns")

    def test_import_closes_upload_file_on_success_and_validation_failure(self):
        class TrackedUpload:
            filename = "accounts.csv"

            def __init__(self, content):
                self.content = content
                self.closed = False

            async def read(self, size):
                chunk, self.content = self.content[:size], self.content[size:]
                return chunk

            async def close(self):
                self.closed = True

        from app.api.datasets import import_dataset

        with self.session_factory() as session:
            valid = TrackedUpload(b"company_name\nAcme\n")
            current = SimpleNamespace(user=SimpleNamespace(id=self.test_user_id))
            result = asyncio.run(import_dataset(valid, current, session))
            self.assertEqual(result["cleaned_rows"], 1)
            self.assertTrue(valid.closed)

        with self.session_factory() as session:
            invalid = TrackedUpload(b'company_name\n"unterminated\n')
            with self.assertRaises(HTTPException):
                asyncio.run(import_dataset(invalid, current, session))
            self.assertTrue(invalid.closed)

    def test_dataset_list_detail_records_pagination_and_delete(self):
        first = self.import_dataset(b"company_name,notes\nAlpha,x\nBeta,y\n").json()
        second = self.import_dataset(b"company_name\nGamma\n").json()
        listing = self.client.get("/datasets?limit=1&offset=0")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["total"], 2)
        self.assertEqual(listing.json()["items"][0]["id"], second["id"])
        detail = self.client.get(f"/datasets/{first['id']}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["original_rows"], 2)
        page = self.client.get(f"/datasets/{first['id']}/records?limit=1&offset=1").json()
        self.assertEqual(page["records"][0]["data"]["company_name"], "Beta")
        self.assertEqual(page["records"][0]["source_row_number"], 2)
        self.assertEqual(self.client.get(f"/datasets/{first['id']}/records?limit=101").status_code, 422)
        self.assertEqual(self.client.get("/datasets?limit=101").status_code, 422)
        deleted = self.client.delete(f"/datasets/{first['id']}")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get(f"/datasets/{first['id']}").status_code, 404)
        with self.session_factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(DatasetRecord).where(DatasetRecord.dataset_id == first["id"])), 0)

    def test_missing_dataset_record_and_delete_return_404(self):
        self.assertEqual(self.client.get("/datasets/99999").status_code, 404)
        self.assertEqual(self.client.get("/datasets/99999/records").status_code, 404)
        self.assertEqual(self.client.delete("/datasets/99999").status_code, 404)

    def test_import_row_and_dataset_limits_are_enforced_without_truncation(self):
        from app.services.data_cleaning import MAX_IMPORT_ROWS

        self.assertEqual(MAX_IMPORT_ROWS, 50_000)
        with patch.object(dataset_storage, "MAX_IMPORT_ROWS", 2):
            too_many_rows = self.import_dataset(b"company_name\nAcme\nBeta\nGamma\n")
        self.assert_upload_error(too_many_rows, 413, "dataset_row_limit_exceeded")
        with self.session_factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Dataset)), 0)

        self.assertEqual(dataset_storage.MAX_STORED_DATASETS, 20)
        with patch.object(dataset_storage, "MAX_STORED_DATASETS", 2):
            self.assertEqual(self.import_dataset(b"company_name\nOne\n").status_code, 201)
            self.assertEqual(self.import_dataset(b"company_name\nTwo\n").status_code, 201)
            blocked = self.import_dataset(b"company_name\nThree\n")
        self.assert_upload_error(blocked, 409, "dataset_limit_reached")
        with self.session_factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Dataset)), 2)

    def test_concurrent_imports_cannot_exceed_dataset_limit(self):
        from app.services.dataset_storage import DatasetLimitError, persist_cleaned_dataset

        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "concurrent-imports.db"
            engine = create_engine(
                f"sqlite:///{database_path.as_posix()}",
                connect_args={"check_same_thread": False, "timeout": 30},
            )
            initialize_database(engine)
            ordinary_sessions = sessionmaker(bind=engine)
            with ordinary_sessions() as session:
                from app.database.models import User
                owner = User(email="concurrency@example.test", display_name="Concurrency Test", password_hash="test-hash")
                session.add(owner)
                session.flush()
                owner_user_id = owner.id
                session.commit()
            for index in range(19):
                with ordinary_sessions() as session:
                    persist_cleaned_dataset(
                        session,
                        f"company_name\nSeed {index}\n".encode(),
                        "seed.csv",
                        owner_user_id=owner_user_id,
                    )

            dataset_lock_acquired = threading.Event()
            competing_begin_attempted = threading.Event()
            start_barrier = threading.Barrier(2)

            class CoordinatedSession(Session):
                def __init__(self, *args, importer_role, **kwargs):
                    self.importer_role = importer_role
                    super().__init__(*args, **kwargs)

                def execute(self, statement, *args, **kwargs):
                    is_immediate_begin = str(statement).strip().upper() == "BEGIN IMMEDIATE"
                    if is_immediate_begin and self.importer_role == "winner":
                        result = super().execute(statement, *args, **kwargs)
                        dataset_lock_acquired.set()
                        if not competing_begin_attempted.wait(timeout=15):
                            raise AssertionError("Concurrent importer did not attempt its write transaction.")
                        return result
                    if is_immediate_begin and self.importer_role == "contender":
                        if not dataset_lock_acquired.wait(timeout=15):
                            raise AssertionError("First importer did not acquire the SQLite write lock.")
                        competing_begin_attempted.set()
                    return super().execute(statement, *args, **kwargs)

            concurrent_sessions = sessionmaker(bind=engine, class_=CoordinatedSession)

            def import_one(role):
                with concurrent_sessions(importer_role=role) as session:
                    start_barrier.wait(timeout=15)
                    try:
                        result = persist_cleaned_dataset(
                            session,
                            f"company_name\n{role.title()} Company\n".encode(),
                            f"{role}.csv",
                            owner_user_id=owner_user_id,
                        )
                        return "created", result["id"]
                    except DatasetLimitError as error:
                        self.assertEqual(error.code, "dataset_limit_reached")
                        return "limit_reached", None

            try:
                with ThreadPoolExecutor(max_workers=2) as executor:
                    futures = [executor.submit(import_one, role) for role in ("winner", "contender")]
                    outcomes = [future.result(timeout=45) for future in futures]

                self.assertCountEqual([outcome[0] for outcome in outcomes], ["created", "limit_reached"])
                with ordinary_sessions() as session:
                    self.assertEqual(session.scalar(select(func.count()).select_from(Dataset)), 20)
                    self.assertEqual(session.scalar(select(func.count()).select_from(DatasetRecord)), 20)
                    per_dataset_counts = session.execute(
                        select(Dataset.id, func.count(DatasetRecord.id))
                        .outerjoin(DatasetRecord, DatasetRecord.dataset_id == Dataset.id)
                        .group_by(Dataset.id)
                    ).all()
                    self.assertEqual(len(per_dataset_counts), 20)
                    self.assertTrue(all(record_count == 1 for _, record_count in per_dataset_counts))
            finally:
                engine.dispose()

    def test_late_parser_failure_rolls_back_already_batched_records(self):
        with patch.object(dataset_storage, "INSERT_BATCH_SIZE", 1):
            response = self.import_dataset(b"company_name,industry\nAcme,Tech\nBeta,Sales\nBroken\n")
        self.assert_upload_error(response, 400, "malformed_csv")
        with self.session_factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Dataset)), 0)
            self.assertEqual(session.scalar(select(func.count()).select_from(DatasetRecord)), 0)

    def test_database_insert_and_commit_failures_leave_no_dataset(self):
        original_execute = Session.execute

        def fail_record_insert(session, statement, *args, **kwargs):
            if "INSERT INTO dataset_records" in str(statement):
                raise SQLAlchemyError("private database details")
            return original_execute(session, statement, *args, **kwargs)

        with patch.object(dataset_storage, "INSERT_BATCH_SIZE", 1), patch.object(Session, "execute", fail_record_insert):
            insert_failure = self.import_dataset(b"company_name\nAcme\n")
        self.assertEqual(insert_failure.status_code, 500)
        self.assertEqual(insert_failure.json()["detail"]["code"], "dataset_storage_error")

        with patch.object(Session, "commit", side_effect=SQLAlchemyError("private commit details")):
            commit_failure = self.import_dataset(b"company_name\nBeta\n")
        self.assertEqual(commit_failure.status_code, 500)
        self.assertEqual(commit_failure.json()["detail"]["code"], "dataset_storage_error")
        with self.session_factory() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Dataset)), 0)
            self.assertEqual(session.scalar(select(func.count()).select_from(DatasetRecord)), 0)

    def test_import_does_not_modify_account_records(self):
        account = self.client.post("/accounts", json={"company_name": "Existing Account"}).json()
        imported = self.import_dataset(b"company_name\nDataset Company\n")
        self.assertEqual(imported.status_code, 201)
        accounts = self.client.get("/accounts").json()
        self.assertEqual([item["id"] for item in accounts], [account["id"]])

    def test_dataset_limit_error_message_requires_deletion(self):
        with patch.object(dataset_storage, "MAX_STORED_DATASETS", 0):
            response = self.import_dataset(b"company_name\nBlocked\n")
        self.assertIn("Delete an existing dataset", response.json()["detail"]["message"])

    def test_empty_file_is_rejected(self):
        self.assert_upload_error(self.upload(b""), 400, "empty_file")
        self.assert_upload_error(self.upload(b"\xef\xbb\xbf"), 400, "empty_file")

    def test_non_csv_extension_is_rejected_even_if_content_type_claims_csv(self):
        self.assert_upload_error(
            self.upload(b"name\nAcme\n", filename="accounts.xlsx"),
            415,
            "unsupported_file_type",
        )

    def test_oversized_file_is_rejected(self):
        content = b"name\n" + (b"a\n" * (MAX_UPLOAD_BYTES // 2 + 2))
        self.assertGreater(len(content), MAX_UPLOAD_BYTES)

        self.assert_upload_error(self.upload(content), 413, "file_too_large")

    def test_malformed_csv_is_rejected(self):
        self.assert_upload_error(
            self.upload(b'name,employees\n"Acme,12\n'),
            400,
            "malformed_csv",
        )
        self.assert_upload_error(
            self.upload(b"name,employees\nAcme\n"),
            400,
            "malformed_csv",
        )

    def test_missing_headers_are_rejected(self):
        self.assert_upload_error(self.upload(b"\n,\n"), 400, "missing_headers")

    def test_duplicate_column_names_are_rejected_case_insensitively(self):
        self.assert_upload_error(
            self.upload(b"Name,name\nAcme,Other\n"),
            400,
            "duplicate_headers",
        )

    def test_header_only_file_is_rejected(self):
        self.assert_upload_error(self.upload(b"name,industry\n"), 400, "no_data_rows")

    def test_invalid_utf8_is_rejected(self):
        self.assert_upload_error(self.upload(b"name\n\xff\n"), 400, "invalid_encoding")

    def test_missing_value_and_duplicate_row_counts(self):
        content = b"name,count,empty\nAcme,1,\nAcme,1,\nBeta,,\nAcme,1,\n"

        response = self.upload(content)

        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertEqual(report["rows"], 4)
        self.assertEqual(report["missing_values"], {"name": 0, "count": 1, "empty": 4})
        self.assertEqual(report["column_types"]["empty"], "empty")
        self.assertEqual(report["duplicate_rows"], 2)
        self.assertIsNone(report["preview"][0]["empty"])

    def test_original_filename_is_reported_without_using_content_type_as_proof(self):
        response = self.upload(
            b"name\nAcme\n",
            filename="source.CSV",
            content_type="application/octet-stream",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["original_filename"], "source.CSV")

    def test_column_limit_rejects_more_than_2000_columns(self):
        content = (",".join(f"c{i}" for i in range(MAX_COLUMNS + 1)) + "\n" + ",".join(["x"] * (MAX_COLUMNS + 1))).encode()
        self.assert_upload_error(self.upload(content), 422, "too_many_columns")

    def test_very_large_header_is_rejected_before_header_list_is_built(self):
        content = (",".join(["h"] * 100_000) + "\n").encode()
        self.assert_upload_error(self.upload(content), 422, "too_many_columns")

    def test_field_at_limit_is_accepted(self):
        field = "x" * MAX_FIELD_CHARS
        response = self.upload(f"name\n{field}\n".encode())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["preview"][0]["name"]), MAX_FIELD_CHARS)

    def test_field_over_limit_has_specific_error(self):
        field = "x" * (MAX_FIELD_CHARS + 1)
        self.assert_upload_error(self.upload(f"name\n{field}\n".encode()), 400, "field_too_large")

    def test_quoted_headers_and_values_with_commas_and_newlines(self):
        response = self.upload(b'"company,name","notes\ncontinued"\n"Acme, Inc.","line one\nline two"\n')
        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertEqual(report["column_names"], ["company,name", "notes\ncontinued"])
        self.assertEqual(report["preview"][0], {
            "company,name": "Acme, Inc.",
            "notes\ncontinued": "line one\nline two",
        })

    def test_unusual_valid_column_names(self):
        response = self.upload('" region / \u5e02\u5834 ","customer-id #1"\nwest,abc\n'.encode())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["column_names"], [" region / \u5e02\u5834 ", "customer-id #1"])

    def test_long_duplicate_rows_and_duplicates_after_multiple_rows(self):
        large_value = "z" * 100_000
        content = f"id,notes\n1,first\n2,{large_value}\n1,first\n2,{large_value}\n3,last\n".encode()
        response = self.upload(content)
        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertEqual(report["rows"], 5)
        self.assertEqual(report["duplicate_rows"], 2)

    def test_temporary_duplicate_database_closes_after_csv_failure(self):
        import app.services.csv_inspection as csv_service

        original_connect = csv_service.sqlite3.connect
        connections = []

        class TrackedConnection:
            def __init__(self, connection):
                self.connection = connection
                self.closed = False

            def execute(self, *args, **kwargs):
                return self.connection.execute(*args, **kwargs)

            def close(self):
                self.closed = True
                self.connection.close()

        def tracked_connect(*args, **kwargs):
            connection = TrackedConnection(original_connect(*args, **kwargs))
            connections.append(connection)
            return connection

        with patch("app.services.csv_inspection.sqlite3.connect", side_effect=tracked_connect):
            self.assert_upload_error(self.upload(b"name,count\nAcme,1\nBroken\n"), 400, "malformed_csv")
        self.assertEqual(len(connections), 1)
        self.assertTrue(connections[0].closed)

    def test_upload_file_is_closed_after_csv_validation_failure(self):
        class TrackedUpload:
            filename = "accounts.csv"

            def __init__(self):
                self.content = b'name\n"unterminated\n'
                self.closed = False

            async def read(self, size):
                chunk, self.content = self.content[:size], self.content[size:]
                return chunk

            async def close(self):
                self.closed = True

        upload = TrackedUpload()
        with self.assertRaises(HTTPException) as captured:
            asyncio.run(upload_dataset(upload))
        self.assertEqual(captured.exception.status_code, 400)
        self.assertTrue(upload.closed)

    def test_request_body_spool_closes_when_size_limit_rejects(self):
        import app.main as main_module

        original_spool = main_module.tempfile.SpooledTemporaryFile
        spools = []

        class TrackedSpool:
            def __init__(self, *args, **kwargs):
                self.file = original_spool(*args, **kwargs)
                self.closed = False
                spools.append(self)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

            def write(self, value):
                return self.file.write(value)

            def seek(self, *args):
                return self.file.seek(*args)

            def read(self, *args):
                return self.file.read(*args)

            def close(self):
                self.closed = True
                self.file.close()

        with patch("app.main.tempfile.SpooledTemporaryFile", TrackedSpool):
            self._assert_request_rejected_before_app(content_length=None)
        self.assertEqual(len(spools), 1)
        self.assertTrue(spools[0].closed)

    def test_request_limit_precedes_multipart_parsing_without_content_length(self):
        self._assert_request_rejected_before_app(content_length=None)

    def test_request_limit_checks_actual_body_when_content_length_is_misleading(self):
        self._assert_request_rejected_before_app(content_length=b"1")

    def test_oversized_content_length_is_rejected_after_bounded_body_read(self):
        declared_length = str(MAX_UPLOAD_REQUEST_BYTES + 1).encode()
        self._assert_request_rejected_before_app(content_length=declared_length, body=b"small body")

    def test_request_guard_also_covers_clean_endpoint(self):
        self._assert_request_rejected_before_app(content_length=None, path="/datasets/clean")

    def test_request_guard_also_covers_persistent_dataset_import(self):
        self._assert_request_rejected_before_app(content_length=None, path="/datasets")

    def _assert_request_rejected_before_app(self, content_length, body=None, path="/datasets/upload"):
        if body is None:
            body = b"x" * (MAX_UPLOAD_REQUEST_BYTES + 1)
        called = False
        messages = [
            {"type": "http.request", "body": body[:READ_CHUNK_BYTES], "more_body": True},
            {"type": "http.request", "body": body[READ_CHUNK_BYTES:], "more_body": False},
        ]
        async def receive():
            return messages.pop(0)

        sent = []
        async def send(message):
            sent.append(message)

        async def app(scope, receive, send):
            nonlocal called
            called = True

        headers = [(b"content-type", b"multipart/form-data; boundary=test")]
        if content_length is not None:
            headers.append((b"content-length", content_length))
        scope = {"type": "http", "path": path, "method": "POST", "headers": headers}
        asyncio.run(DatasetRequestSizeLimit(app)(scope, receive, send))
        self.assertFalse(called)
        self.assertEqual(sent[0]["status"], 413)
        self.assertEqual(sent[1]["type"], "http.response.body")


if __name__ == "__main__":
    unittest.main()
