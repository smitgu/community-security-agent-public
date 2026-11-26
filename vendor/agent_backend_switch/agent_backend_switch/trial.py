"""Loopback request checks and persistent browser binding for a local trial."""
from contextlib import contextmanager
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
from types import MappingProxyType
from urllib.parse import urlencode, urlsplit, urlunsplit

COOKIE = MappingProxyType({"httponly": True, "samesite": "strict", "path": "/"})
_LOCK = threading.RLock()
_HASH = re.compile(r"[0-9a-f]{64}")


def listen_refusal(host: str, *, variable: str = "HOST") -> str | None:
    if host == "localhost":
        return None
    try:
        if ipaddress.ip_address(host).is_loopback:
            return None
    except ValueError:
        pass
    return (f"A local trial listens on this computer only (127.0.0.1 or ::1), not on {host}. "
            f"Unset {variable} to try it.")


def host_allowed(host_header: str, port: int) -> bool:
    if not isinstance(host_header, str) or type(port) is not int or not 1 <= port <= 65535:
        return False
    return host_header.lower() in {f"localhost:{port}", f"127.0.0.1:{port}", f"[::1]:{port}"}


@contextmanager
def _locked(folder):
    with _LOCK:
        fd = os.open(folder / "binding.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                if os.name == "nt":
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _atomic_write(path, value):
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _link_base(web_url, path):
    if not isinstance(web_url, str) or not isinstance(path, str):
        raise ValueError("the trial link needs a loopback web URL and an absolute path")
    try:
        web = urlsplit(web_url)
        port = web.port
        route = urlsplit(path)
    except ValueError:
        raise ValueError("the trial link needs a valid loopback web URL") from None
    if (web.scheme not in {"http", "https"} or web.hostname not in {"localhost", "127.0.0.1", "::1"}
            or web.username is not None or web.password is not None
            or web.path not in {"", "/"} or web.query or web.fragment
            or port is not None and not 1 <= port <= 65535):
        raise ValueError("the trial link must use the loopback web origin only")
    if (not path.startswith("/") or path.startswith("//") or "\\" in path or "?" in path or "#" in path
            or any(ord(char) < 32 for char in path)
            or route.scheme or route.netloc or route.query or route.fragment):
        raise ValueError("the trial link path must stay on the web origin without a query or fragment")
    return urlunsplit((web.scheme, web.netloc, path, "", ""))


class BrowserBinding:
    """Persist hashed browser credentials and consume each local sign-in link once."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self._state_path = self.folder / "browsers.json"
        secret_path = self.folder / "binding-secret"
        with _locked(self.folder):
            if not secret_path.exists():
                if self._state_path.exists():
                    raise ValueError("the trial browser binding secret is missing")
                _atomic_write(secret_path, secrets.token_bytes(32))
            self._secret = secret_path.read_bytes()
            if len(self._secret) != 32:
                raise ValueError("the trial browser binding secret is invalid")
            if not self._state_path.exists():
                self._write({"version": 1, "key": None, "browsers": []})
            self._read()

    def _read(self):
        try:
            value = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError):
            raise ValueError("the trial browser binding state is invalid") from None
        if (not isinstance(value, dict) or set(value) != {"version", "key", "browsers"}
                or type(value["version"]) is not int or value["version"] != 1
                or value["key"] is not None and not self._valid_hash(value["key"])
                or not isinstance(value["browsers"], list)
                or any(not self._valid_hash(item) for item in value["browsers"])
                or len(set(value["browsers"])) != len(value["browsers"])):
            raise ValueError("the trial browser binding state is invalid")
        return value

    @staticmethod
    def _valid_hash(value):
        return isinstance(value, str) and _HASH.fullmatch(value) is not None

    def _write(self, state):
        _atomic_write(self._state_path, (json.dumps(state, sort_keys=True) + "\n").encode("utf-8"))

    def issue_link(self, web_url: str, path: str = "/api/trial/open") -> str:
        base = _link_base(web_url, path)
        key = secrets.token_urlsafe(32)
        with _locked(self.folder):
            state = self._read()
            state["key"] = _digest(key)
            self._write(state)
        return base + "?" + urlencode({"key": key})

    def consume(self, key: str) -> str | None:
        if not isinstance(key, str) or not key:
            return None
        with _locked(self.folder):
            state = self._read()
            if state["key"] is None or not hmac.compare_digest(state["key"], _digest(key)):
                return None
            token = secrets.token_urlsafe(32)
            state["key"] = None
            state["browsers"].append(_digest(token))
            self._write(state)
            return token

    def bound(self, token: str) -> bool:
        if not isinstance(token, str) or not token:
            return False
        hashed = _digest(token)
        with _locked(self.folder):
            return any(hmac.compare_digest(hashed, item) for item in self._read()["browsers"])

    def csrf(self, token: str) -> str:
        if not self.bound(token):
            raise ValueError("the trial browser is not bound")
        return hmac.new(self._secret, token.encode("utf-8"), hashlib.sha256).hexdigest()
