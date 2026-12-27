"""Small client for the Vicohome cloud API (and Birdnee's login wrapper around it).

Nothing in here logs the password or the token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
import urllib3

LOG = logging.getLogger("vicohome.api")

API_BASES = {
    "us": "https://api-us.vicohome.io",
    "eu": "https://api-eu.vicoo.tech",
}

BIRDNEE_API_BASE = "https://api.app.birdnee.com/api"
# Public request-signing key from the Birdnee mobile client (HMAC-SHA256 over path, timestamp, query and body).
BIRDNEE_SIGN_KEY = b"05ab2f8409d24f2b8f1366133e0b70ae"
# Birdnee /v2/regions country ids for its two service regions (US -> server "US", GB -> server "EU").
BIRDNEE_REGION_IDS = {"us": "235", "eu": "78"}
DEFAULT_TENANT_ID = "vicoo"

# Hosts that get the API token on a download. Matched on the URL's host name, not anywhere in the URL.
TOKEN_DOMAINS = ("vicohome.io", "vicoo.tech")

# A camera's serial goes into MQTT topics and entity ids, so only these characters are taken from the cloud.
SERIAL_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
MAX_REDIRECTS = 3

# Error codes the API uses when the session is no longer valid.
AUTH_ERROR_CODES = {-1023, -1024, -1025, -1026, -1027}


class VicohomeError(Exception):
    """API call failed."""


class AuthError(VicohomeError):
    """Login failed or the token was rejected."""


@dataclass
class Event:
    trace_id: str
    serial: str
    camera_name: str
    timestamp: float  # unix seconds
    bird: str
    latin: str
    confidence: float | None  # 0-100, None if the API gave nothing
    period: float | None
    image_url: str
    keyshot_url: str
    video_url: str
    received_all_slice: bool = True
    raw_keys: list[str] = field(default_factory=list)

    @property
    def identified(self) -> bool:
        return self.bird.lower() not in ("", "unidentified", "unknown")


@dataclass
class Device:
    serial: str
    name: str
    model: str
    ip: str
    battery: int | None
    signal: int | None
    charging: bool | None
    wifi_channel: int | None
    location: str
    network: str
    mac: str


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def parse_timestamp(value: Any) -> float | None:
    """The API sends unix seconds; accept milliseconds and numeric strings too."""
    ts = _num(value)
    if ts is None:
        return None
    if ts > 1e12:  # milliseconds
        ts /= 1000.0
    return ts


def normalise_confidence(value: Any) -> float | None:
    conf = _num(value)
    if conf is None:
        return None
    if 0 < conf <= 1:
        conf *= 100.0
    return round(conf, 1)


def parse_event(raw: dict[str, Any]) -> Event | None:
    trace_id = raw.get("traceId")
    serial = raw.get("serialNumber")
    ts = parse_timestamp(raw.get("timestamp"))
    if not trace_id or not serial or ts is None or not SERIAL_RE.fullmatch(str(serial)):
        return None

    bird, latin, confidence = "Unidentified", "", None
    for info in raw.get("subcategoryInfoList") or []:
        if isinstance(info, dict) and info.get("objectType") == "bird":
            bird = info.get("objectName") or bird
            latin = info.get("birdStdName") or ""
            confidence = normalise_confidence(info.get("confidence"))
            break

    keyshot_url = ""
    for shot in raw.get("keyshots") or []:
        if isinstance(shot, dict) and shot.get("imageUrl"):
            keyshot_url = shot["imageUrl"]
            break

    return Event(
        trace_id=str(trace_id),
        serial=str(serial),
        camera_name=raw.get("deviceName") or f"Camera {serial}",
        timestamp=ts,
        bird=bird,
        latin=latin,
        confidence=confidence,
        period=_num(raw.get("period")),
        image_url=raw.get("imageUrl") or "",
        keyshot_url=keyshot_url,
        video_url=raw.get("videoUrl") or "",
        received_all_slice=bool(raw.get("receivedAllSlice", True)),
        raw_keys=sorted(raw.keys()),
    )


def parse_device(raw: dict[str, Any]) -> Device | None:
    serial = raw.get("serialNumber")
    if not serial or not SERIAL_RE.fullmatch(str(serial)):
        return None

    def as_int(key: str) -> int | None:
        val = _num(raw.get(key))
        return None if val is None else int(val)

    charging = raw.get("isCharging")
    return Device(
        serial=str(serial),
        name=raw.get("deviceName") or f"Camera {serial}",
        model=raw.get("modelNo") or "Camera",
        ip=raw.get("ip") or "",
        battery=as_int("batteryLevel"),
        signal=as_int("signalStrength"),
        charging=None if charging is None else bool(_num(charging)),
        wifi_channel=as_int("wifiChannel"),
        location=raw.get("locationName") or "",
        network=raw.get("networkName") or "",
        mac=raw.get("macAddress") or "",
    )


def birdnee_signature(path: str, timestamp: int, body: str = "",
                      query: dict[str, str] | None = None) -> str:
    """X-Signature header value for a Birdnee API request."""
    canon = path if path.startswith("/") else "/" + path
    if canon != "/api" and not canon.startswith("/api/"):
        canon = "/api" + canon
    q_str = "&".join(f"{k}={query[k]}" for k in sorted(query)) if query else ""
    msg = f"{canon}+{timestamp}+{q_str}+{body}".encode()
    return base64.urlsafe_b64encode(hmac.new(BIRDNEE_SIGN_KEY, msg, hashlib.sha256).digest()).decode("ascii")


class VicohomeClient:
    def __init__(self, email: str, password: str, region: str = "us",
                 api_base: str = "", token_file: str = "/data/token.json",
                 timeout: float = 20.0, provider: str = "vicohome",
                 birdnee_base: str = "") -> None:
        self._email = email
        self._password = password
        self.provider = (provider or "vicohome").strip().lower()
        if self.provider not in ("vicohome", "birdnee"):
            raise ValueError(f"unknown provider: {provider!r}")
        self._region = (region or "us").strip().lower()
        self._explicit_base = bool(api_base)
        self.base = (api_base or API_BASES.get(self._region, API_BASES["us"])).rstrip("/")
        self.country = "EU" if ("-eu" in self.base or "vicoo.tech" in self.base) else "US"
        self.birdnee_base = (birdnee_base or BIRDNEE_API_BASE).rstrip("/")
        self._token_file = token_file
        self._timeout = timeout
        self._tenant_id = DEFAULT_TENANT_ID
        self._refresh_a4x = False
        self._session = requests.Session()
        self._session.headers.update({"Accept": "application/json",
                                      "Content-Type": "application/json",
                                      "User-Agent": "ha-vicohome-mqtt"})
        self._token = self._load_token()
        self._password_refused = False
        self.password_ok = False   # this password has logged in since the start

    def _set_country(self, country: str) -> None:
        self.country = "EU" if country.upper() == "EU" else "US"
        if not self._explicit_base:
            self.base = API_BASES["eu" if self.country == "EU" else "us"]

    # ---- token handling -------------------------------------------------
    def _load_token(self) -> str:
        try:
            with open(self._token_file, encoding="utf-8") as fh:
                data = json.load(fh)
            if (data.get("email") == self._email
                    and data.get("provider", "vicohome") == self.provider
                    and data.get("region", self._region) == self._region
                    and data.get("expires", 0) > time.time()):
                if data.get("tenant_id"):
                    self._tenant_id = str(data["tenant_id"])
                if not self._explicit_base and data.get("country") in ("US", "EU"):
                    self._set_country(data["country"])
                return data.get("token", "")
        except (OSError, ValueError):
            pass
        return ""

    def _save_token(self) -> None:
        try:
            tmp = self._token_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"email": self._email, "provider": self.provider,
                           "region": self._region, "country": self.country,
                           "tenant_id": self._tenant_id, "token": self._token,
                           "expires": time.time() + 20 * 3600}, fh)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self._token_file)
        except OSError as err:
            LOG.warning("Could not cache the API token: %s", err)

    def _auth_headers(self, url: str) -> dict[str, str]:
        """The token only for the API's own hosts over HTTPS (and the configured API base); signed storage links
        need none, and a host that merely has "vicohome.io" somewhere in its URL must not get it."""
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
        ours = host == (urlparse(self.base).hostname or "").lower() or any(
            host == d or host.endswith("." + d) for d in TOKEN_DOMAINS)
        return {"Authorization": self._token} if ours and parts.scheme == "https" and self._token else {}

    def _post_http(self, url: str, **kwargs: Any) -> requests.Response:
        """POST, retrying once on a fresh connection if the server dropped the old one.

        The API closes idle keep-alive connections after less than a minute, about as
        often as the bridge polls, so now and then a request goes out on a connection
        the server is closing and fails with RemoteDisconnected. The calls are reads
        or a login, so sending one again is safe. Timeouts aren't retried, so a cloud
        that is really down doesn't double the wait.
        """
        try:
            return self._session.post(url, timeout=self._timeout, **kwargs)
        except requests.ConnectionError as err:
            if isinstance(err, requests.Timeout):
                raise
            LOG.debug("Connection dropped (%s), retrying once", err.__class__.__name__)
            return self._session.post(url, timeout=self._timeout, **kwargs)

    def _get_http(self, url: str, **kwargs: Any) -> requests.Response:
        """GET, retrying once on a fresh connection if the server dropped the old one."""
        try:
            return self._session.get(url, timeout=self._timeout, **kwargs)
        except requests.ConnectionError as err:
            if isinstance(err, requests.Timeout):
                raise
            LOG.debug("Connection dropped (%s), retrying once", err.__class__.__name__)
            return self._session.get(url, timeout=self._timeout, **kwargs)

    def _birdnee_json(self, method: str, path: str, payload: dict[str, Any],
                      bearer: str = "") -> dict[str, Any]:
        body_str = json.dumps(payload, separators=(",", ":"))
        ts = int(time.time())
        headers = {
            "X-Timestamp": str(ts),
            "X-Signature": birdnee_signature(path, ts, body=body_str),
        }
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        send = self._post_http if method == "POST" else self._get_http
        try:
            resp = send(f"{self.birdnee_base}{path}", data=body_str.encode("utf-8"), headers=headers)
        except requests.RequestException as err:
            raise VicohomeError(f"Birdnee {path} failed: {err.__class__.__name__}") from None
        if resp.status_code in (401, 403):
            raise AuthError(f"Birdnee {path}: HTTP {resp.status_code}")
        text = resp.text.lstrip()
        try:
            body = resp.json() if text.startswith("{") else None
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise VicohomeError(f"Birdnee {path}: non-JSON response (HTTP {resp.status_code})")
        if resp.status_code >= 500:
            raise VicohomeError(f"Birdnee {path}: {body.get('msg', '')} (HTTP {resp.status_code})")
        code = body.get("code", 0)
        if code not in (0, None):
            raise AuthError(f"Birdnee {path} refused: {body.get('msg', '')} (code {code})")
        return body

    def _login_birdnee(self) -> None:
        LOG.info("Logging in to Birdnee (%s)", self.birdnee_base)
        region_id = BIRDNEE_REGION_IDS.get(self._region, BIRDNEE_REGION_IDS["us"])
        auth_body = self._birdnee_json("POST", "/v1/users/login", {
            "email": self._email, "password": self._password,
            "captchaID": "", "captchaToken": "", "regionID": region_id})
        jwt = str((auth_body.get("data") or {}).get("token") or "").strip()
        if not jwt:
            raise AuthError("Birdnee login response had no token")

        a4x_req = {"refresh": "1"} if self._refresh_a4x else {}
        a4x_body = self._birdnee_json("GET", "/v1/platform/token/a4x", a4x_req, bearer=jwt)
        self._refresh_a4x = False
        data = a4x_body.get("data") or {}
        token = str(data.get("token") or "").strip()
        if not token:
            raise AuthError("Birdnee A4x token response had no token")
        tenant_id = str(data.get("tenantID") or "").strip()
        if tenant_id:
            self._tenant_id = tenant_id
        a4x_region = str(data.get("region") or "").strip().upper()
        if a4x_region in ("US", "EU"):
            self._set_country(a4x_region)
        self._token = token
        self.password_ok = True
        self._save_token()

    def password_works(self) -> bool:
        """Whether the password is right. With a login from before a restart it hasn't been used yet, so this
        logs in once; if that fails, the earlier login stays in use. A refused password isn't sent again."""
        if not self.password_ok and self._token and not self._password_refused:
            try:
                self.login()
            except AuthError as err:
                self._password_refused = True
                LOG.warning("The password in the settings was refused; still using the earlier login: %s", err)
            except (VicohomeError, requests.RequestException) as err:
                LOG.debug("Could not check the password: %s", err.__class__.__name__)
        return self.password_ok

    def login(self) -> None:
        if self.provider == "birdnee":
            self._login_birdnee()
            return
        LOG.info("Logging in to Vicohome (%s)", self.base)
        try:
            resp = self._post_http(f"{self.base}/account/login",
                                   json={"email": self._email, "password": self._password,
                                         "loginType": 0})
            body = resp.json()
        except (requests.RequestException, ValueError) as err:
            raise VicohomeError(f"login request failed: {err.__class__.__name__}") from None
        if body.get("result", 0) != 0:
            raise AuthError(f"login refused: {body.get('msg', '')} (code {body.get('result')})")
        token = ((body.get("data") or {}).get("token") or {}).get("token")
        if not token:
            raise AuthError("login response had no token")
        self._token = token
        self.password_ok = True
        self._save_token()

    # ---- requests -------------------------------------------------------
    def _post_once(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._token:
            self.login()
        try:
            resp = self._post_http(f"{self.base}{path}", json=payload,
                                   headers={"Authorization": self._token})
        except requests.RequestException as err:
            raise VicohomeError(f"{path}: {err.__class__.__name__}") from None
        text = resp.text.lstrip()
        if resp.status_code in (401, 403):
            raise AuthError(f"{path}: HTTP {resp.status_code}")
        try:
            body = resp.json() if text.startswith("{") else None
        except ValueError:
            body = None
        if not isinstance(body, dict):
            # An HTML error page from a proxy (502, 503) is an outage, not a bad token: don't log in again for it.
            raise VicohomeError(f"{path}: non-JSON response (HTTP {resp.status_code})")
        code = body.get("code", body.get("result", 0))
        if code not in (0, None):
            msg = str(body.get("msg", ""))
            if code in AUTH_ERROR_CODES or any(w in msg.lower() for w in ("token", "login", "auth")):
                raise AuthError(f"{path}: {msg} (code {code})")
            raise VicohomeError(f"{path}: {msg} (code {code})")
        return body

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._post_once(path, payload)
        except AuthError:
            if not self._token:
                raise
            LOG.info("Token rejected, logging in again")
            self._token = ""
            self._refresh_a4x = True
            return self._post_once(path, payload)

    def events(self, start: float, end: float) -> list[Event]:
        body = self._post("/library/newselectlibrary", {
            "startTimestamp": str(int(start)), "endTimestamp": str(int(end)),
            "language": "en", "countryNo": self.country})
        items = ((body.get("data") or {}).get("list")) or []
        events = [e for e in (parse_event(i) for i in items if isinstance(i, dict)) if e]
        if len(items) != len(events):
            LOG.debug("Skipped %d unparseable events", len(items) - len(events))
        return events

    def webrtc_ticket(self, serial: str) -> dict:
        """Signalling ticket for a live/SD WebRTC session (what the app's getWebRTCTicket returns)."""
        body = {"app": {"appName": "VicoHome", "appType": "Android", "bundle": "com.smartaddx.vicohome",
                        "channelId": 1000, "tenantId": self._tenant_id, "version": 406000877, "versionName": "4.6.0"},
                "countryNo": self.country, "language": "en", "serialNumber": serial,
                "supportUnlimitedWebsocket": True, "verifyDormancyStatus": True, "verify4GVIPStatus": True,
                "needWakeupDevice": False}
        return self._post("/device/getWebrtcTicket", body)

    def sd_card(self, serial: str) -> bool | None:
        """Does the camera report a microSD card (the cloud's Local tab status)? None: the cloud didn't say."""
        try:
            body = self._post("/library/showLocalTab", {"serialNumber": serial})
            for dev in ((body.get("data") or {}).get("sdDevices") or []):
                if dev.get("serialNumber") == serial:
                    return bool(dev.get("hasSdCard"))
        except VicohomeError:
            return None
        return False

    def sd_card_present(self, serial: str) -> bool:
        return self.sd_card(serial) is True

    def devices(self) -> list[Device]:
        body = self._post("/device/listuserdevices", {"language": "en", "countryNo": self.country})
        items = ((body.get("data") or {}).get("list")) or []
        return [d for d in (parse_device(i) for i in items if isinstance(i, dict)) if d]

    def _fetchable(self, url: str) -> bool:
        """Media links come from the cloud's answers: only web addresses are fetched, and plain http only when
        the API itself was pointed at an http address (a test cloud)."""
        try:
            parts = urlparse(url)
        except ValueError:
            return False
        allowed = ("https", "http") if self.base.startswith("http://") else ("https",)
        return parts.scheme.lower() in allowed and bool(parts.hostname)

    def _get_checked(self, url: str) -> requests.Response | None:
        """GET a media link, following at most MAX_REDIRECTS redirects by hand. Every address on the way has to
        pass the same check as the first, and gets the token only if it is one of the API's own hosts. None when
        a redirect points somewhere the bridge doesn't fetch."""
        for _ in range(MAX_REDIRECTS + 1):
            resp = self._session.get(url, timeout=self._timeout, headers=self._auth_headers(url), stream=True,
                                     allow_redirects=False)
            if resp.status_code not in (301, 302, 303, 307, 308):
                return resp
            target = urljoin(url, resp.headers.get("Location") or "")
            resp.close()
            if not self._fetchable(target):
                return None
            url = target
        return None

    def fetch_text(self, url: str, max_bytes: int = 1_000_000) -> str | None:
        """Fetch a small text resource such as an HLS playlist (vicohome.io URLs get the token)."""
        if not self._fetchable(url):
            LOG.debug("Fetch skipped: not an https address")
            return None
        try:
            resp = self._get_checked(url)
            if resp is None:
                LOG.debug("Fetch skipped: redirected to something other than an https address, or too often")
                return None
            if resp.status_code != 200:
                LOG.debug("Fetch failed: HTTP %s", resp.status_code)
                return None
            data = resp.raw.read(max_bytes + 1, decode_content=True)
        except (requests.RequestException, urllib3.exceptions.HTTPError) as err:
            LOG.debug("Fetch failed: %s", err.__class__.__name__)
            return None
        if len(data) > max_bytes:
            LOG.debug("Fetch failed: larger than %d bytes", max_bytes)
            return None
        return data.decode(resp.encoding or "utf-8", "replace")

    def download(self, url: str, max_bytes: int = 8_000_000) -> tuple[bytes, str] | None:
        """Fetch an image. Signed cloud URLs need no auth; vicohome.io ones get the token."""
        if not self._fetchable(url):
            LOG.warning("Image download skipped: not an https address")
            return None
        try:
            resp = self._get_checked(url)
            if resp is None:
                LOG.warning("Image download skipped: redirected to something other than an https address, or too often")
                return None
            if resp.status_code != 200:
                LOG.warning("Image download failed: HTTP %s", resp.status_code)
                return None
            data = resp.raw.read(max_bytes + 1, decode_content=True)
        except (requests.RequestException, urllib3.exceptions.HTTPError) as err:
            LOG.warning("Image download failed: %s", err.__class__.__name__)
            return None
        if len(data) > max_bytes:
            LOG.warning("Image larger than %d bytes, skipped", max_bytes)
            return None
        ctype = resp.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
        if not ctype.startswith("image/"):
            ctype = "image/jpeg"
        return data, ctype
