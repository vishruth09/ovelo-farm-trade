"""Verification of Google Identity Services ID tokens ("Sign in with Google").

The browser receives a Google-signed JWT (the "credential"). We verify its RS256 signature against Google's
published keys, the audience (our client ID), the issuer and expiry, and require a verified email.
No Google client secret is involved and no Google API call is made on behalf of the user.
"""
from functools import lru_cache

import jwt
from jwt import PyJWKClient

from app.core.config import settings
from app.core.errors import DomainError, Unauthorized

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")


@lru_cache
def _jwks() -> PyJWKClient:
    # PyJWKClient caches Google's signing keys and refetches when a new key id appears.
    return PyJWKClient(GOOGLE_CERTS_URL, cache_keys=True, lifespan=3600, timeout=10)


def verify_google_credential(credential: str) -> dict:
    """Return the verified claims (sub, email, name, ...) or raise Unauthorized."""
    if not settings.GOOGLE_CLIENT_ID:
        raise DomainError("Google sign-in is not configured on this server.", code="google_not_configured", status_code=503)
    try:
        key = _jwks().get_signing_key_from_jwt(credential).key
        claims = jwt.decode(
            credential,
            key,
            algorithms=["RS256"],
            audience=settings.GOOGLE_CLIENT_ID,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            leeway=30,
        )
    except jwt.PyJWKClientConnectionError as e:
        raise DomainError("Could not reach Google to verify sign-in. Try again.", code="google_unreachable", status_code=503) from e
    except jwt.PyJWTError as e:
        raise Unauthorized("Google sign-in could not be verified.") from e
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise Unauthorized("Google sign-in could not be verified.")
    if not claims.get("email") or not claims.get("email_verified"):
        raise Unauthorized("Your Google account has no verified email address.")
    return claims
