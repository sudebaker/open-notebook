"""
Password hashing helpers based on PBKDF2-HMAC-SHA256.

Encoded hashes self-describe their scheme and cost so the parameters can be
raised later without invalidating stored passwords::

    pbkdf2v1$<iterations>$<salt_hex>$<hash_hex>

The salt and digest are lowercase hexadecimal; salts are 16 bytes and digests
32 bytes. Verification treats every malformed input as a failed match rather
than raising, so callers can decide how to handle bad credentials.
"""

import hashlib
import hmac
import secrets

PASSWORD_HASH_SCHEME = "pbkdf2v1"
PASSWORD_HASH_ITERATIONS = 600_000

SALT_BYTES = 16
DIGEST_BYTES = 32
MIN_ITERATIONS = 1
MAX_ITERATIONS = 10_000_000


def hash_password(password: str, *, iterations: int = PASSWORD_HASH_ITERATIONS) -> str:
    """
    Hash a password with a fresh random salt.

    Args:
        password: Plaintext password to hash.
        iterations: PBKDF2 iteration count; defaults to the current policy.

    Returns:
        The encoded hash in ``pbkdf2v1$<iterations>$<salt_hex>$<hash_hex>``
        form.
    """
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"{PASSWORD_HASH_SCHEME}${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """
    Check a password against an encoded hash.

    Any malformed or unsupported encoding yields ``False``; this function
    never raises on bad input and compares digests in constant time.

    Args:
        password: Plaintext password to check.
        encoded: Stored encoded hash.

    Returns:
        ``True`` only when the password matches the stored hash.
    """
    try:
        scheme, iterations_text, salt_hex, digest_hex = encoded.split("$")
        if scheme != PASSWORD_HASH_SCHEME:
            return False

        iterations = int(iterations_text)
        if not MIN_ITERATIONS <= iterations <= MAX_ITERATIONS:
            return False

        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        if len(salt) != SALT_BYTES or len(expected) != DIGEST_BYTES:
            return False

        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, iterations
        )
    except (AttributeError, TypeError, ValueError, UnicodeError):
        return False

    return hmac.compare_digest(candidate, expected)
