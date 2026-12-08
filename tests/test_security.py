"""Tests for password hashing, CSRF tokens and redirect safety."""

import unittest

from pyforum.security import (
    check_csrf,
    check_password,
    constant_time_compare,
    csrf_token,
    generate_token,
    hash_password,
    safe_next_url,
)
from pyforum.sessions import Session, sign, unsign


class PasswordTests(unittest.TestCase):
    def test_hash_and_verify(self):
        encoded = hash_password("s3cret")
        self.assertNotIn("s3cret", encoded)
        self.assertTrue(encoded.startswith("pbkdf2_sha256$"))
        self.assertTrue(check_password("s3cret", encoded))

    def test_wrong_password(self):
        encoded = hash_password("s3cret")
        self.assertFalse(check_password("S3cret", encoded))

    def test_salt_makes_hashes_unique(self):
        self.assertNotEqual(hash_password("same"), hash_password("same"))

    def test_malformed_hash_is_false(self):
        for broken in ("", "nonsense", "pbkdf2_sha256$only$two", "md5$1$salt$hash"):
            self.assertFalse(check_password("x", broken))

    def test_non_string_password(self):
        with self.assertRaises(TypeError):
            hash_password(None)

    def test_generate_token_is_url_safe(self):
        token = generate_token(24)
        self.assertTrue(token)
        self.assertTrue(all(char.isalnum() or char in "-_" for char in token))
        self.assertNotEqual(token, generate_token(24))

    def test_constant_time_compare(self):
        self.assertTrue(constant_time_compare("abc", "abc"))
        self.assertFalse(constant_time_compare("abc", "abd"))
        self.assertFalse(constant_time_compare("", ""))


class CsrfTests(unittest.TestCase):
    def test_token_is_stable_and_valid(self):
        session = Session()
        token = csrf_token(session)
        self.assertEqual(token, csrf_token(session))
        self.assertTrue(check_csrf(session, token))

    def test_wrong_or_missing_token(self):
        session = Session()
        csrf_token(session)
        self.assertFalse(check_csrf(session, "nope"))
        self.assertFalse(check_csrf(session, None))

    def test_session_without_token(self):
        self.assertFalse(check_csrf(Session(), "anything"))


class SigningTests(unittest.TestCase):
    def test_roundtrip(self):
        value = sign(b"payload", "key")
        self.assertEqual(unsign(value, "key"), b"payload")

    def test_tampering_is_rejected(self):
        value = sign(b"payload", "key")
        flipped = value[:-1] + ("A" if value[-1] != "A" else "B")
        self.assertIsNone(unsign(flipped, "key"))

    def test_wrong_key(self):
        self.assertIsNone(unsign(sign(b"payload", "key"), "other"))

    def test_garbage(self):
        for value in ("", "abc", "a.b.c", None):
            self.assertIsNone(unsign(value, "key"))


class RedirectTests(unittest.TestCase):
    def test_relative_and_absolute_paths_are_safe(self):
        for target in ("/", "/board/1", "/search?q=python"):
            self.assertEqual(safe_next_url(target), target)

    def test_open_redirects_are_blocked(self):
        for target in (
            "http://evil.test/",
            "https://evil.test/",
            "//evil.test/",
            "javascript:alert(1)",
            "\\\\evil.test",
            "/ok\r\nSet-Cookie: x=1",
            "",
            None,
        ):
            self.assertEqual(safe_next_url(target), "/")

    def test_custom_fallback(self):
        self.assertEqual(safe_next_url("http://evil.test/", fallback="/login"), "/login")


if __name__ == "__main__":
    unittest.main()
