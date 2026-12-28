"""Several accounts in one bridge (extra_accounts), with made-up accounts and cameras."""

import json
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vicohome_mqtt" / "app"))

import bridge  # noqa: E402
from accounts import LOGIN_RETRY_S, Accounts  # noqa: E402
from tracker import Tracker  # noqa: E402
from vicohome import AuthError, VicohomeClient, VicohomeError, parse_device, parse_event  # noqa: E402

NOW = 1_800_000_000.0


def visit(trace, serial, ts=NOW - 60):
    return parse_event({"traceId": trace, "serialNumber": serial, "deviceName": serial, "timestamp": ts,
                        "videoUrl": f"https://v.example/{trace}"})


class FakeClient:
    def __init__(self, serials, visits=()):
        self.serials, self.visits, self.fail, self.windows, self.asked = list(serials), list(visits), None, [], []

    def _check(self):
        if self.fail:
            raise self.fail

    def devices(self):
        self._check()
        return [parse_device({"serialNumber": s, "deviceName": s}) for s in self.serials]

    def events(self, start, end):
        self._check()
        self.windows.append(start)
        return [v for v in self.visits if start <= v.timestamp <= end]

    def sd_card(self, serial):
        self.asked.append(serial)
        return True

    def webrtc_ticket(self, serial):
        self.asked.append(serial)
        return {"result": 0}

    def fetch_text(self, url):
        self.asked.append(url)
        return "playlist"


def make(one, two, polls=None):
    clock = types.SimpleNamespace(now=NOW)
    polls = {"k1": NOW - 60, "k2": NOW - 60} if polls is None else polls
    return Accounts([(1, "k1", one), (2, "k2", two)], polls, 60, clock=lambda: clock.now), clock


def test_each_camera_goes_through_its_own_account():
    one, two = FakeClient(["camA"], [visit("a1", "camA")]), FakeClient(["camB"], [visit("b1", "camB")])
    api, _ = make(one, two)
    assert [d.serial for d in api.devices()] == ["camA", "camB"]
    assert {e.trace_id for e in api.new_events(NOW - 1800, NOW, 24)} == {"a1", "b1"}
    assert api.sd_card_present("camB") and api.webrtc_ticket("camB") and api.fetch_text("https://v.example/b1")
    assert one.asked == [] and two.asked == ["camB", "camB", "https://v.example/b1"]
    assert not api.sd_card_present("unknown") and api.sd_card("unknown") is None
    with pytest.raises(VicohomeError):
        api.webrtc_ticket("unknown")


def test_a_camera_both_accounts_see_counts_once():
    one, two = FakeClient(["camA"], [visit("a1", "camA")]), FakeClient(["camA", "camB"], [visit("other-id", "camA")])
    api, _ = make(one, two)
    assert [d.serial for d in api.devices()] == ["camA", "camB"]
    assert [e.trace_id for e in api.events(NOW - 1800, NOW)] == ["a1"]


def test_one_account_down_leaves_the_other_working_and_loses_no_visits():
    one, two = FakeClient(["camA"]), FakeClient(["camB"])
    api, clock = make(one, two)
    api.devices()
    api.new_events(NOW - 1800, NOW, 24)
    two.fail = AuthError("login refused")
    clock.now = NOW + 60
    assert [d.serial for d in api.devices()] == ["camA"]
    assert isinstance(api.problem, AuthError) and "account 2" in str(api.problem)
    assert [a["status"] for a in api.summary()] == ["ok", "login error"]
    api.new_events(NOW + 60 - 1800, NOW + 60, 24)
    two.fail = None
    clock.now = NOW + 300
    api.devices()
    assert [a["status"] for a in api.summary()] == ["ok", "login error"]   # left alone: no login attempt yet
    later = clock.now = NOW + 60 + LOGIN_RETRY_S + 7200
    two.visits = [visit("missed", "camB", NOW + 500)]
    api.devices()
    assert api.problem is None
    assert [e.trace_id for e in api.new_events(later - 1800, later, 24)] == ["missed"]
    assert api.first_listing == set() and two.windows == [NOW - 1860, NOW - 1800]   # from where it stopped


def test_every_account_down_raises_like_one_client():
    one, two = FakeClient([]), FakeClient([])
    api, clock = make(one, two)
    one.fail, two.fail = AuthError("refused"), json.JSONDecodeError("bad", "x", 0)
    with pytest.raises(VicohomeError) as err:
        api.devices()
    assert not isinstance(err.value, AuthError)   # so the bridge tries the outage again soon
    two.fail = AuthError("refused")
    clock.now = NOW + 120
    with pytest.raises(AuthError):
        api.devices()


def make_bridge(tmp_path, api, tracker):
    b = bridge.Bridge.__new__(bridge.Bridge)
    b.opts, b.api, b.tracker, b.clips = {"bootstrap_hours": 24}, api, tracker, None
    b._no_link, b.live, b.images = set(), [], []
    b._next_look_back = 0.0
    b.ensure_discovery = lambda s: None
    b.handle_image = lambda rec, publish: b.images.append((rec["trace_id"], publish))
    b.publish_live_event = lambda rec, motion=True: b.live.append(rec["trace_id"])
    return b


