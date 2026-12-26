import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vicohome_mqtt" / "app"))

from vicohome import AuthError, VicohomeClient, VicohomeError, birdnee_signature  # noqa: E402

DROPPED = requests.ConnectionError(
    "('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))")


class FakeResponse:
    def __init__(self, body: str, status: int = 200) -> None:
        self.text = body
        self.status_code = status

    def json(self):
        import json
        return json.loads(self.text)


class FakeSession:
    """Plays back a list of outcomes: an exception to raise or a response to return."""

    def __init__(self, outcomes) -> None:
        self.outcomes = list(outcomes)
        self.calls = []
        self.requests = []
        self.headers = {}

    def _record(self, method, url, kwargs):
        self.calls.append(url)
        self.requests.append((method, url, kwargs))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def post(self, url, **kwargs):
        return self._record("POST", url, kwargs)

    def get(self, url, **kwargs):
        return self._record("GET", url, kwargs)


def make_client(tmp_path, outcomes, token="test-token"):
    client = VicohomeClient("user@example.com", "not-a-real-password",
                            token_file=str(tmp_path / "token.json"))
    client._session = FakeSession(outcomes)
    client._token = token
    return client


DEVICES_OK = FakeResponse('{"result": 0, "data": {"list": []}}')
LOGIN_OK = FakeResponse('{"result": 0, "data": {"token": {"token": "new-test-token"}}}')


def test_dropped_connection_is_retried_once(tmp_path):
    client = make_client(tmp_path, [DROPPED, DEVICES_OK])
    assert client.devices() == []
    assert len(client._session.calls) == 2


def test_second_drop_in_a_row_still_fails(tmp_path):
    client = make_client(tmp_path, [DROPPED, DROPPED])
    with pytest.raises(VicohomeError, match="ConnectionError"):
        client.devices()
    assert len(client._session.calls) == 2


def test_timeouts_are_not_retried(tmp_path):
    for timeout in (requests.ReadTimeout(), requests.ConnectTimeout()):
        client = make_client(tmp_path, [timeout, DEVICES_OK])
        with pytest.raises(VicohomeError):
            client.devices()
        assert len(client._session.calls) == 1


def test_login_retries_a_dropped_connection(tmp_path):
    client = make_client(tmp_path, [DROPPED, LOGIN_OK, DEVICES_OK], token="")
    assert client.devices() == []
    assert client._token == "new-test-token"
    assert len(client._session.calls) == 3


def test_an_html_error_page_is_an_outage_not_a_login_problem(tmp_path):
    client = make_client(tmp_path, [FakeResponse("<html>502 Bad Gateway</html>", 502)])
    with pytest.raises(VicohomeError, match="non-JSON") as err:
        client.devices()
    assert not isinstance(err.value, AuthError)
    assert len(client._session.calls) == 1   # no second login round


def test_http_401_still_logs_in_again(tmp_path):
    client = make_client(tmp_path, [FakeResponse("", 401), LOGIN_OK, DEVICES_OK])
    assert client.devices() == []
    assert client._token == "new-test-token"


def test_an_expired_login_logs_in_again(tmp_path):
    expired = FakeResponse('{"code": -1023, "msg": "LOG_IN_EXPIRED"}')
    client = make_client(tmp_path, [expired, LOGIN_OK, DEVICES_OK])
    assert client.devices() == []
    assert client._token == "new-test-token"


@pytest.mark.parametrize("url, gets_token", [
    ("https://api-us.vicohome.io/x.m3u8", True),
    ("https://media.vicoo.tech/a.jpg", True),
    ("http://api-us.vicohome.io/x.m3u8", False),                 # never over plain HTTP
    ("https://storage.example.com/a.jpg?src=vicohome.io", False),
    ("https://vicohome.io.example.com/a.jpg", False),
    ("https://notvicohome.io/a.jpg", False),
    ("https://api.app.birdnee.com/api/v1/platform/token/a4x", False),
])
def test_the_token_only_goes_to_the_api_hosts(tmp_path, url, gets_token):
    client = make_client(tmp_path, [])
    assert ("Authorization" in client._auth_headers(url)) is gets_token


BIRDNEE_LOGIN_OK = FakeResponse('{"code": 0, "data": {"token": "fake-birdnee-jwt", "emailVerified": true}}')
BIRDNEE_A4X_OK = FakeResponse(
    '{"code": 0, "data": {"token": "fake-a4x-token", "region": "US", "tenantID": "birdnee", "language": "en"}}')


def make_birdnee_client(tmp_path, outcomes, region="us", token=""):
    client = VicohomeClient("user@example.com", "not-a-real-password", region=region,
                            token_file=str(tmp_path / "token.json"), provider="birdnee")
    client._session = FakeSession(outcomes)
    client._token = token
    return client


