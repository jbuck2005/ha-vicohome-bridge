"""The night pause: when it is night, and that only the bridge's own SD card runs wait for morning."""

import sys
import types
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vicohome_mqtt" / "app"))

import bridge  # noqa: E402
import night  # noqa: E402
import sdfetch  # noqa: E402
from test_bridge import _fake_bridge  # noqa: E402
from test_sdpoll import SERIAL, _fake  # noqa: E402

CHICAGO = ZoneInfo("America/Chicago")


def at(zone, *when):
    return datetime(*when, tzinfo=ZoneInfo(zone)).timestamp()


def is_night(zone, *when):
    return night.Night(ZoneInfo(zone)).at(at(zone, *when))


def test_winter_nights_go_by_the_clock():
    # Dark long before 8 PM and after 6:30 AM, but the last visits of the day still get their clips.
    assert not is_night("America/Chicago", 2026, 12, 20, 19, 59)
    assert is_night("America/Chicago", 2026, 12, 20, 20, 0)
    assert is_night("America/Chicago", 2026, 12, 21, 6, 29)
    assert not is_night("America/Chicago", 2026, 12, 21, 6, 30)


def test_summer_nights_wait_for_dark():
    # Chicago on 21 June: civil dusk about 9:03 PM, civil dawn about 4:42 AM.
    assert not is_night("America/Chicago", 2026, 6, 21, 20, 50)
    assert is_night("America/Chicago", 2026, 6, 21, 21, 20)
    assert is_night("America/Chicago", 2026, 6, 21, 4, 25)
    assert not is_night("America/Chicago", 2026, 6, 21, 5, 0)


def test_other_places():
    assert is_night("Australia/Sydney", 2026, 6, 21, 21, 0) and not is_night("Australia/Sydney", 2026, 12, 21, 20, 15)
    assert not is_night("Europe/Oslo", 2026, 6, 21, 22, 30)      # light until late
    assert not any(is_night("Arctic/Longyearbyen", 2026, 6, 21, h) for h in range(24))   # midnight sun
    assert is_night("US/Central", 2026, 12, 20, 23, 0)           # an old name for the zone


def test_place_of_a_zone():
    assert night.zone_place("America/Chicago") == pytest.approx((41.85, -87.65))
    assert night.zone_place("US/Central") == night.zone_place("America/Chicago")
    assert night.zone_place("America/New_York") == pytest.approx((40.714, -74.006), abs=0.001)   # with seconds
    assert night.zone_place("Etc/GMT+5") is None and night.zone_place("No/Such") is None


def test_every_zone_has_a_readable_place():
    rows = (night.files("tzdata") / "zoneinfo" / "zone.tab").read_text().splitlines()
    zones = [r.split("\t")[2] for r in rows if not r.startswith("#")]
    for zone in zones:
        lat, lon = night.zone_place(zone)
        assert -90 <= lat <= 90 and -180 <= lon <= 180, zone


def test_sun_height():
    noon = datetime(2026, 3, 20, 12, 7, tzinfo=ZoneInfo("UTC")).timestamp()   # solar noon at 0, 0 on the equinox
    assert night.sun_height(noon, 0, 0) == pytest.approx(90, abs=0.5)
    assert night.sun_height(noon, 60, 0) == pytest.approx(30, abs=0.5)
    assert night.sun_height(noon, 0, 180) == pytest.approx(-90, abs=0.5)


def test_unknown_places():
    assert not is_night("UTC", 2026, 12, 20, 23, 0)          # nobody's real local time: never pause
    assert not is_night("Etc/UTC", 2026, 12, 20, 23, 0)
    assert is_night("Etc/GMT+5", 2026, 6, 21, 20, 30)        # local time but no city: the clock alone


def test_backfill_waits_for_morning_and_loses_nothing(monkeypatch, caplog):
    calls = []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips",
                        lambda api, serial, visits, **kw: (calls.append([t for t, _ in visits]), {})[1])
    b = _fake_bridge("sd_only", 1)
    b.api.sd_card_present = lambda serial: calls.append("asked about the card") or True
    b.night = night.Night(CHICAGO)
    recs = [{"serial": "cam", "trace_id": "late", "timestamp": at("America/Chicago", 2026, 12, 20, 19, 40)}]
    caplog.set_level("INFO")
    for hour in (20, 23):
        bridge.Bridge.sd_backfill(b, at("America/Chicago", 2026, 12, 20, hour, 30), recs, {})
    bridge.Bridge.sd_backfill(b, at("America/Chicago", 2026, 12, 21, 3), recs, {})
    assert calls == [] and b._next_sd_fetch == 0.0            # nothing asked, and no window used up
    assert len([r for r in caplog.records if "It is night" in r.message]) == 1
    bridge.Bridge.sd_backfill(b, at("America/Chicago", 2026, 12, 21, 6, 40), recs, {})
    assert calls == ["asked about the card", ["late"]]


def test_sd_poll_waits_for_morning_and_covers_the_whole_night(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(sdfetch, "poll_sd_recordings",
                        lambda api, serial, start, stop, **kw: (calls.append(start), [])[1])
    b = _fake(tmp_path, {"sd_poll_minutes": 1440})
    b.api = object()
    b.night = night.Night(CHICAGO)
    b.tracker.last_sd_poll = last = at("America/Chicago", 2026, 12, 19, 21, 0)   # before the update: a night read
    bridge.Bridge.sd_poll(b, at("America/Chicago", 2026, 12, 20, 21, 30))
    assert calls == []
    bridge.Bridge.sd_poll(b, at("America/Chicago", 2026, 12, 21, 6, 31))
    assert calls == [last - bridge.SD_POLL_OVERLAP_S]          # 33.5 hours back: no gap


def test_the_test_button_works_at_night(monkeypatch):
    calls = []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips", lambda api, serial, visits, **kw: (calls.append(serial), {})[1])
    import threading
    b = _fake_bridge("sd_only", 1)
    b.lock, b.sd_testing = threading.Lock(), True
    b.night = types.SimpleNamespace(resting=lambda now: True, at=lambda now: True)
    b.tracker.newest = lambda n: [{"serial": "cam", "trace_id": "v1", "timestamp": 0}]
    bridge.Bridge.sd_test(b, 1)
    assert calls == ["cam"]


def test_the_pause_is_on_by_default_and_can_be_turned_off(tmp_path, monkeypatch):
    assert bridge.load_options()["sd_night_pause"] is True
    monkeypatch.setenv("TZ", "America/Chicago")
    for name in ("STATE_FILE", "TOKEN_FILE", "LOGINS_FILE", "OPTIONS_FILE"):
        monkeypatch.setattr(bridge, name, str(tmp_path / name))
    monkeypatch.setattr(bridge, "EXTRA_TOKEN_FILE", str(tmp_path / "token-{}.json"))
    monkeypatch.setattr(bridge.Bridge, "_mqtt_client", lambda self: None)
    monkeypatch.setattr(bridge.Bridge, "_clip_maker", lambda self: object())
    opts = {**bridge.load_options(), "email": "a@example.com", "password": "x"}
    assert bridge.Bridge(opts).night.place
    assert bridge.Bridge({**opts, "sd_night_pause": False}).night is None
    assert bridge.Bridge({**opts, "clip_source": "cloud_only"}).night is None
