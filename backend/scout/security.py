"""Security primitives: Argon2id password hashing, sessions, CSRF, URL & text sanitization."""

from __future__ import annotations

import hashlib
import hmac
import html
import re
import secrets
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# OWASP Argon2id guidance: m=19 MiB (19456 KiB), t=2, p=1
_PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19_456,
    parallelism=1,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

# Regex patterns for redacting secrets, query strings and PII before logging or outbound calls
_SECRET_QUERY_KEYS = {"app_id", "app_key", "api_key", "key", "token", "secret", "password"}
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}(?!\w)"
)
_ANTHROPIC_KEY_RE = re.compile(r"sk-ant-[A-Za-z0-9\-_]{10,}")
_OPENAI_KEY_RE = re.compile(r"sk-(?:proj-)?[A-Za-z0-9\-_]{20,}")
_GROQ_KEY_RE = re.compile(r"gsk_[A-Za-z0-9]{20,}")
_GOOGLE_KEY_RE = re.compile(r"AIza[0-9A-Za-z\-_]{25,}")
_HEADCOUNT_LABS_KEY_RE = re.compile(r"\b(?:jc|ar)_live_[A-Za-z0-9._\-]{10,}")
_BEARER_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*")
_URL_SECRET_RE = re.compile(
    r"([?&](?:app_id|app_key|api_key|token|secret|password)=)[^&\s\"']+",
    re.IGNORECASE,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def hash_password(password: str) -> str:
    """Hash a user password using OWASP Argon2id parameters."""
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against an Argon2id hash in constant time."""
    try:
        return bool(_PASSWORD_HASHER.verify(password_hash, password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    """Check whether stored Argon2id parameters need upgrading."""
    return bool(_PASSWORD_HASHER.check_needs_rehash(password_hash))


def generate_opaque_token(nbytes: int = 32) -> str:
    """Generate a cryptographically secure URL-safe token."""
    return secrets.token_urlsafe(nbytes)


def generate_setup_code() -> str:
    """Generate a readable one-time terminal setup code (e.g. ABCD-EFGH-JKLM)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    groups = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3)]
    return "-".join(groups)


def hash_token(token: str) -> str:
    """Return SHA-256 hex digest of an opaque session or setup token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    """Constant-time string comparison for CSRF tokens and digests."""
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def sanitize_url_for_logs(url: str) -> str:
    """Strip sensitive query parameters (especially Adzuna app_id/app_key) from a URL."""
    try:
        parsed = urlparse(url)
        if not parsed.query:
            return url
        cleaned = [
            (k, "[REDACTED]" if k.lower() in _SECRET_QUERY_KEYS else v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        ]
        return urlunparse(parsed._replace(query=urlencode(cleaned)))
    except Exception:
        return _URL_SECRET_RE.sub(r"\1[REDACTED]", url)


def redact_secrets(text: str, extra_secrets: list[str] | None = None) -> str:
    """Redact API keys, bearer tokens, Adzuna query params and explicit secrets from logs."""
    result = _ANTHROPIC_KEY_RE.sub("[REDACTED_ANTHROPIC_KEY]", text)
    result = _OPENAI_KEY_RE.sub("[REDACTED_OPENAI_KEY]", result)
    result = _GROQ_KEY_RE.sub("[REDACTED_GROQ_KEY]", result)
    result = _GOOGLE_KEY_RE.sub("[REDACTED_GEMINI_KEY]", result)
    result = _HEADCOUNT_LABS_KEY_RE.sub("[REDACTED_HEADCOUNT_LABS_KEY]", result)
    result = _BEARER_RE.sub(r"\1[REDACTED]", result)
    result = _URL_SECRET_RE.sub(r"\1[REDACTED]", result)
    if extra_secrets:
        for secret in extra_secrets:
            s = secret.strip()
            if len(s) >= 6:
                result = result.replace(s, "[REDACTED]")
    return result


def minimize_outbound_text(text: str) -> str:
    """Remove contact PII (emails, phone numbers) and control chars before outbound calls."""
    cleaned = _CONTROL_CHARS_RE.sub(" ", text)
    cleaned = _EMAIL_RE.sub("[redacted-email]", cleaned)
    cleaned = _PHONE_RE.sub("[redacted-phone]", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def sanitize_untrusted_ad_text(raw_text: str | None, max_chars: int = 1200) -> str:
    """Strip HTML markup, decode entities safely, neutralize control chars and truncate."""
    if not raw_text:
        return ""
    stripped = _HTML_TAG_RE.sub(" ", raw_text)
    unescaped = html.unescape(stripped)
    cleaned = _CONTROL_CHARS_RE.sub(" ", unescaped)
    cleaned = minimize_outbound_text(cleaned)
    if len(cleaned) > max_chars:
        return cleaned[: max_chars - 1].rstrip() + "…"
    return cleaned


def validate_external_link(url: str | None) -> str | None:
    """Allow only safe http/https URLs (reject javascript:, data:, file:, etc.)."""
    if not url:
        return None
    candidate = url.strip()
    try:
        parsed = urlparse(candidate)
    except Exception:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return candidate


def build_csp_header() -> str:
    """Restrictive Content-Security-Policy for the local Next.js static UI."""
    return (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
