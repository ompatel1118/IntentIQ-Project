import hashlib
import hmac
import ipaddress
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from fastapi import Request
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.config import get_rate_limit_hmac_key, load_backend_environment
from app.database.models import AuthRateLimitBucket
from app.database.session import initialize_database
from app.services.auth_rate_limiter import (
    RateLimit,
    RateLimitExceeded,
    consume_rate_limits,
    hash_identifier,
    resolve_client_ip,
)


class AuthRateLimiterTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temp_dir.name) / "rate-limit-test.db"
        self.engine = create_engine(
            f"sqlite:///{database_path.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        self.Session = sessionmaker(bind=self.engine)
        initialize_database(self.engine)
        self.key = "isolated-rate-limit-test-key-0123456789"
        self.environment_patch = patch.dict(
            os.environ,
            {"INTENTIQ_RATE_LIMIT_HMAC_KEY": self.key},
        )
        self.environment_patch.start()

    def tearDown(self):
        self.environment_patch.stop()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_hmac_identifier_storage_contains_no_raw_email_or_ip(self):
        email = "owner@example.test"
        client_ip = "203.0.113.17"
        with self.Session() as session:
            consume_rate_limits(
                session,
                (
                    RateLimit("login_email", email, 5, 900),
                    RateLimit("login_ip", client_ip, 30, 900),
                ),
                now=1_700_000_000,
            )

        email_hash = hmac.new(
            self.key.encode(),
            b"intentiq-auth-rate-limit:login_email:owner@example.test",
            hashlib.sha256,
        ).hexdigest()
        with self.Session() as session:
            stored_hashes = set(session.scalars(select(AuthRateLimitBucket.bucket_hash)).all())
            self.assertEqual(stored_hashes, {
                email_hash,
                hash_identifier("login_ip", client_ip),
            })
            for row in session.scalars(select(AuthRateLimitBucket)).all():
                self.assertEqual(len(row.bucket_hash), 64)
                self.assertNotIn(email, row.bucket_hash)
                self.assertNotIn(client_ip, row.bucket_hash)

        self.assertNotEqual(hash_identifier("login_email", email), hash_identifier("login_ip", email))

    def test_email_and_ip_buckets_are_independent(self):
        with self.Session() as session:
            consume_rate_limits(session, (
                RateLimit("login_email", "same@example.test", 5, 900),
                RateLimit("login_ip", "198.51.100.1", 30, 900),
            ), now=1_700_000_000)
            consume_rate_limits(session, (
                RateLimit("login_email", "same@example.test", 5, 900),
                RateLimit("login_ip", "198.51.100.2", 30, 900),
            ), now=1_700_000_001)
            consume_rate_limits(session, (
                RateLimit("login_email", "other@example.test", 5, 900),
                RateLimit("login_ip", "198.51.100.1", 30, 900),
            ), now=1_700_000_002)

        with self.Session() as session:
            email_count = session.get(
                AuthRateLimitBucket,
                hash_identifier("login_email", "same@example.test"),
            ).attempt_count
            other_email_count = session.get(
                AuthRateLimitBucket,
                hash_identifier("login_email", "other@example.test"),
            ).attempt_count
            first_ip_count = session.get(
                AuthRateLimitBucket,
                hash_identifier("login_ip", "198.51.100.1"),
            ).attempt_count
            second_ip_count = session.get(
                AuthRateLimitBucket,
                hash_identifier("login_ip", "198.51.100.2"),
            ).attempt_count
        self.assertEqual((email_count, other_email_count), (2, 1))
        self.assertEqual((first_ip_count, second_ip_count), (2, 1))

    def test_limit_returns_retry_after_and_window_expiration_resets_counter(self):
        limit = RateLimit("test_email", "case@example.test", 2, 60)
        with self.Session() as session:
            consume_rate_limits(session, (limit,), now=1000)
            consume_rate_limits(session, (limit,), now=1010)
            with self.assertRaises(RateLimitExceeded) as raised:
                consume_rate_limits(session, (limit,), now=1020)
            self.assertEqual(raised.exception.retry_after, 40)

            consume_rate_limits(session, (limit,), now=1060)
            bucket = session.get(AuthRateLimitBucket, hash_identifier("test_email", "case@example.test"))
            self.assertEqual(bucket.window_started_at, 1060)
            self.assertEqual(bucket.attempt_count, 1)

    def test_limits_are_atomic_across_independent_concurrent_sessions(self):
        barrier = Barrier(8)
        limit = RateLimit("concurrent_ip", "198.51.100.8", 3, 900)

        def attempt(_index):
            with self.Session() as session:
                barrier.wait(timeout=5)
                try:
                    consume_rate_limits(session, (limit,), now=1_700_000_000)
                    return "allowed"
                except RateLimitExceeded:
                    return "limited"

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(attempt, range(8)))

        self.assertEqual(results.count("allowed"), 3)
        self.assertEqual(results.count("limited"), 5)
        with self.Session() as session:
            bucket = session.get(AuthRateLimitBucket, hash_identifier("concurrent_ip", limit.identifier))
            self.assertEqual(bucket.attempt_count, 3)

    def test_proxy_headers_are_used_only_from_explicitly_trusted_peers(self):
        trusted_networks = (ipaddress.ip_network("10.10.0.0/16"),)
        untrusted_request = self.make_request(
            "203.0.113.8",
            {"x-forwarded-for": "198.51.100.3"},
        )
        self.assertEqual(resolve_client_ip(untrusted_request, trusted_networks), "203.0.113.8")

        trusted_request = self.make_request(
            "10.10.0.2",
            {"x-forwarded-for": "198.51.100.3"},
        )
        self.assertEqual(resolve_client_ip(trusted_request, trusted_networks), "198.51.100.3")

        malformed_request = self.make_request(
            "10.10.0.2",
            {"x-forwarded-for": "attacker-controlled-value"},
        )
        self.assertEqual(resolve_client_ip(malformed_request, trusted_networks), "10.10.0.2")

    def test_dotenv_loader_reads_backend_env_file_without_replacing_environment(self):
        env_path = Path(self.temp_dir.name) / ".env"
        env_path.write_text(
            "INTENTIQ_RATE_LIMIT_HMAC_KEY=dotenv-test-key-with-at-least-32-bytes\n",
            encoding="utf-8",
        )
        with patch.dict(os.environ, {}, clear=True):
            load_backend_environment(env_path)
            self.assertEqual(get_rate_limit_hmac_key(), b"dotenv-test-key-with-at-least-32-bytes")

        with patch.dict(os.environ, {"INTENTIQ_RATE_LIMIT_HMAC_KEY": "environment-override-key-0123456789"}):
            load_backend_environment(env_path)
            self.assertEqual(get_rate_limit_hmac_key(), b"environment-override-key-0123456789")

    def test_missing_or_short_hmac_secret_fails_closed(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                get_rate_limit_hmac_key()
        with patch.dict(os.environ, {"INTENTIQ_RATE_LIMIT_HMAC_KEY": "too-short"}):
            with self.assertRaises(RuntimeError):
                get_rate_limit_hmac_key()

    @staticmethod
    def make_request(client_host, headers):
        raw_headers = [(name.encode(), value.encode()) for name, value in headers.items()]
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/auth/login",
            "headers": raw_headers,
            "client": (client_host, 50000),
            "server": ("testserver", 80),
            "scheme": "http",
            "query_string": b"",
            "http_version": "1.1",
        }
        return Request(scope)


if __name__ == "__main__":
    unittest.main()