def test_a_camera_moved_to_a_new_account_keeps_its_history(tmp_path):
    """The visits it had come back under new ids, and those since the move are loaded without firing events."""
    t = Tracker(str(tmp_path / "s.json"), ZoneInfo("UTC"))
    t.ingest([visit("feeder0", "camA", NOW - 7200), visit("feeder1", "camB", NOW - 7200)])
    t.last_poll = NOW - 60
    t.account_polls["k1"] = NOW - 60
    t.set_field("camB", "feeder1", "clip_url", "/local/vicohome/feeder1.mp4")
    one = FakeClient(["camA"])
    two = FakeClient(["camB"], [visit("feeder1-again", "camB", NOW - 7200), visit("feeder2", "camB", NOW - 3600)])
    api, clock = make(one, two, t.account_polls)
    b = make_bridge(tmp_path, api, t)
    api.devices()
    b.cloud_visits(NOW)
    hist = t.cameras["camB"]["history"]
    assert [r["trace_id"] for r in hist] == ["feeder2", "feeder1"]
    assert hist[1]["clip_url"] == "/local/vicohome/feeder1.mp4"
    assert b.live == [] and b.images == [("feeder2", False), ("feeder2", True)]
    two.visits.append(visit("feeder3", "camB", NOW + 30))
    clock.now = NOW + 60
    t.last_poll = NOW
    b.cloud_visits(NOW + 60)
    assert b.live == ["feeder3"]
    t.save()
    assert Tracker(t.path, ZoneInfo("UTC")).account_polls == {"k1": NOW + 60, "k2": NOW + 60}


def test_a_longer_look_back_stops_where_each_account_began():
    """An account's older visits aren't new just because a poll looks further back."""
    one = FakeClient(["camA"], [visit("a1", "camA", NOW - 5 * 3600)])
    two = FakeClient(["camB"], [visit("before", "camB", NOW - 5 * 3600)])
    api, clock = make(one, two, {"k1": NOW - 60})      # the second account is new
    api.devices()
    api.new_events(NOW - 1800, NOW, 1)
    assert two.windows == [NOW - 3600]
    clock.now = NOW + 60
    assert [e.trace_id for e in api.new_events(NOW + 60 - 86400, NOW + 60, 1)] == ["a1"]
    assert two.windows[-1] == NOW - 3600 and api.since == {"k2": NOW - 3600}


def test_accounts_come_from_the_options(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(bridge, "TOKEN_FILE", str(tmp_path / "token.json"))
    monkeypatch.setattr(bridge, "EXTRA_TOKEN_FILE", str(tmp_path / "token-{}.json"))
    monkeypatch.setattr(bridge, "OPTIONS_FILE", str(tmp_path / "none.json"))
    t = Tracker(str(tmp_path / "s.json"), ZoneInfo("UTC"))
    t.last_poll = NOW
    opts = {**bridge.load_options(), "email": "one@example.com", "password": "pw1"}
    assert type(bridge.cloud_api(opts, t)) is VicohomeClient and t.account_polls == {}

    opts["extra_accounts"] = [{"email": "two@example.com", "password": "pw2"},
                              {"email": "ONE@example.com", "password": "pw1"},      # the same login again
                              {"email": "three@example.com"},                       # no password
                              {"email": "four@example.com", "password": "pw4", "provider": "birdnee", "region": "eu"}]
    api = bridge.cloud_api(opts, t)
    assert [a.number for a in api.accounts] == [1, 2, 5]
    assert api.accounts[2].client.provider == "birdnee" and "eu" in api.accounts[2].client.base
    assert list(t.account_polls.values()) == [NOW]          # the first carries on; the others are new
    files = [a.client._token_file for a in api.accounts]
    assert len(set(files)) == 3 and files[0] == str(tmp_path / "token.json")
    for a in api.accounts:
        a.client._token = "made-up"
        a.client._save_token()
    assert "example.com" not in caplog.text and "example.com" not in " ".join(files)

    opts["extra_accounts"] = []
    assert type(bridge.cloud_api(opts, t)) is VicohomeClient and t.account_polls == {}
    assert [p.name for p in tmp_path.glob("token*")] == ["token.json"]   # removed accounts leave no login behind


def test_each_login_uses_its_own_token(tmp_path):
    """Two real clients against a local fake cloud."""
    users = {"one@example.com": ("tok1", "camA"), "two@example.com": ("tok2", "camB")}

    class Cloud(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/account/login":
                out = {"result": 0, "data": {"token": {"token": users[body["email"]][0]}}}
            else:
                cam = next((c for t, c in users.values() if t == self.headers.get("Authorization")), None)
                out = {"code": 0, "data": {"list": [{"serialNumber": cam, "deviceName": cam}]}} if cam \
                    else {"code": -1023, "msg": "LOG_IN_EXPIRED"}
            data = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Cloud)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        clients = [(i, f"k{i}", VicohomeClient(e, "pw", api_base=base, token_file=str(tmp_path / f"{i}.json")))
                   for i, e in enumerate(users, 1)]
        api = Accounts(clients, {}, 60)
        assert [d.serial for d in api.devices()] == ["camA", "camB"]
        clients[1][2]._token = "expired"
        assert [d.serial for d in api.devices()] == ["camA", "camB"] and api.problem is None
    finally:
        srv.shutdown()
