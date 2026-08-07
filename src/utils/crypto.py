from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.fernet import Fernet

from ..utils.logging import get_logger

logger = get_logger("crypto")

_KEY_FILE = "data/encryption.key"


def _is_production() -> bool:
    return os.environ.get("FPA_ENV", "").strip().lower() in {"production", "prod"}


def _load_or_create_key() -> bytes:
    """Load the Fernet key from env or a local key file (dev fallback).

    Precedence: ``FPA_ENCRYPTION_KEY`` env var > ``data/encryption.key`` file.
    In production (``FPA_ENV=production``) the env var is required and startup
    fails fast — a generated key would make encrypted store tokens
    unrecoverable if the key file is lost.
    """
    env = os.environ.get("FPA_ENCRYPTION_KEY")
    if env:
        try:
            base64.urlsafe_b64decode(env.encode())
            return env.encode()
        except Exception:  # noqa: BLE001
            logger.warning("invalid_encryption_key_env")

    path = Path(_KEY_FILE)
    if path.exists():
        return path.read_bytes()

    if _is_production():
        raise RuntimeError(
            "FPA_ENCRYPTION_KEY must be set when FPA_ENV=production. "
            "Provide a base64-urlsafe Fernet key (see docs/DEPLOYMENT.md)."
        )

    key = Fernet.generate_key()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(key)
    logger.warning(
        "generated_encryption_key",
        path=_KEY_FILE,
        message="Set FPA_ENCRYPTION_KEY env var for production deployments.",
    )
    return key


def get_fernet() -> Fernet:
    return Fernet(_load_or_create_key())


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a provider secret (e.g. a Shopify access token)."""
    return get_fernet().encrypt(plaintext.encode()).decode()


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a value previously produced by :func:`encrypt_secret`."""
    return get_fernet().decrypt(ciphertext.encode()).decode()
