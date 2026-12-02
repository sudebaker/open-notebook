import pytest

from open_notebook.utils.passwords import (
    PASSWORD_HASH_ITERATIONS,
    hash_password,
    verify_password,
)


def test_hash_uses_documented_format_and_default_iterations():
    encoded = hash_password("correct horse battery staple")
    scheme, iterations, salt, digest = encoded.split("$")
    assert scheme == "pbkdf2v1"
    assert int(iterations) == PASSWORD_HASH_ITERATIONS == 600_000
    assert len(bytes.fromhex(salt)) == 16
    assert len(bytes.fromhex(digest)) == 32


def test_verify_accepts_only_the_original_password():
    encoded = hash_password("s3cret", iterations=1)
    assert verify_password("s3cret", encoded) is True
    assert verify_password("S3cret", encoded) is False
    assert verify_password("", encoded) is False


def test_two_hashes_of_the_same_password_use_different_salts():
    first = hash_password("same", iterations=1)
    second = hash_password("same", iterations=1)
    assert first != second
    assert verify_password("same", first)
    assert verify_password("same", second)


@pytest.mark.parametrize(
    "encoded", ["", "plain", "pbkdf2v1$1$zz$00", "pbkdf2v1$x$00$00", "pbkdf2v1$1$00"]
)
def test_malformed_hash_returns_false_instead_of_raising(encoded):
    assert verify_password("anything", encoded) is False


def test_unicode_password_round_trips():
    encoded = hash_password("pässwörd-中文", iterations=1)
    assert verify_password("pässwörd-中文", encoded)
