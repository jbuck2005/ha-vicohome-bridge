"""Passwords leave the add-on's settings once they have worked (made-up accounts, a fake Supervisor)."""

import json
import logging
import stat
import sys
import types
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vicohome_mqtt" / "app"))

import bridge  # noqa: E402
import logins  # noqa: E402
from logins import SAVED, Logins, account_key, mqtt_key  # noqa: E402
from tracker import Tracker  # noqa: E402
from vicohome import AuthError, VicohomeClient, VicohomeError  # noqa: E402

ONE, TWO = "one@example.com", "two@example.com"


class Reply:
    def __init__(self, data=None, status=200):
        self.data, self.status = data, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"HTTP {self.status}")

    def json(self):
        return {"result": "ok", "data": self.data}


class Home:
    """Supervisor's settings, and a cloud that knows the right passwords. start() is an add-on start."""

    def __init__(self, tmp_path, monkeypatch, options):
        self.tmp, self.options, self.status = tmp_path, options, 200
        self.right = {ONE: "pw1", TWO: "pw2"}
        self.posts, self.tried, self.now = [], [], 1000.0
        self.down = False
        monkeypatch.setenv("SUPERVISOR_TOKEN", "made-up")
        for name, file in (("OPTIONS_FILE", "options.json"), ("TOKEN_FILE", "token.json"),
                           ("EXTRA_TOKEN_FILE", "token-{}.json"), ("LOGINS_FILE", "logins.json")):
            monkeypatch.setattr(bridge, name, str(tmp_path / file))
        monkeypatch.setattr(logins.requests, "get", lambda url, **kw: Reply({"options": self.options}, self.status))
        monkeypatch.setattr(logins.requests, "post", self._post)
        home = self

        def login(client):
            home.tried.append((client._email, client._password))
            if home.down:
                raise VicohomeError("down")
            if home.right[client._email] != client._password:
                raise AuthError("login refused")
            client._token, client.password_ok = "t", True
            client._save_token()

        monkeypatch.setattr(VicohomeClient, "login", login)

    def _post(self, url, json=None, **kw):
        assert url.endswith("/addons/self/options")
        self.posts.append(json["options"])
        if self.status < 400:
            self.options = json["options"]
        return Reply(status=self.status)

    def start(self):
        (self.tmp / "options.json").write_text(json.dumps(self.options))
        self.opts = bridge.load_options()
        self.store = Logins(bridge.LOGINS_FILE, bridge.OPTIONS_FILE, clock=lambda: self.now)
        api = bridge.cloud_api(self.opts, Tracker(str(self.tmp / "state.json"), ZoneInfo("UTC")), self.store)
        self.clients = [a.client for a in getattr(api, "accounts", [])] or [api]
        return self

    def poll(self):
        """What a poll does for the login: use the token, or log in without one."""
        for c in self.clients:
            if not c._token:
                try:
                    c.login()
                except VicohomeError:
                    pass
        self.store.settle()
        self.now += 901
        return self

    def saved(self):
        try:
            return json.loads((self.tmp / "logins.json").read_text())
        except FileNotFoundError:
            return {}


@pytest.fixture
def home(tmp_path, monkeypatch):
    return Home(tmp_path, monkeypatch, {"email": ONE, "password": "pw1", "poll_interval": 60, "extra_accounts": [
        {"email": TWO, "password": "pw2", "region": "eu"}]})


def test_passwords_move_out_of_the_settings_and_survive_a_restart(home, caplog):
    caplog.set_level(logging.DEBUG)
    home.start().poll()
    assert home.options == {"email": ONE, "password": SAVED, "poll_interval": 60,
                            "extra_accounts": [{"email": TWO, "password": SAVED, "region": "eu"}]}
    assert sorted(home.saved().values()) == ["pw1", "pw2"]
    assert stat.S_IMODE((home.tmp / "logins.json").stat().st_mode) == 0o600
    assert "pw1" not in (home.tmp / "options.json").read_text()
    home.start().poll()
    assert [c._password for c in home.clients] == ["pw1", "pw2"] and len(home.posts) == 1
    assert not any(text in caplog.text for text in ("pw1", "pw2", "example.com"))


