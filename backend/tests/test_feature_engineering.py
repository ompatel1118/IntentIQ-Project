import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.database.models import Dataset, DatasetRecord
from app.database.session import get_db, initialize_database
from app.main import app
from app.services.feature_engineering import (
    FEATURE_BATCH_SIZE,
    MAX_EMPLOYEE_COUNT,
    FeatureDatasetNotFound,
    MalformedFeatureDatasetData,
    generate_dataset_features,
)
import app.api.datasets as datasets_api


class FeatureEngineeringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(cls.temp_dir.name) / "feature-engineering-test.db"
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
        cls.initialize_patch.start()
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        app.dependency_overrides.clear()
        app.dependency_overrides.update(cls.previous_overrides)
        cls.initialize_patch.stop()
        cls.engine.dispose()
        cls.temp_dir.cleanup()

    def setUp(self):
        with self.session_factory() as session:
            session.execute(delete(DatasetRecord))
            session.execute(delete(Dataset))
            session.commit()

    def create_dataset(self, columns, records):
        with self.session_factory() as session:
            dataset = Dataset(
                original_filename="features.csv",
                original_rows=len(records),
                cleaned_rows=len(records),
                duplicate_rows_removed=0,
                original_columns=len(columns),
                cleaned_columns=len(columns),
                column_mapping_json=json.dumps({column: column for column in columns}),
                missing_values_json="{}",
                invalid_values_json="{}",
                cleaning_status="completed",
            )
            session.add(dataset)
            session.flush()
            dataset_id = dataset.id
            for source_row, record in enumerate(records, start=1):
                session.add(DatasetRecord(
                    dataset_id=dataset_id,
                    source_row_number=source_row,
                    cleaned_data_json=json.dumps(record, ensure_ascii=False),
                ))
            session.commit()
            return dataset_id

    def calculate(self, dataset_id):
        with self.session_factory() as session:
            return generate_dataset_features(session, dataset_id)

    def test_employee_count_boundaries_missing_and_invalid_values(self):
        dataset_id = self.create_dataset(
            ["company_name", "employee_count"],
            [
                {"company_name": "Zero", "employee_count": 0},
                {"company_name": "Maximum", "employee_count": MAX_EMPLOYEE_COUNT},
                {"company_name": "Negative", "employee_count": "-1"},
                {"company_name": "Fraction", "employee_count": "12.5"},
                {"company_name": "Over range", "employee_count": str(MAX_EMPLOYEE_COUNT + 1)},
                {"company_name": "Missing", "employee_count": None},
            ],
        )

        report = self.calculate(dataset_id)
        self.assertEqual(report["aggregate_statistics"]["employee_count"], {
            "valid_count": 2,
            "minimum": 0,
            "maximum": MAX_EMPLOYEE_COUNT,
        })
        self.assertEqual(report["missing_values"]["employee_count"], 1)
        self.assertEqual(report["invalid_values"]["employee_count"], 3)
        self.assertEqual(report["preview"][0]["features"]["employee_count"], 0)
        self.assertEqual(report["preview"][2]["features"]["employee_count"], None)
        self.assertEqual(report["preview"][2]["quality"]["employee_count"], "invalid")

    def test_revenue_decimal_precision_and_invalid_values(self):
        precise = "123456789012345678901234567890.123456789"
        tiny = "0.00000000000000000001"
        dataset_id = self.create_dataset(
            ["company_name", "annual_revenue"],
            [
                {"company_name": "Precise", "annual_revenue": precise},
                {"company_name": "Tiny", "annual_revenue": tiny},
                {"company_name": "Negative", "annual_revenue": "-1.00"},
                {"company_name": "Malformed", "annual_revenue": "revenue?"},
                {"company_name": "Not a number", "annual_revenue": "NaN"},
                {"company_name": "Infinite", "annual_revenue": "Infinity"},
            ],
        )

        report = self.calculate(dataset_id)
        self.assertEqual(report["aggregate_statistics"]["annual_revenue"], {
            "valid_count": 2,
            "minimum": tiny,
            "maximum": precise,
        })
        self.assertEqual(report["preview"][0]["features"]["annual_revenue"], precise)
        self.assertEqual(report["missing_values"]["annual_revenue"], 1)
        self.assertEqual(report["invalid_values"]["annual_revenue"], 3)
        self.assertEqual(len(report["preview"]), 5)
        self.assertEqual(report["preview"][3]["quality"]["annual_revenue"], "invalid")

    def test_missing_markers_and_preserved_na_are_distinguished(self):
        dataset_id = self.create_dataset(
            ["company_name", "employee_count", "annual_revenue", "industry"],
            [
                {"company_name": "One", "employee_count": None, "annual_revenue": None, "industry": None},
                {"company_name": "Two", "employee_count": "NA", "annual_revenue": "NA", "industry": "NA"},
                {"company_name": "Three", "employee_count": "null", "annual_revenue": "NaN", "industry": " N/A "},
            ],
        )

        report = self.calculate(dataset_id)
        self.assertEqual(report["missing_values"]["employee_count"], 2)
        self.assertEqual(report["invalid_values"]["employee_count"], 1)
        self.assertEqual(report["missing_values"]["annual_revenue"], 2)
        self.assertEqual(report["invalid_values"]["annual_revenue"], 1)
        self.assertEqual(report["preview"][1]["features"]["industry"], "na")
        self.assertEqual(report["preview"][2]["features"]["industry"], None)

    def test_industry_geography_and_website_use_conservative_normalization(self):
        dataset_id = self.create_dataset(
            ["company_name", "industry", "country_region", "website"],
            [
                {
                    "company_name": "One",
                    "industry": "  Software\tServices ",
                    "country_region": " US   West ",
                    "website": "not a URL",
                },
                {
                    "company_name": "Two",
                    "industry": "software services",
                    "country_region": "us west",
                    "website": None,
                },
            ],
        )

        report = self.calculate(dataset_id)
        first, second = report["preview"]
        self.assertEqual(first["features"]["industry"], "software services")
        self.assertEqual(first["features"]["country_region"], "us west")
        self.assertEqual(first["features"]["website_present"], True)
        self.assertEqual(second["features"]["website_present"], False)
        self.assertEqual(report["aggregate_statistics"]["website_present"]["present_count"], 1)
        self.assertEqual(report["missing_values"]["website"], 1)

    def test_profile_completeness_uses_available_fields_and_quality_states(self):
        dataset_id = self.create_dataset(
            ["company_name", "website", "employee_count"],
            [
                {"company_name": "Complete", "website": "example.test", "employee_count": 0},
                {"company_name": "Partial", "website": None, "employee_count": "bad"},
                {"company_name": None, "website": "text", "employee_count": 4},
            ],
        )

        report = self.calculate(dataset_id)
        stats = report["aggregate_statistics"]["profile_completeness"]
        self.assertEqual(report["available_canonical_fields"], ["company_name", "website", "employee_count"])
        self.assertEqual(stats, {"average": 0.666667, "complete_records": 1, "fields_available": 3})
        self.assertEqual(report["missing_values"]["company_name"], 1)
        self.assertEqual(report["invalid_values"]["company_name"], 1)
        self.assertEqual(report["preview"][1]["quality"]["employee_count"], "invalid")
        self.assertEqual(report["preview"][2]["features"]["profile_completeness"], 0.666667)

    def test_schema_variations_and_unknown_columns(self):
        first_id = self.create_dataset(
            ["company_name", "custom_signal"],
            [{"company_name": "Acme", "custom_signal": "retain but do not feature"}],
        )
        second_id = self.create_dataset(
            ["industry", "website"],
            [{"industry": "Technology", "website": "anything"}],
        )

        first = self.calculate(first_id)
        second = self.calculate(second_id)
        self.assertEqual(first["available_canonical_fields"], ["company_name"])
        self.assertFalse(first["feature_availability"]["employee_count"])
        self.assertEqual(first["preview"][0]["features"], {"profile_completeness": 1.0})
        self.assertNotIn("custom_signal", first["preview"][0]["features"])
        self.assertEqual(second["available_canonical_fields"], ["industry", "website"])
        self.assertFalse(second["feature_availability"]["employee_count"])
        self.assertTrue(second["feature_availability"]["website_present"])
        self.assertTrue(second["feature_availability"]["profile_completeness"])

    def test_empty_dataset_returns_empty_summary_without_division_errors(self):
        dataset_id = self.create_dataset(["employee_count"], [])
        report = self.calculate(dataset_id)
        self.assertEqual(report["total_processed_records"], 0)
        self.assertEqual(report["preview"], [])
        self.assertEqual(report["aggregate_statistics"]["employee_count"], {
            "valid_count": 0,
            "minimum": None,
            "maximum": None,
        })
        self.assertIsNone(report["aggregate_statistics"]["profile_completeness"]["average"])

    def test_unknown_dataset_raises_and_api_returns_404(self):
        with self.session_factory() as session:
            with self.assertRaises(FeatureDatasetNotFound):
                generate_dataset_features(session, 99999)

        response = self.client.get("/datasets/99999/features")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"]["code"], "dataset_not_found")

    def test_repeat_generation_is_deterministic_and_source_rows_unchanged(self):
        dataset_id = self.create_dataset(
            ["company_name", "employee_count", "annual_revenue", "industry"],
            [{
                "company_name": "Acme",
                "employee_count": 12,
                "annual_revenue": "1.2300",
                "industry": "  B2B   SaaS ",
            }],
        )
        with self.session_factory() as session:
            before = session.query(DatasetRecord).filter_by(dataset_id=dataset_id).one().cleaned_data_json

        first = self.calculate(dataset_id)
        second = self.calculate(dataset_id)

        with self.session_factory() as session:
            after = session.query(DatasetRecord).filter_by(dataset_id=dataset_id).one().cleaned_data_json
        self.assertEqual(first, second)
        self.assertEqual(before, after)
        self.assertEqual(first["preview"][0]["features"]["annual_revenue"], "1.2300")

    def test_dataset_metadata_remains_unchanged(self):
        dataset_id = self.create_dataset(
            ["company_name", "employee_count"],
            [{"company_name": "Acme", "employee_count": 12}],
        )
        with self.session_factory() as session:
            dataset = session.get(Dataset, dataset_id)
            before = {
                "column_mapping_json": dataset.column_mapping_json,
                "missing_values_json": dataset.missing_values_json,
                "invalid_values_json": dataset.invalid_values_json,
                "original_rows": dataset.original_rows,
                "cleaned_rows": dataset.cleaned_rows,
                "cleaning_status": dataset.cleaning_status,
            }

        self.calculate(dataset_id)

        with self.session_factory() as session:
            dataset = session.get(Dataset, dataset_id)
            after = {key: getattr(dataset, key) for key in before}
        self.assertEqual(after, before)

    def test_malformed_column_mapping_is_rejected(self):
        dataset_id = self.create_dataset(["company_name"], [{"company_name": "Acme"}])
        self.set_dataset_field(dataset_id, "column_mapping_json", "{")
        with self.session_factory() as session:
            with self.assertRaises(MalformedFeatureDatasetData):
                generate_dataset_features(session, dataset_id)

    def test_column_mapping_must_be_string_mapping(self):
        for invalid_mapping in ("[]", '"columns"', "null", '{"company_name": 3}'):
            with self.subTest(mapping=invalid_mapping):
                dataset_id = self.create_dataset(["company_name"], [{"company_name": "Acme"}])
                self.set_dataset_field(dataset_id, "column_mapping_json", invalid_mapping)
                with self.session_factory() as session:
                    with self.assertRaises(MalformedFeatureDatasetData):
                        generate_dataset_features(session, dataset_id)

    def test_malformed_record_json_and_non_object_json_are_rejected(self):
        for invalid_record in ("{", "[]", '"scalar"', "null", "42"):
            with self.subTest(record=invalid_record):
                dataset_id = self.create_dataset(["company_name"], [{"company_name": "Acme"}])
                self.set_record_field(dataset_id, "cleaned_data_json", invalid_record)
                with self.session_factory() as session:
                    with self.assertRaises(MalformedFeatureDatasetData):
                        generate_dataset_features(session, dataset_id)

    def test_missing_and_malformed_expected_values_are_classified_safely(self):
        dataset_id = self.create_dataset(
            ["company_name", "industry", "website", "employee_count", "annual_revenue"],
            [{
                "company_name": None,
                "industry": 123,
                "website": 123,
                "employee_count": [],
                "annual_revenue": 1.2,
            }],
        )
        report = self.calculate(dataset_id)
        self.assertEqual(report["preview"][0]["quality"], {
            "company_name": "missing",
            "industry": "invalid",
            "website": "invalid",
            "employee_count": "invalid",
            "annual_revenue": "invalid",
        })
        self.assertFalse(report["preview"][0]["features"]["website_present"])
        self.assertEqual(report["invalid_values"]["website"], 1)

    def test_website_presence_accepts_only_nonempty_strings(self):
        dataset_id = self.create_dataset(
            ["website"],
            [{"website": "not a URL"}, {"website": None}, {"website": 123}],
        )
        report = self.calculate(dataset_id)
        self.assertEqual(
            [item["features"]["website_present"] for item in report["preview"]],
            [True, False, False],
        )
        self.assertEqual(report["aggregate_statistics"]["website_present"]["present_count"], 1)

    def test_api_returns_generic_errors_for_malformed_data_and_database_failure(self):
        dataset_id = self.create_dataset(["company_name"], [{"company_name": "Acme"}])
        self.set_record_field(dataset_id, "cleaned_data_json", "private malformed record")
        malformed = self.client.get(f"/datasets/{dataset_id}/features")
        self.assertEqual(malformed.status_code, 500)
        self.assertEqual(malformed.json(), {
            "detail": {
                "code": "dataset_data_error",
                "message": "Stored dataset data could not be processed.",
            }
        })
        self.assertNotIn("private malformed record", malformed.text)

        with patch.object(datasets_api, "generate_dataset_features", side_effect=SQLAlchemyError("private database path")):
            database_failure = self.client.get(f"/datasets/{dataset_id}/features")
        self.assertEqual(database_failure.status_code, 500)
        self.assertEqual(database_failure.json(), {
            "detail": {
                "code": "dataset_storage_error",
                "message": "Feature data could not be retrieved.",
            }
        })
        self.assertNotIn("private database path", database_failure.text)

    def set_dataset_field(self, dataset_id, field, value):
        with self.session_factory() as session:
            dataset = session.get(Dataset, dataset_id)
            setattr(dataset, field, value)
            session.commit()

    def set_record_field(self, dataset_id, field, value):
        with self.session_factory() as session:
            record = session.query(DatasetRecord).filter_by(dataset_id=dataset_id).one()
            setattr(record, field, value)
            session.commit()

    def test_record_processing_and_preview_are_bounded(self):
        record_count = 1_001
        dataset_id = self.create_dataset(
            ["employee_count"],
            [{"employee_count": index} for index in range(record_count)],
        )
        queries = []

        def record_feature_query(connection, cursor, statement, parameters, context, executemany):
            if "FROM dataset_records" in statement and "cleaned_data_json" in statement:
                queries.append((statement, parameters))

        event.listen(self.engine, "before_cursor_execute", record_feature_query)
        try:
            report = self.calculate(dataset_id)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_feature_query)

        self.assertEqual(FEATURE_BATCH_SIZE, 500)
        self.assertEqual(report["total_processed_records"], record_count)
        self.assertEqual(len(report["preview"]), 5)
        self.assertEqual(
            [record["source_row_number"] for record in report["preview"]],
            [1, 2, 3, 4, 5],
        )
        self.assertEqual(report["aggregate_statistics"]["employee_count"], {
            "valid_count": record_count,
            "minimum": 0,
            "maximum": record_count - 1,
        })
        self.assertEqual(len(queries), 4)  # Three bounded batches and the terminating empty query.
        for statement, parameters in queries:
            self.assertIn("LIMIT", statement.upper())
            self.assertIn("ORDER BY dataset_records.source_row_number", statement)
            self.assertEqual(parameters[-2], FEATURE_BATCH_SIZE)

    def test_api_response_contains_schema_quality_aggregates_and_preview(self):
        dataset_id = self.create_dataset(
            ["company_name", "employee_count", "annual_revenue", "website"],
            [
                {"company_name": "Acme", "employee_count": 0, "annual_revenue": "0.00", "website": "text"},
                {"company_name": "Beta", "employee_count": "fractional", "annual_revenue": None, "website": None},
            ],
        )
        response = self.client.get(f"/datasets/{dataset_id}/features")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["dataset_id"], dataset_id)
        self.assertEqual(body["total_processed_records"], 2)
        self.assertEqual(body["invalid_values"]["employee_count"], 1)
        self.assertEqual(body["feature_types"]["annual_revenue"], "decimal_string")
        self.assertEqual(len(body["preview"]), 2)


if __name__ == "__main__":
    unittest.main()
