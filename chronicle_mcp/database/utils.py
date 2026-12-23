"""Utility functions for database operations."""

import re
from difflib import SequenceMatcher
from urllib.parse import unquote, urlparse


def sanitize_url(url: str) -> str:
    """Removes sensitive parameters from a URL's query string and fragment."""
    try:
        parsed = urlparse(url)
    except ValueError:
        # Unparseable: drop everything that could carry a credential.
        return re.split(r"[?#]", url)[0]

    safe_query = _strip_sensitive_params(parsed.query)

    fragment = parsed.fragment
    # Only "k=v&..." fragments (e.g. OAuth implicit flow), not anchors or "/routes".
    if re.match(r"[^=&/?!]+=", fragment):
        fragment = _strip_sensitive_params(fragment)

    reconstructed = parsed._replace(query=safe_query, fragment=fragment)
    return reconstructed.geturl()


def url_in_domain(url: str | None, domain: str) -> bool:
    """Check whether a URL belongs to a domain.

    A domain such as "github.com" matches that host and its subdomains, never
    text elsewhere in the URL. An optional path ("github.com/org") must be a
    prefix of the URL's path. A name without a dot ("github") matches any host
    that contains it.

    Args:
        url: URL to check
        domain: Host to look for, optionally with a scheme, port or path

    Returns:
        True if the URL belongs to the domain
    """
    try:
        parsed = urlparse(url or "")
        host = parsed.hostname or ""
    except ValueError:
        return False

    wanted, _, path = domain.strip().lower().split("://")[-1].partition("/")
    path = path.rstrip("/")
    if path and not f"{parsed.path.lower()}/".startswith(f"/{path}/"):
        return False
    if not wanted or not host:
        return False
    if ":" in wanted:
        return parsed.netloc.rsplit("@", 1)[-1].lower() == wanted
    if "." in wanted:
        return host == wanted or host.endswith(f".{wanted}")
    return wanted in host


def _strip_sensitive_params(params: str) -> str:
    sensitive_params = {
        "token",
        "session",
        "key",
        "password",
        "auth",
        "sid",
        "access_token",
        "api_key",
        "apikey",
        "api-secret",
        "secret",
        "api_token",
        "apitoken",
        "bearer",
        "jwt",
        "csrf",
        "xsrf",
        "nonce",
        "salt",
        "hash",
        "refresh_token",
        "id_token",
        "client_secret",
        "code",
        "sig",
        "signature",
        "x-amz-signature",
        "x-amz-credential",
        "x-amz-security-token",
        "x-goog-signature",
    }

    query_parts = []
    for part in params.split("&"):
        param = part.split("=")[0] if "=" in part else part
        decoded_param = unquote(param)
        param_name = decoded_param.split("=")[0].lower()
        if param_name not in sensitive_params:
            query_parts.append(part)

    return "&".join(query_parts)


def fuzzy_match_score(s1: str, s2: str) -> float:
    """
    Calculates fuzzy match similarity score between two strings.

    Args:
        s1: First string
        s2: Second string

    Returns:
        Similarity score between 0 and 1
    """
    if not s1 or not s2:
        return 0.0

    s1_lower = s1.lower()
    s2_lower = s2.lower()

    if s1_lower == s2_lower:
        return 1.0

    score1 = SequenceMatcher(None, s1_lower, s2_lower).ratio()
    score2 = SequenceMatcher(None, s2_lower, s1_lower).ratio()

    return max(score1, score2)
