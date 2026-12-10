"""Where credentials come from. A service config names a secret (`credentials_ref`); it never holds
one. Deployed environments mount secrets as environment variables (Key Vault CSI), so the default
reader reads those."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Protocol

from thirdparty_client.errors import ThirdPartyConfigError

_FIELDS = ("username", "password", "api_key")


class SecretReader(Protocol):
    def get(self, ref: str) -> Mapping[str, str]:
        """The credential fields stored under `ref` (`username`, `password`, `api_key`)."""
        ...


class EnvSecretReader:
    """`THIRDPARTY_<REF>_USERNAME`, `_PASSWORD`, `_API_KEY`; the reference is upper-cased and its
    dashes become underscores (`dnb-direct-plus` -> `THIRDPARTY_DNB_DIRECT_PLUS_*`)."""

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ = os.environ if environ is None else environ

    def get(self, ref: str) -> Mapping[str, str]:
        prefix = f"THIRDPARTY_{ref.upper().replace('-', '_')}_"
        found = {
            name: value
            for name in _FIELDS
            if (value := self._environ.get(prefix + name.upper(), "").strip())
        }
        if not found:
            raise ThirdPartyConfigError(f"no credentials: set {prefix}USERNAME/PASSWORD or API_KEY")
        return found