def test_nothing_moves_before_the_password_has_logged_in(home):
    home.down = True
    home.start().poll()
    assert home.options["password"] == "pw1" and home.saved() == {}
    home.down = False
    home.poll()
    assert home.options["password"] == SAVED


def test_one_refused_account_keeps_its_password_even_if_it_equals_a_saved_one(home):
    home.options["extra_accounts"][0]["password"] = "pw1"    # wrong for account 2, right for account 1
    home.start().poll()
    assert home.options["password"] == SAVED
    assert home.options["extra_accounts"][0]["password"] == "pw1"
    assert home.saved() == {account_key({"email": ONE}): "pw1"}


def test_an_earlier_login_is_checked_once_and_kept_if_the_password_is_refused(home):
    home.start().poll()
    home.right[ONE] = "new"
    home.options["password"] = "typo"
    home.start()
    home.tried.clear()
    home.poll().poll().poll()
    assert home.tried == [(ONE, "typo")]
    assert home.clients[0]._token == "t"                      # still working with the earlier login
    assert home.options["password"] == "typo" and home.saved()[account_key({"email": ONE})] == "pw1"
    home.options["password"] = "new"
    home.start().poll()
    assert home.options["password"] == SAVED and home.saved()[account_key({"email": ONE})] == "new"


def test_an_old_settings_page_saved_again_is_cleaned_at_the_next_start(home):
    home.start().poll()
    home.options = {**home.options, "password": "pw1", "poll_interval": 90}
    home.start().poll()
    assert home.options["password"] == SAVED and home.options["poll_interval"] == 90


def test_a_password_typed_while_running_waits_for_the_restart(home):
    home.start()
    home.options["password"] = "typed later"
    home.poll()
    assert home.options["password"] == "typed later"


def test_no_change_when_supervisor_or_the_disk_refuses(home, monkeypatch):
    home.status = 500
    home.start().poll()
    assert home.options["password"] == "pw1" and home.saved() == {}
    home.status = 200

    def full(*a):
        raise OSError("disk full")
    with monkeypatch.context() as m:
        m.setattr(logins, "write_private", full)
        home.poll()
    assert home.posts == [] and home.options["password"] == "pw1"
    home.poll()
    assert home.options["password"] == SAVED


def test_settings_that_use_secrets_are_left_alone(home):
    home.start()
    home.options = {**home.options, "extra_accounts": [{"email": TWO, "password": "!secret two"}]}
    home.poll()
    assert home.posts == [] and home.saved() == {} and home.options["password"] == "pw1"


def test_removed_and_renamed_accounts(home, caplog):
    home.start().poll()
    home.options["extra_accounts"][0]["email"] = "other@example.com"
    home.start()
    assert len(home.clients) == 1 and "no saved password for account 2" in caplog.text
    assert home.saved() == {account_key({"email": ONE}): "pw1"}


def test_marker_or_blank_without_a_saved_password_stops_with_a_reason(home):
    home.options = {"email": ONE, "password": SAVED}
    with pytest.raises(SystemExit, match="No account to use"):
        home.start()


def test_without_supervisor_the_settings_stay(home, monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN")
    home.start().poll()
    assert home.posts == [] and home.saved() == {}


def test_mqtt_password(home):
    home.options.update(mqtt_host="broker", mqtt_username="u", mqtt_password="mq")
    home.start()
    b = types.SimpleNamespace(ok=False)
    home.store.watch(mqtt_key(home.opts), home.opts["mqtt_password"], lambda: b.ok)
    home.poll()
    assert home.options["mqtt_password"] == "mq"
    b.ok = True
    home.poll()
    assert home.options["mqtt_password"] == SAVED
    home.start()
    assert bridge.mqtt_settings(home.opts, home.store)["password"] == "mq"
    home.opts["mqtt_host"] = "another"
    with pytest.raises(SystemExit, match="type mqtt_password again"):
        bridge.mqtt_settings(home.opts, home.store)
