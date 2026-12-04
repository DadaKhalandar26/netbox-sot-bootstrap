"""Talking to NetBox: the few calls the loader needs, and their pynetbox implementation.

The loader only fetches, creates and updates objects, so :class:`Api` offers just that. Tests use
an in-memory fake instead; nothing else in the package imports pynetbox.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from dotenv import load_dotenv

Record = dict[str, Any]  # one object as NetBox's REST API returns it

MIN_VERSION = (4, 2)  # rack types (4.1) and scoped prefixes/clusters (4.2)
TIMEOUT = 60  # seconds per request
FALSE_WORDS = frozenset({"0", "false", "no", "off"})


class NetBoxError(Exception):
    """NetBox refused a request or could not be reached. The message never holds the token."""


class Api(Protocol):
    def fetch_all(self, endpoint: str) -> list[Record]:
        """Every object at ``endpoint``, such as ``dcim.regions``."""
        ...

    def create(self, endpoint: str, payloads: list[Record]) -> list[Record]:
        """Create objects in one request; returns them as NetBox stored them."""
        ...

    def update(self, endpoint: str, payloads: list[Record]) -> list[Record]:
        """Patch objects (each payload carries its ``id``) in one request."""
        ...


@dataclass(frozen=True)
class Settings:
    url: str
    token: str
    verify_tls: bool = True

    def __repr__(self) -> str:  # keep the token out of logs and tracebacks
        return f"Settings(url={self.url!r}, verify_tls={self.verify_tls})"

    @classmethod
    def from_env(cls) -> Settings:
        """Read ``NETBOX_URL`` / ``NETBOX_TOKEN`` (and ``NETBOX_VERIFY_TLS``).

        A ``.env`` file in the current folder is read first; real environment variables win.
        """
        load_dotenv(Path.cwd() / ".env")
        url = os.environ.get("NETBOX_URL", "").strip().rstrip("/")
        token = os.environ.get("NETBOX_TOKEN", "").strip()
        missing = [
            name for name, value in (("NETBOX_URL", url), ("NETBOX_TOKEN", token)) if not value
        ]
        if missing:
            raise NetBoxError(
                f"{' and '.join(missing)} not set: copy .env.example to .env and fill it in"
            )
        verify = os.environ.get("NETBOX_VERIFY_TLS", "true").strip().lower() not in FALSE_WORDS
        return cls(url, token, verify)


def parse_version(text: str) -> tuple[int, int]:
    """``"4.2.3"`` or ``"v4.2-beta1"`` → ``(4, 2)``."""
    found = re.match(r"v?(\d+)\.(\d+)", text.strip())
    if found is None:
        raise NetBoxError(f"cannot read the NetBox version {text!r}")
    return int(found[1]), int(found[2])


class PynetboxApi:
    """:class:`Api` on top of pynetbox. Every failure becomes a :class:`NetBoxError`."""

    def __init__(self, settings: Settings) -> None:
        import pynetbox  # imported here so the validator and the tests never need it

        self._nb = pynetbox.api(settings.url, token=settings.token)
        session = self._nb.http_session
        session.verify = settings.verify_tls
        send = session.request

        def request_with_timeout(*args: Any, **kwargs: Any) -> Any:
            kwargs.setdefault("timeout", TIMEOUT)  # requests waits forever by default
            return send(*args, **kwargs)

        session.request = request_with_timeout

    def version(self) -> str:
        return str(self._call("read the version", lambda: self._nb.version))

    def fetch_all(self, endpoint: str) -> list[Record]:
        found = self._call(f"list {endpoint}", lambda: list(self._endpoint(endpoint).all()))
        return [dict(record) for record in found]

    def create(self, endpoint: str, payloads: list[Record]) -> list[Record]:
        made = self._call(
            f"create in {endpoint}", lambda: self._endpoint(endpoint).create(payloads)
        )
        return [dict(record) for record in made]

    def update(self, endpoint: str, payloads: list[Record]) -> list[Record]:
        done = self._call(
            f"update in {endpoint}", lambda: self._endpoint(endpoint).update(payloads)
        )
        return [dict(record) for record in done]

    def _endpoint(self, endpoint: str) -> Any:
        app, name = endpoint.split(".")
        return getattr(getattr(self._nb, app), name.replace("-", "_"))

    @staticmethod
    def _call(what: str, action: Any) -> Any:
        import pynetbox
        import requests

        try:
            return action()
        except pynetbox.RequestError as exc:
            status = exc.req.status_code
            raise NetBoxError(f"could not {what}: HTTP {status}: {_short(exc.error)}") from None
        except requests.exceptions.SSLError:
            raise NetBoxError(
                f"could not {what}: the TLS certificate was not trusted "
                "(for a lab NetBox with a self-signed certificate, set NETBOX_VERIFY_TLS=false)"
            ) from None
        except requests.exceptions.RequestException as exc:
            raise NetBoxError(f"could not {what}: {type(exc).__name__}") from None


def _short(text: object, limit: int = 500) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


def connect(settings: Settings) -> PynetboxApi:
    """Open a client and check NetBox is new enough for the dataset."""
    api = PynetboxApi(settings)
    version = api.version()
    if parse_version(version) < MIN_VERSION:
        wanted = ".".join(map(str, MIN_VERSION))
        raise NetBoxError(f"NetBox {version} is too old; the dataset needs {wanted} or newer")
    return api
