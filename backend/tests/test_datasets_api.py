import tempfile
import unittest
import asyncio
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.session import check_database_connection, get_db, initialize_database
from app.api.datasets import READ_CHUNK_BYTES, upload_dataset
from app.main import DatasetRequestSizeLimit, MAX_UPLOAD_REQUEST_BYTES, app
from app.services.csv_inspection import MAX_COLUMNS, MAX_FIELD_CHARS, MAX_UPLOAD_BYTES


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
        cls.initialize_patch.start()
        cls.connection_patch.start()
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        app.dependency_overrides.clear()
        app.dependency_overrides.update(cls.previous_overrides)
        cls.connection_patch.stop()
        cls.initialize_patch.stop()
        cls.engine.dispose()
        cls.temp_dir.cleanup()

    def upload(self, content, filename="accounts.csv", content_type="text/csv"):
        return self.client.post(
            "/datasets/upload",
            files={"file": (filename, content, content_type)},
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

    def _assert_request_rejected_before_app(self, content_length, body=None):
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
        scope = {"type": "http", "path": "/datasets/upload", "method": "POST", "headers": headers}
        asyncio.run(DatasetRequestSizeLimit(app)(scope, receive, send))
        self.assertFalse(called)
        self.assertEqual(sent[0]["status"], 413)
        self.assertEqual(sent[1]["type"], "http.response.body")


if __name__ == "__main__":
    unittest.main()