def test_birdnee_login_signs_requests_and_exchanges_token(tmp_path):
    import json
    ticket_ok = FakeResponse('{"code": 0, "data": {"ticket": "fake-ticket"}}')
    client = make_birdnee_client(tmp_path, [BIRDNEE_LOGIN_OK, BIRDNEE_A4X_OK, DEVICES_OK, ticket_ok])
    assert client.devices() == []
    assert client._token == "fake-a4x-token"

    (m1, u1, kw1), (m2, u2, kw2), (m3, u3, kw3) = client._session.requests[:3]
    assert (m1, u1) == ("POST", "https://api.app.birdnee.com/api/v1/users/login")
    body1 = kw1["data"].decode()
    assert json.loads(body1) == {
        "email": "user@example.com", "password": "not-a-real-password",
        "captchaID": "", "captchaToken": "", "regionID": "235"}
    ts1 = int(kw1["headers"]["X-Timestamp"])
    assert kw1["headers"]["X-Signature"] == birdnee_signature("/v1/users/login", ts1, body=body1)

    assert (m2, u2) == ("GET", "https://api.app.birdnee.com/api/v1/platform/token/a4x")
    body2 = kw2["data"].decode()
    assert body2 == "{}"
    ts2 = int(kw2["headers"]["X-Timestamp"])
    assert kw2["headers"]["X-Signature"] == birdnee_signature("/v1/platform/token/a4x", ts2, body=body2)
    assert kw2["headers"]["Authorization"] == "Bearer fake-birdnee-jwt"

    assert (m3, u3) == ("POST", "https://api-us.vicohome.io/device/listuserdevices")
    assert kw3["headers"]["Authorization"] == "fake-a4x-token"

    # WebRTC ticket carries the tenantID returned by Birdnee, and token.json reloads it across restarts.
    client.webrtc_ticket("cam0001")
    assert client._session.requests[3][2]["json"]["app"]["tenantId"] == "birdnee"
    reloaded = VicohomeClient("user@example.com", "not-a-real-password",
                              token_file=str(tmp_path / "token.json"), provider="birdnee")
    assert reloaded._token == "fake-a4x-token" and reloaded._tenant_id == "birdnee"


def test_birdnee_eu_region_and_token_refresh_on_rejection(tmp_path):
    a4x_eu = FakeResponse(
        '{"code": 0, "data": {"token": "fresh-eu-token", "region": "EU", "tenantID": "birdnee"}}')
    client = make_birdnee_client(
        tmp_path,
        [FakeResponse('{"code": -1026, "msg": "token invalid"}'),
         DROPPED, BIRDNEE_LOGIN_OK, DROPPED, a4x_eu, DEVICES_OK],
        region="eu", token="stale-a4x-token")
    assert client.devices() == []
    assert client._token == "fresh-eu-token"
    assert client.country == "EU" and client.base == "https://api-eu.vicoo.tech"
    # Login sent EU regionID ("78"), and re-login after rejection asked Birdnee to refresh the A4x token.
    login_req = next(kw for m, u, kw in client._session.requests if u.endswith("/v1/users/login"))
    a4x_req = next(kw for m, u, kw in client._session.requests if u.endswith("/v1/platform/token/a4x"))
    assert '"regionID":"78"' in login_req["data"].decode()
    assert a4x_req["data"].decode() == '{"refresh":"1"}'


def test_birdnee_refusal_does_not_retry_login_or_leak_secrets(tmp_path, caplog):
    bad = FakeResponse('{"code": 1001080, "data": {}, "msg": "LoginFailed"}')
    client = make_birdnee_client(tmp_path, [bad])
    with pytest.raises(AuthError, match="LoginFailed") as err:
        client.devices()
    assert len(client._session.calls) == 1   # a wrong password must not fire a second login attempt
    assert "not-a-real-password" not in str(err.value)
    assert "not-a-real-password" not in caplog.text


def test_token_cache_is_isolated_between_providers(tmp_path):
    vico = make_client(tmp_path, [LOGIN_OK], token="")
    vico.login()
    # A cached Vicohome token (or legacy cache without "provider") loads for vicohome, not birdnee.
    assert VicohomeClient("user@example.com", "pw", token_file=str(tmp_path / "token.json"))._token == "new-test-token"
    assert VicohomeClient("user@example.com", "pw", token_file=str(tmp_path / "token.json"),
                          provider="birdnee")._token == ""


