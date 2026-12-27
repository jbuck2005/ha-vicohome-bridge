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
from test_sdpoll import _fake  # noqa: E402

CHICAGO = ZoneInfo("America/Chicago")


def at(zone, *when):
    return datetime(*when, tzinfo=ZoneInfo(zone)).timestamp()


def is_night(zone, *when):
    return night.Night(ZoneInfo(zone)).at(at(zone, *when))


def test_nights_from_the_time_zone():
    # Chicago: sunset 4:23 PM and sunrise 7:15 AM on 20 December, 8:29 PM and 5:16 AM on 21 June.
    for when, expected in (((2026, 12, 20, 16, 45), False), ((2026, 12, 20, 17, 0), True),
                           ((2026, 12, 21, 6, 38), True), ((2026, 12, 21, 6, 53), False),
                           ((2026, 6, 21, 20, 50), False), ((2026, 6, 21, 21, 8), True),
                           ((2026, 6, 21, 4, 38), True), ((2026, 6, 21, 4, 54), False)):
        assert is_night("America/Chicago", *when) is expected, when


def test_other_places():
    assert is_night("Australia/Sydney", 2026, 6, 21, 18, 0) and not is_night("Australia/Sydney", 2026, 12, 21, 18, 0)
    assert is_night("US/Central", 2026, 12, 20, 23, 0)           # an old name for the zone
    for month in (6, 12):   # midnight sun and polar night: nothing to wait for
        assert not any(is_night("Arctic/Longyearbyen", 2026, month, 21, h) for h in range(24))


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
    assert not is_night("Etc/GMT+5", 2026, 12, 20, 23, 0)


def test_a_location_beats_the_time_zones_city():
    # Miami shares New York's time zone, but its December sunset is an hour later (5:33 PM against 4:31 PM).
    eastern, when = ZoneInfo("America/New_York"), at("America/New_York", 2026, 12, 20, 17, 30)
    assert night.Night(eastern).at(when)
    assert not night.Night(eastern, 25.8, -80.2).at(when) and not night.Night(eastern, "26", "-80").at(when)
    assert night.Night(eastern, 26, -80).at(when + 3600)
    assert night.Night(ZoneInfo("UTC"), 26, -80).at(when + 3600)     # a location is enough without a city
    assert night.Night(ZoneInfo("Africa/Libreville"), 0, 9).place == (0, 9)   # 0 is a real latitude


def test_whole_degrees_are_close_enough():
    zone = ZoneInfo("Europe/Berlin")
    exact, rough = night.Night(zone, 52.49, 13.49), night.Night(zone, 52, 13)
    for month in (3, 6, 12):
        noon = at("Europe/Berlin", 2026, month, 21, 12)
        assert sum(exact.at(noon + 60 * i) != rough.at(noon + 60 * i) for i in range(1440)) <= 12


@pytest.mark.parametrize("zone, lat, lon", [
    ("America/Chicago", 41, 87), ("America/Chicago", -41, -87), ("Australia/Sydney", 33, 151),   # a wrong sign
    ("America/Chicago", 41, None), ("America/Chicago", None, -87), ("America/Chicago", "", -87),
    ("America/Chicago", 141, -87), ("America/Chicago", float("nan"), -87), ("America/Chicago", "x", "y")])
def test_a_location_that_cannot_be_right_is_ignored(zone, lat, lon, caplog):
    assert night.Night(ZoneInfo(zone), lat, lon).place == night.zone_place(zone)
    said = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(said) == 1 and not any(ch.isdigit() for ch in said[0])   # the values stay out of the log


def test_every_zones_own_city_fits_it():
    rows = (night.files("tzdata") / "zoneinfo" / "zone.tab").read_text().splitlines()
    for zone in (r.split("\t")[2] for r in rows if not r.startswith("#")):
        for month in (1, 7):
            city = night.zone_place(zone)
            assert night.location(*city, ZoneInfo(zone), city, at("UTC", 2026, month, 1)) == city, zone
    kashgar = ZoneInfo("Asia/Shanghai")   # the widest gap between clock and sun
    assert night.location(39, 76, kashgar, night.zone_place("Asia/Shanghai"), at("UTC", 2026, 7, 1)) == (39, 76)


def test_backfill_waits_for_morning_and_loses_nothing(monkeypatch, caplog):
    calls = []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips",
                        lambda api, serial, visits, **kw: (calls.append([t for t, _ in visits]), {})[1])
    b = _fake_bridge("sd_only", 1)
    b.api.sd_card_present = lambda serial: calls.append("asked about the card") or True
    b.night = night.Night(CHICAGO)
    recs = [{"serial": "cam", "trace_id": "late", "timestamp": at("America/Chicago", 2026, 12, 20, 15, 40)}]
    caplog.set_level("INFO")
    for hour in (17, 23):
        bridge.Bridge.sd_backfill(b, at("America/Chicago", 2026, 12, 20, hour, 30), recs, {})
    bridge.Bridge.sd_backfill(b, at("America/Chicago", 2026, 12, 21, 3), recs, {})
    assert calls == [] and b._next_sd_fetch == 0.0            # nothing asked, and no window used up
    assert len([r for r in caplog.records if "It is night" in r.message]) == 1
    bridge.Bridge.sd_backfill(b, at("America/Chicago", 2026, 12, 21, 7, 0), recs, {})
    assert calls == ["asked about the card", ["late"]]


def test_sd_poll_waits_for_morning_and_covers_the_whole_night(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(sdfetch, "poll_sd_recordings",
                        lambda api, serial, start, stop, **kw: (calls.append(start), [])[1])
    b = _fake(tmp_path, {"sd_poll_minutes": 1440})
    b.api = object()
    b.night = night.Night(CHICAGO)
    b.tracker.last_sd_poll = last = at("America/Chicago", 2026, 12, 19, 16, 50)
    bridge.Bridge.sd_poll(b, at("America/Chicago", 2026, 12, 20, 17, 0))
    assert calls == []
    bridge.Bridge.sd_poll(b, at("America/Chicago", 2026, 12, 21, 6, 53))
    assert calls == [last - bridge.SD_POLL_OVERLAP_S]          # 38 hours back: no gap


def test_the_test_button_works_at_night(monkeypatch):
    calls = []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips", lambda api, serial, visits, **kw: (calls.append(serial), {})[1])
    import threading
    b = _fake_bridge("sd_only", 1)
    b.lock, b.sd_testing = threading.Lock(), True
    b.night = types.SimpleNamespace(resting=lambda now: True, at=lambda now: True)
    b.tracker.newest = lambda n: [{"serial": "cam", "trace_id": "visit1", "timestamp": 0}]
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
    assert bridge.Bridge({**opts, "latitude": 42.0, "longitude": -88.0}).night.place == (42, -88)
    assert bridge.Bridge({**opts, "clip_source": "cloud_only"}).night is None
