"""Transport authentication primitives with no secret serialization."""
from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping

from amxfl.governance.models import Principal


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class TokenAuthenticator:
    """In-memory bearer-token authenticator.

    Only SHA-256 digests of tokens are retained; plaintext tokens are not stored
    on instances, serialized, or logged. Prefer constructing from tokens loaded
    at runtime from a secret manager/environment via ``from_tokens``.
    """

    def __init__(self, token_digests: Mapping[str, Principal]) -> None:
        self._token_digests: dict[str, Principal] = {
            digest: principal.model_copy(deep=True)
            for digest, principal in token_digests.items()
        }

    @classmethod
    def from_tokens(
        cls, tokens: Mapping[str, Principal]
    ) -> "TokenAuthenticator":
        return cls(
            {
                _token_digest(token): principal.model_copy(deep=True)
                for token, principal in tokens.items()
            }
        )

    def authenticate(self, token: str | None) -> Principal | None:
        if not token or not isinstance(token, str):
            return None
        candidate = _token_digest(token)
        matched: Principal | None = None
        for digest, principal in self._token_digests.items():
            if hmac.compare_digest(candidate, digest):
                matched = principal.model_copy(deep=True)
        return matched

    def __repr__(self) -> str:
        return f"TokenAuthenticator(entries={len(self._token_digests)})"