def test_birdnee_over_real_http_sends_signed_body_on_get_and_post(tmp_path):
    """End-to-end wire check over a real HTTP server (verifies urllib3 sends the signed JSON body on GET too)."""
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    seen = []

    class FakeBirdneeAndA4x(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, payload, status=200):
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _handle(self, method):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            seen.append((method, self.path, body, dict(self.headers)))
            if self.path.startswith("/api/"):
                ts = int(self.headers.get("X-Timestamp") or 0)
                if self.headers.get("X-Signature") != birdnee_signature(self.path, ts, body=body) or not body:
                    return self._reply({"code": 400, "data": {}, "msg": "ErrRequestBodyParse"}, 400)
            if (method, self.path) == ("POST", "/api/v1/users/login"):
                return self._reply({"code": 0, "data": {"token": "wire-jwt"}})
            if (method, self.path) == ("GET", "/api/v1/platform/token/a4x"):
                if self.headers.get("Authorization") != "Bearer wire-jwt":
                    return self._reply({"code": 401, "data": {}, "msg": "Unauthorized"}, 401)
                return self._reply({"code": 0, "data": {"token": "wire-a4x", "region": "US", "tenantID": "birdnee"}})
            if (method, self.path) == ("POST", "/device/listuserdevices"):
                if self.headers.get("Authorization") != "wire-a4x":
                    return self._reply({"code": -1026, "msg": "token invalid"})
                return self._reply({"code": 0, "data": {"list": [{"serialNumber": "cam0001", "deviceName": "Feeder"}]}})
            return self._reply({"code": 404, "msg": "not found"}, 404)

        def do_POST(self):
            self._handle("POST")

        def do_GET(self):
            self._handle("GET")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeBirdneeAndA4x)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        client = VicohomeClient("user@example.com", "not-a-real-password",
                                api_base=base, birdnee_base=f"{base}/api",
                                token_file=str(tmp_path / "token.json"), provider="birdnee")
        devs = client.devices()
        assert len(devs) == 1 and devs[0].serial == "cam0001"
        assert [(m, p) for m, p, _, _ in seen] == [
            ("POST", "/api/v1/users/login"),
            ("GET", "/api/v1/platform/token/a4x"),
            ("POST", "/device/listuserdevices"),
        ]
    finally:
        srv.shutdown()
        srv.server_close()


def test_media_links_are_only_fetched_over_https(tmp_path):
    client = make_client(tmp_path, [])            # no outcomes: any request would fail the test
    for url in ("http://192.0.2.7/x.jpg", "file:///data/options.json", "ftp://example.com/x", "not a url"):
        assert client.download(url) is None and client.fetch_text(url) is None
    assert client._fetchable("https://media.example.com/x.jpg")


def test_a_test_cloud_on_http_may_serve_http_media(tmp_path):
    client = VicohomeClient("user@example.com", "not-a-real-password", api_base="http://127.0.0.1:8765",
                            token_file=str(tmp_path / "token.json"))
    assert client._fetchable("http://127.0.0.1:8765/img/x") and not client._fetchable("file:///etc/hostname")


def _redirecting_server(hops):
    """A local server: /a redirects along `hops`, /ok answers. Returns (server, paths asked for)."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            asked.append((self.path, self.headers.get("Authorization")))
            if self.path in hops:
                self.send_response(302)
                self.send_header("Location", hops[self.path])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = b"#EXTM3U"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, asked


def test_a_redirect_is_followed_only_to_an_address_that_passes_the_check(tmp_path):
    server, asked = _redirecting_server({"/a": "/ok", "/file": "file:///etc/passwd", "/ftp": "ftp://192.0.2.1/x",
                                         "/loop": "/loop"})
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        client = VicohomeClient("a@example.com", "pw", api_base=base, token_file=str(tmp_path / "t.json"))
        assert client.fetch_text(f"{base}/a") == "#EXTM3U"      # a redirect within what is allowed still works
        assert client.fetch_text(f"{base}/file") is None and client.download(f"{base}/ftp") is None
        assert client.fetch_text(f"{base}/loop") is None
        assert [p for p, _ in asked].count("/loop") == 4         # the first request and three redirects, no more
    finally:
        server.shutdown()


def test_a_redirect_from_https_to_plain_http_is_refused(tmp_path, monkeypatch):
    client = make_client(tmp_path, [])
    hop = FakeResponse("", status=302)
    hop.headers = {"Location": "http://192.0.2.10/admin"}
    hop.close = lambda: None
    got = []
    monkeypatch.setattr(client._session, "get", lambda url, **kw: (got.append((url, kw)), hop)[1], raising=False)
    assert client.download("https://media.example/i.jpg") is None
    assert len(got) == 1 and got[0][1]["allow_redirects"] is False


@pytest.mark.parametrize("serial", ["cam/../x", "cam#", "+", "cam 1", "", "x" * 65])
def test_a_serial_that_cannot_be_an_mqtt_topic_is_left_out(serial):
    from vicohome import parse_device, parse_event
    assert parse_device({"serialNumber": serial}) is None
    assert parse_event({"traceId": "visit001", "serialNumber": serial, "timestamp": 1_700_000_000}) is None
    assert parse_device({"serialNumber": "AB12cd_34-x"}).serial == "AB12cd_34-x"
