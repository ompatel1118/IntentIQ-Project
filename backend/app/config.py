"""Environment configuration shared by the API and persistence modules."""

from pathlib import Path
import os

from dotenv import load_dotenv

BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]
BACKEND_ENV_FILE = BACKEND_DIRECTORY / ".env"


def load_backend_environment(env_file: Path = BACKEND_ENV_FILE) -> None:
    load_dotenv(env_file, override=False)


load_backend_environment()


def get_rate_limit_hmac_key() -> bytes:
    value = os.getenv("INTENTIQ_RATE_LIMIT_HMAC_KEY", "")
    key = value.encode("utf-8")
    if len(key) < 32:
        raise RuntimeError(
            "INTENTIQ_RATE_LIMIT_HMAC_KEY must be configured with at least 32 bytes."
        )
    return key


def get_trusted_proxy_networks():
    import ipaddress

    raw_value = os.getenv("INTENTIQ_TRUSTED_PROXY_CIDRS", "")
    networks = []
    for value in raw_value.split(","):
        value = value.strip()
        if value:
            networks.append(ipaddress.ip_network(value, strict=False))
    return tuple(networks)

