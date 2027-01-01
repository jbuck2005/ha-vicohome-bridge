import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vicohome_mqtt" / "app"))

import bridge  # noqa: E402
from bridge import hours_from  # noqa: E402


def test_refetch_hours_from_payload():
    assert hours_from(b"PRESS", 2) == 2  # the button: use the hours entity's value
    assert hours_from(b"6", 2) == 6
    assert hours_from(b" 3.4 ", 2) == 3
    assert hours_from(b"0", 2) == 1 and hours_from(b"-5", 2) == 1
    assert hours_from(b"100", 2) == 24
    assert hours_from(b"inf", 2) == 2 and hours_from(b"nan", 2) == 2 and hours_from(b"\xff", 2) == 2


import types  # noqa: E402

import pytest  # noqa: E402

import sdfetch  # noqa: E402


class _Clips:
    def busy(self, t): return False
    def path_for(self, t): return Path("/does/not/exist/" + t + ".mp4")
    def url_for(self, t): return "/local/vicohome/" + t + ".mp4"


class _Api:
    def __init__(self, card=True): self.card = card
    def sd_card_present(self, serial): return self.card


def _fake_bridge(mode, hours, card=True):
    b = types.SimpleNamespace()
    b.opts = {"clip_source": mode, "sd_fetch_hours": hours}
    b.clips = _Clips()
    b.tracker = types.SimpleNamespace(set_field=lambda *a: None)
    b.api = _Api(card)
    b._lan_ip = lambda: None
    b._next_sd_fetch = 0.0
    b.night = None
    b.publish_clip_storage = lambda: None
    return b


def test_clip_source_and_sd_fetch_defaults():
    o = bridge.load_options()
    assert o["provider"] == "vicohome"
    assert o["clip_source"] == "cloud_first" and o["sd_fetch_hours"] == 1


def test_sd_only_fetches_every_visit_and_respects_the_interval(monkeypatch):
    calls = []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips",
                        lambda api, serial, visits, **kw: (calls.append((serial, [t for t, _ in visits])), {})[1])
    now = 1_000_000.0
    recs = [{"serial": "cam", "trace_id": "v1", "timestamp": now - 7200},
            {"serial": "cam", "trace_id": "v2", "timestamp": now - 3600}]
    b = _fake_bridge("sd_only", 6)
    bridge.Bridge.sd_backfill(b, now, recs, {})
    assert calls == [("cam", ["v2", "v1"])]            # every visit, newest first
    assert b._next_sd_fetch == now + 6 * 3600          # window advanced by sd_fetch_hours
    bridge.Bridge.sd_backfill(b, now + 60, recs, {})   # before the window reopens: no second wake
    assert calls == [("cam", ["v2", "v1"])]


def test_cloud_only_never_wakes_the_camera(monkeypatch):
    calls = []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips", lambda *a, **k: (calls.append(1), {})[1])
    b = _fake_bridge("cloud_only", 1)
    bridge.Bridge.sd_backfill(b, 1000.0, [{"serial": "cam", "trace_id": "v1", "timestamp": 0}], {})
    assert calls == []


def test_cloud_first_only_fetches_incomplete_short_clips(monkeypatch):
    calls = []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips",
                        lambda api, serial, visits, **k: (calls.append([t for t, _ in visits]), {})[1])
    ev = lambda whole, period: types.SimpleNamespace(received_all_slice=whole, period=period, video_url="u")
    recs = [{"serial": "cam", "trace_id": "done", "timestamp": 0},
            {"serial": "cam", "trace_id": "short", "timestamp": 0, "clip_seconds": 2.0}]
    fresh = {"done": ev(True, 20), "short": ev(False, 20)}
    b = _fake_bridge("cloud_first", 1)
    bridge.Bridge.sd_backfill(b, 1000.0, recs, fresh)
    assert calls == [["short"]]                        # only the incomplete, still-short clip


def test_sd_test_count_from_payload():
    assert bridge.sd_test_count(b"PRESS") == bridge.SD_TEST_DEFAULT
    assert bridge.sd_test_count(b"3") == 3 and bridge.sd_test_count(b"0") == 1
    assert bridge.sd_test_count(b"99") == bridge.SD_MAX_PER_CYCLE
    assert bridge.sd_test_count(b"nan") == bridge.SD_TEST_DEFAULT and bridge.sd_test_count(b"\xff") == 2


def test_sd_test_refetches_the_newest_clips_whatever_the_gates(monkeypatch, tmp_path):
    import threading
    calls = []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips",
                        lambda api, serial, visits, **kw: (calls.append((serial, [t for t, _ in visits])), {})[1])
    recs = [{"serial": "camA", "trace_id": f"camA-{i}", "timestamp": 100 - i} for i in range(4)]
    recs.append({"serial": "camB", "trace_id": "camB-0", "timestamp": 50, "sd_tries": 9, "clip_seconds": 30})
    recs.append({"serial": "camB", "trace_id": "../odd id", "timestamp": 99})   # can't name a file: left out
    b = _fake_bridge("cloud_first", 24)
    b._next_sd_fetch = 1e12                       # the regular window is far off: the test ignores it
    b.lock = threading.Lock()
    b.sd_testing = True
    b.tracker = types.SimpleNamespace(set_field=lambda *a: None,
                                      newest=lambda n: sorted(recs, key=lambda r: -r["timestamp"])[:n])
    out = bridge.Bridge.sd_test(b, 2)
    assert calls == [("camA", ["camA-0", "camA-1"]), ("camB", ["camB-0"])]   # newest per camera, tries and clips ignored
    assert out == {"cameras": 2, "asked": 3, "saved": 0}
    assert b._next_sd_fetch == 1e12 and b.sd_testing is False


def test_sd_test_never_wakes_a_cloud_only_camera(monkeypatch):
    import threading
    calls = []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips", lambda *a, **k: (calls.append(1), {})[1])
    b = _fake_bridge("cloud_only", 1)
    b.lock = threading.Lock()
    b.tracker = types.SimpleNamespace(newest=lambda n: [{"serial": "cam", "trace_id": "v1", "timestamp": 0}])
    assert bridge.Bridge.sd_test(b, 2) is None and calls == []


def test_sd_only_tries_birds_first_and_replaces_cloud_stand_ins(monkeypatch, tmp_path):
    calls, kws = [], []
    monkeypatch.setattr(sdfetch, "fetch_sd_clips",
                        lambda api, serial, visits, **kw: (calls.append([t for t, _ in visits]), kws.append(kw), {})[2])
    now = 1_000_000.0
    have = tmp_path / "stand_in.mp4"
    have.write_bytes(b"x")
    card = tmp_path / "card.mp4"
    card.write_bytes(b"x")
    recs = [{"serial": "cam", "trace_id": f"u{i}", "timestamp": now - 600 - i, "bird": "Unidentified"}
            for i in range(8)]
    recs += [{"serial": "cam", "trace_id": "jay", "timestamp": now - 9000, "bird": "Blue Jay"},
             {"serial": "cam", "trace_id": "stand_in", "timestamp": now - 700, "bird": "Unidentified",
              "clip_src": "cloud", "clip_seconds": 8},
             {"serial": "cam", "trace_id": "card", "timestamp": now - 650, "bird": "Cardinal",
              "clip_src": "sd", "clip_seconds": 30}]
    b = _fake_bridge("sd_only", 1)
    b.clips.path_for = lambda t: tmp_path / (t + ".mp4")
    bridge.Bridge.sd_backfill(b, now, recs, {})
    batch = calls[0]
    assert batch[0] == "jay"                  # a named bird goes first, however old
    assert "card" not in batch                # the card's clip is already whole
    assert len(batch) == bridge.SD_MAX_PER_CYCLE
    assert "info" in kws[0]


def test_sd_tries_only_count_when_the_camera_listed_its_card(monkeypatch):
    seen = {}
    b = _fake_bridge("sd_only", 1)
    b.tracker = types.SimpleNamespace(set_field=lambda s, t, k, v: seen.__setitem__((t, k), v))
    recs = [{"serial": "cam", "trace_id": "v1", "timestamp": 0}]
    monkeypatch.setattr(sdfetch, "fetch_sd_clips", lambda *a, **kw: {})   # no link: never listed
    bridge.Bridge.sd_backfill(b, 1000.0, recs, {})
    assert ("v1", "sd_tries") not in seen
    monkeypatch.setattr(sdfetch, "fetch_sd_clips", lambda *a, info, **kw: (info.update(listed=True), {})[1])
    b._next_sd_fetch = 0.0
    bridge.Bridge.sd_backfill(b, 1000.0, recs, {})
    assert seen[("v1", "sd_tries")] == 1


def test_clip_keep_holds_a_busy_days_clips(tmp_path, monkeypatch):
    from collections import namedtuple
    now = 1_000_000.0
    recs = [{"trace_id": f"t{i}", "timestamp": now - i * 300} for i in range(400)]   # 289 in the last 24 h (both ends)
    b = types.SimpleNamespace(budget=types.SimpleNamespace(cap=150, maximum=600),
                              tracker=types.SimpleNamespace(recent=lambda s, n: recs[:n]),
                              clips=types.SimpleNamespace(folder=tmp_path / "clips"))
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(bridge.shutil, "disk_usage", lambda p: usage(0, 0, 50 * 1024 ** 3))
    assert bridge.Bridge.clip_keep(b, "cam", now) == 289          # every visit of the last 24 hours
    b.budget.maximum = 200
    assert bridge.Bridge.clip_keep(b, "cam", now) == 200          # never past clips_max
    b.budget.maximum = 600
    monkeypatch.setattr(bridge.shutil, "disk_usage", lambda p: usage(0, 0, 1024 ** 3))
    assert bridge.Bridge.clip_keep(b, "cam", now) == 150          # low disk: the limit holds
    b.budget.cap = 300
    assert bridge.Bridge.clip_keep(b, "cam", now) == 300          # a quiet day: just the limit


def test_sd_runs_are_counted_per_day_without_ids():
    from zoneinfo import ZoneInfo
    from tracker import Tracker
    import json, tempfile, os
    path = os.path.join(tempfile.mkdtemp(), "state.json")
    tz = ZoneInfo("UTC")
    published = []
    b = types.SimpleNamespace(tracker=Tracker(path, tz), tz=tz, base="vicohome",
                              pub=lambda topic, payload, retain=True: published.append((topic, payload)))
    now = 1_800_000_000.0
    bridge.Bridge.record_sd_run(b, "backfill", 6, 6, {"sessions": 1, "listed": True}, now)
    bridge.Bridge.record_sd_run(b, "backfill", 6, 0, {"sessions": 2, "blocked": 1, "error": "no link"}, now + 60)
    bridge.Bridge.record_sd_run(b, "test", 2, 1, {"sessions": 1, "blocked": 1}, now + 120)
    last = bridge.Bridge.record_sd_run(b, "backfill", 6, 0, {"sessions": 2, "list_retries": 1,
                                                              "error": "listing unanswered"}, now + 180)
    day = b.tracker.sd_stats["days"][b.tracker.day_of(now)]
    assert (day["runs"], day["complete"], day["asked"], day["pulled"], day["tests"]) == (4, 1, 20, 7, 1)
    assert day["outcomes"] == {"ok": 1, "no link": 1, "stalled": 1, "listing unanswered": 1}
    assert day["blocked"] == 2 and day["list_retries"] == 1
    assert last["outcome"] == "listing unanswered" and last["sessions"] == 2
    topic, payload = published[-1]
    assert topic == "vicohome/sd" and payload["pulled"] == 7 and payload["days"][-1]["runs"] == 4
    b.tracker.save()                                   # the counts survive a restart
    assert Tracker(path, tz).sd_stats["days"][b.tracker.day_of(now)]["pulled"] == 7
    for i in range(20):                                # only the last two weeks are kept
        bridge.Bridge.record_sd_run(b, "backfill", 1, 1, {}, now + 86400 * (i + 1))
    assert len(b.tracker.sd_stats["days"]) == bridge.SD_STATS_DAYS
    assert "serial" not in json.dumps(b.tracker.sd_stats)


def _tracker(tmp_path):
    from zoneinfo import ZoneInfo
    from tracker import Tracker
    return Tracker(str(tmp_path / "state.json"), ZoneInfo("UTC"))


def _visit(trace, serial, ts, url="", period=0):
    from vicohome import parse_event
    return parse_event({"traceId": trace, "serialNumber": serial, "deviceName": serial, "timestamp": ts,
                        "period": period, "videoUrl": url})


def test_one_cameras_visits_never_push_out_anothers_clips(tmp_path):
    import time
    from clips import ClipBudget, ClipMaker
    now = time.time()
    b = bridge.Bridge.__new__(bridge.Bridge)
    b.tracker = _tracker(tmp_path)
    b.clips = ClipMaker(tmp_path / "clips", "/local/clips", lambda url: None)
    b.budget = ClipBudget({}, 3, 10)
    b.publish_clip_storage = lambda: None
    b.clips.folder.mkdir()
    old = now - 5 * 86400
    b.tracker.ingest([_visit(f"camA000{i}", "camA", old + i) for i in range(4)])
    for i in range(4):
        (b.clips.folder / f"camA000{i}.mp4").write_bytes(b"x")
    b.tracker.ingest([_visit(f"camB000{i}", "camB", now - 86400 * 2 + i) for i in range(20)])   # no clips at all
    b.handle_clips()
    assert sorted(p.name for p in b.clips.folder.iterdir()) == ["camA0001.mp4", "camA0002.mp4", "camA0003.mp4"]
    assert len(b.kept_visits(now)) == 6                       # three per camera
    assert b.tracker.busiest(b.tracker.day_of(old)) == 4      # the audit goes by the busiest camera, not the sum


def test_missing_video_links_are_logged_once_without_values(caplog):
    b = types.SimpleNamespace(_no_link=set())
    now = 1_800_000_000.0
    evs = [_visit("late0001", "Feeder", now - 1300), _visit("fresh001", "Feeder", now - 60),
           _visit("linked01", "Feeder", now - 1300, url="https://v/secret")]
    with caplog.at_level("INFO"):
        bridge.Bridge.note_missing_links(b, evs, now)
        bridge.Bridge.note_missing_links(b, evs, now + 60)
    assert len(caplog.messages) == 1 and "videoUrl" in caplog.messages[0]
    assert "secret" not in caplog.text and "late0001" not in caplog.text


def test_a_link_that_comes_later_gets_the_visit_its_clip(tmp_path):
    """The cloud lists the visit without a link; the link comes on a later poll while the length stays 0."""
    import time
    from clips import ClipBudget, ClipMaker
    now = time.time()
    b = bridge.Bridge.__new__(bridge.Bridge)
    b.opts = {"bootstrap_hours": 1}
    b.tracker = _tracker(tmp_path)
    b.tracker.last_poll = now - 60
    b.clips = ClipMaker(tmp_path / "clips", "/local/clips", lambda url: None)
    b.budget = ClipBudget({}, 60, 600)
    b._no_link = set()
    b.ensure_discovery = lambda s: None
    b.handle_image = lambda rec, publish: None
    b.publish_live_event = lambda rec, motion=True: None
    b._next_look_back = 0.0
    b.api = types.SimpleNamespace(events=lambda start, end: [_visit("visit001", "cam", now - 30)])
    b.cloud_visits(now)
    assert not b.clips.pending
    b.api.events = lambda start, end: [_visit("visit001", "cam", now - 30, url="https://v/1")]
    b.cloud_visits(now + 60)
    assert b.clips.pending["visit001"]["video_url"] == "https://v/1"


NOW = 1_800_000_000.0


def _late_bridge(tmp_path, visits):
    """A bridge that has been running for days; the fake cloud lists `visits` within the window it is asked for."""
    b = bridge.Bridge.__new__(bridge.Bridge)
    b.base, b.opts, b.clips = "t", {"bootstrap_hours": 24}, None
    b.tracker = _tracker(tmp_path)
    b.tracker.tracked_since, b.tracker.last_poll = NOW - 9 * 86400, NOW - 60
    b._no_link, b._late_shown, b._next_look_back = set(), {}, 0.0
    b.windows, b.sent, b.images = [], [], []
    b.ensure_discovery = lambda s: None
    b.pub = lambda topic, payload, retain=True: b.sent.append((topic, payload))
    b.handle_image = lambda rec, publish: b.images.append((rec["trace_id"], publish))

    def events(start, end):
        b.windows.append(end - start)
        return [v for v in visits if start <= v.timestamp <= end]
    b.api = types.SimpleNamespace(events=events)
    return b


def _poll(b, now):
    b.cloud_visits(now)
    b.tracker.last_poll = now


def _today(b, now):
    b.sent.clear()
    b.publish_camera_state("cam", now)
    return next(p for t, p in b.sent if t == "t/cam/today")


def test_a_visit_listed_hours_late_is_found_within_15_minutes(tmp_path, caplog):
    visits = [_visit("newest01", "cam", NOW - 40)]
    b = _late_bridge(tmp_path, visits)
    _poll(b, NOW)
    visits.append(_visit("late0001", "cam", NOW - 6 * 3600))     # uploaded six hours after it happened
    b.sent.clear()
    with caplog.at_level("INFO"):
        for i in range(1, 16):
            assert "late0001" not in b.tracker.seen
            _poll(b, NOW + 60 * i)
    assert "late0001" in b.tracker.seen and "found 375 min after it happened" in caplog.text
    assert b.windows == [86400] + [1860] * 14 + [86400]           # only every 15 minutes is a whole day asked for
    assert [t for t, _ in b.sent] == ["t/cam/event"]              # the event, but no motion hours afterwards
    assert b.images == [("newest01", True), ("late0001", False)]  # the snapshot stays the newest visit's
    assert b.tracker.last("cam")["trace_id"] == "newest01"


def test_a_failed_look_back_is_tried_again_at_the_next_poll(tmp_path):
    import pytest
    from vicohome import VicohomeError
    b = _late_bridge(tmp_path, [])
    ok = b.api.events

    def down(start, end):
        raise VicohomeError("down")
    b.api.events = down
    with pytest.raises(VicohomeError):
        b.cloud_visits(NOW)
    b.api.events = ok
    _poll(b, NOW + 120)
    assert b.windows == [86400]


def test_a_look_back_does_not_repeat_visits_known_under_another_id(tmp_path):
    """After a switch from sd_poll to cloud, the cloud lists the visits that were read off the card."""
    b = _late_bridge(tmp_path, [_visit("cloud001", "cam", NOW - 7197), _visit("cloud002", "cam", NOW - 9000)])
    b.tracker.ingest([_visit("sd-1", "cam", NOW - 7200, period=20)])
    _poll(b, NOW)
    assert "cloud001" not in b.tracker.seen and "cloud002" in b.tracker.seen


def test_late_visits_outside_the_newest_ten_are_passed_on_until_their_clip_was(tmp_path):
    import json
    visits = [_visit(f"visit{i:03}", "cam", NOW - 60 * i - 40) for i in range(12)]
    b = _late_bridge(tmp_path, visits)
    b.tracker.ingest(visits)
    visits += [_visit(f"late{i:04}", "cam", NOW - 36000 + i) for i in range(20)]
    _poll(b, NOW)
    today = _today(b, NOW)
    assert [r["trace_id"] for r in today["recent"]] == [f"visit{i:03}" for i in range(10)]
    assert [r["trace_id"] for r in today["late"]] == [f"late{i:04}" for i in range(15)]    # the oldest first
    for i in range(15):
        b.tracker.set_field("cam", f"late{i:04}", "clip_url", f"/local/vicohome/late{i:04}.mp4")
    assert _today(b, NOW + 300)["late"][0]["clip_url"] == "/local/vicohome/late0000.mp4"
    assert len(_today(b, NOW + 899)["late"]) == 15                                         # ten minutes with a clip
    assert [r["trace_id"] for r in _today(b, NOW + 900)["late"]] == [f"late{i:04}" for i in range(15, 20)]
    assert _today(b, NOW + 900 + 3600)["late"] == []                                       # an hour without one
    assert b._late_shown == {}
    # Home Assistant's recorder skips attributes over 16 kB.
    full = {"time": "2027-01-15T03:00:00-05:00", "bird": "Rose-breasted Grosbeak", "latin": "Pheucticus ludovicianus",
            "confidence": 97.5, "saved_image": "vicohome/bird_cam/2027-01-15/030000_rose_breasted_grosbeak.jpg",
            "clip_url": "/local/vicohome/" + "x" * 40 + ".mp4", "trace_id": "x" * 40}
    assert len(json.dumps([full] * (bridge.RECENT_IN_ATTRIBUTES + bridge.LATE_IN_ATTRIBUTES))) < 14_000


def _status_bridge(serials):
    from vicohome import parse_device
    b = bridge.Bridge.__new__(bridge.Bridge)
    b.base, b.prefix, b.status_topic = "t", "ha", "t/status"
    b.refetch_topic = b.sd_test_topic = b.refetch_hours_topic = "t/x"
    b.opts, b.clips = {"motion_seconds": 60}, None
    b.tracker = types.SimpleNamespace(cameras={"camA": {"name": "Feeder"}})
    b.device_info, b.discovered, b.missing, b.sent = {}, {}, {}, []
    b.api = types.SimpleNamespace(problem=None)
    b.pub = lambda topic, payload, retain=True: b.sent.append((topic, payload))
    b.devs = [parse_device({"serialNumber": s, "deviceName": "Feeder", "modelNo": "CG625"}) for s in serials]
    return b


def test_discovery_is_sent_again_once_the_model_is_known():
    b = _status_bridge(["camA"])
    b.ensure_discovery("camA")                  # at the start, before the device list
    assert b.sent[-1][1]["device"]["model"] == "Camera"
    b.sent.clear()
    b.device_info["camA"] = b.devs[0]
    b.ensure_discovery("camA")
    assert b.sent and all(p["device"]["model"] == "CG625" for _, p in b.sent)
    b.sent.clear()
    b.ensure_discovery("camA")
    assert b.sent == []


def test_a_camera_no_account_lists_goes_offline_once():
    b = _status_bridge([])
    b.note_missing_cameras(set())
    b.note_missing_cameras(set())
    b.note_missing_cameras({"camA"})            # one short list: back to zero
    b.api.problem = Exception("account 2 is down")
    for _ in range(5):
        b.note_missing_cameras(set())           # it may be on the account that is failing
    assert b.sent == []
    b.api.problem = None
    for _ in range(5):
        b.note_missing_cameras(set())
    assert [(t, p["online"], p["battery"]) for t, p in b.sent] == [("t/camA/telemetry", False, None)]


def test_media_folder_is_one_folder_name():
    assert bridge.folder_name("vicohome") == "vicohome"
    assert bridge.folder_name("Bird Cam") == "Bird Cam"
    assert bridge.folder_name("../../config") == "config"
    assert bridge.folder_name("a/b\\c") == "a_b_c"
    assert bridge.folder_name("..") == "vicohome" and bridge.folder_name("") == "vicohome"
    assert bridge.folder_name(None) == "vicohome"


def _discovery(name, model="CG625-BD2-TNG19"):
    """The discovery configs sent for one camera: (component, body) each."""
    from vicohome import parse_device
    b = bridge.Bridge.__new__(bridge.Bridge)
    b.opts = {**bridge.load_options(), "clip_source": "cloud_first"}
    b.base, b.prefix, b.status_topic = "vicohome_mqtt", "homeassistant", "vicohome_mqtt/status"
    b.refetch_topic = b.refetch_hours_topic = b.sd_test_topic = "t"
    b.clips, b.discovered = object(), {}
    b.tracker = types.SimpleNamespace(cameras={})
    b.device_info = {"cam1": parse_device({"serialNumber": "cam1", "deviceName": name, "modelNo": model})}
    sent = []
    b.pub = lambda topic, body, retain=True: sent.append((topic.split("/")[1], body))
    b._publish_discovery("cam1")
    return sent


def test_chinese_factory_name_gets_ids_from_the_model():
    sent = _discovery("\u667a\u80fd\u6444\u50cf\u673a")
    ids = [body["default_entity_id"] for _, body in sent]
    assert "sensor.vicohome_cg625_bd2_tng19_battery" in ids and "sensor.vicohome_cg625_bd2_tng19_wifi_signal" in ids
    assert len(set(ids)) == len(sent) == 19
    assert all(i.startswith(f"{component}.vicohome_cg625_bd2_tng19_") for i, (component, _) in zip(ids, sent))
    assert {body["device"]["name"] for _, body in sent} == {"\u667a\u80fd\u6444\u50cf\u673a"}   # shown as it is


def test_other_names_leave_the_ids_to_home_assistant():
    for name in ("Bird Cam", "Robin's Test Feeder", "Caf\u00e9 d'oiseaux", "\u041a\u043e\u0440\u043c\u0443\u0448\u043a\u0430"):
        assert not any("default_entity_id" in body for _, body in _discovery(name)), name


def _repair_bridge(tmp_path, monkeypatch, cards, **opts):
    """A bridge with clip_source sd_only and one short clip per camera; cards: serial -> True, False or None."""
    now = 1_000_000.0
    recs = [{"serial": s, "trace_id": f"v-{s}", "timestamp": now - 7200, "clip_seconds": 2.0, "clip_src": "cloud"}
            for s in cards]
    for r in recs:
        (tmp_path / f"{r['trace_id']}.mp4").write_bytes(b"x")
    done = types.SimpleNamespace(remade=[], card=[], listed=[])
    ev = lambda r: types.SimpleNamespace(trace_id=r["trace_id"], period=20.0, video_url="https://v.example/x",
                                         received_all_slice=True)
    b = _fake_bridge("sd_only", 1)
    b.opts.update(opts)
    b._next_repair = 0.0
    b.kept_visits = lambda now: recs
    b.clip_mode = lambda: bridge.clip_mode(b.opts)
    b.sd_polling = lambda: bridge.sd_polling(b.opts)
    b.sd_backfill = lambda *a: bridge.Bridge.sd_backfill(b, *a)
    b.clips.path_for = lambda t: tmp_path / (t + ".mp4")
    b.clips.remake = lambda serial, *a: done.remade.append(serial) or True
    b.tracker.refresh = lambda events: 0
    b.api = types.SimpleNamespace(sd_card=cards.get, sd_card_present=lambda s: cards[s] is True,
                                  events=lambda start, end: done.listed.append(1) or [ev(r) for r in recs])
    monkeypatch.setattr(sdfetch, "fetch_sd_clips", lambda api, serial, visits, **kw: done.card.append(serial) or {})
    bridge.Bridge.repair_clips(b, now)
    return done, b


def test_sd_only_repairs_a_camera_without_a_card_from_the_cloud(tmp_path, monkeypatch):
    done, b = _repair_bridge(tmp_path, monkeypatch, {"bare": False, "carded": True})
    assert done.remade == ["bare"] and done.card == ["carded"]


def test_a_camera_without_a_card_uses_up_no_sd_window(tmp_path, monkeypatch):
    done, b = _repair_bridge(tmp_path, monkeypatch, {"bare": False})
    assert done.remade == ["bare"] and done.card == [] and b._next_sd_fetch == 0.0


def test_sd_only_leaves_the_cloud_alone_for_cameras_with_a_card(tmp_path, monkeypatch):
    done, _ = _repair_bridge(tmp_path, monkeypatch, {"carded": True})
    assert done.listed == [] and done.remade == [] and done.card == ["carded"]


def test_no_answer_about_the_card_does_not_mean_no_card(tmp_path, monkeypatch):
    done, _ = _repair_bridge(tmp_path, monkeypatch, {"unknown": None})
    assert done.listed == [] and done.remade == []


def test_visits_found_on_the_card_are_never_repaired_from_the_cloud(tmp_path, monkeypatch):
    done, _ = _repair_bridge(tmp_path, monkeypatch, {"bare": False}, visit_source="sd_poll")
    assert done.listed == [] and done.remade == []


def test_the_cloud_not_answering_is_told_apart_from_no_card():
    from vicohome import VicohomeClient, VicohomeError
    answers = {"yes": [{"serialNumber": "cam", "hasSdCard": 1}], "no": [{"serialNumber": "cam", "hasSdCard": 0}],
               "not listed": []}
    def ask(answer):
        def post(path, body):
            if answer == "down":
                raise VicohomeError("down")
            return {"data": {"sdDevices": answers[answer]}}
        c = VicohomeClient.__new__(VicohomeClient)
        c._post = post
        return c.sd_card("cam"), c.sd_card_present("cam")
    assert [ask(a) for a in ("yes", "no", "not listed", "down")] == [(True, True), (False, False), (False, False),
                                                                     (None, False)]


def test_the_last_visit_is_published_without_the_clouds_links():
    sent = {}
    rec = {"serial": "cam", "trace_id": "visit001", "bird": "Robin", "time": "2026-01-01T10:00:00+00:00",
           "image_url": "https://img.example/i?sig=1", "keyshot_url": "https://img.example/k?sig=1",
           "video_url": "https://v.example/x.m3u8?sig=1", "clip_url": "/local/vicohome/visit001.mp4"}
    b = types.SimpleNamespace(base="vicohome_mqtt", pub=lambda topic, payload, retain=True: sent.update({topic: payload}),
                              tracker=types.SimpleNamespace(last=lambda s: rec, recent=lambda s, n: [rec],
                                                            today=lambda s, now: {"count": 1}),
                              late_visits=lambda s, now: [])
    bridge.Bridge.publish_camera_state(b, "cam", 0.0)
    last = sent["vicohome_mqtt/cam/last"]
    assert not [k for k in last if k.endswith("_url") and k != "clip_url"] and "sig=" not in str(sent)
    assert last["has_video"] is True and last["clip_url"] == "/local/vicohome/visit001.mp4"
    assert rec["video_url"]   # the state keeps the link; only the published copy leaves it out


def test_telemetry_says_nothing_about_the_wifi_network():
    sent = {}
    dev = bridge.Device(serial="cam", name="Feeder", model="CG625", ip="192.0.2.7", battery=80, signal=-50,
                        charging=False, wifi_channel=6, location="Garden", network="HomeWifi", mac="")
    b = types.SimpleNamespace(base="vicohome_mqtt", pub=lambda topic, payload, retain=True: sent.update({topic: payload}))
    bridge.Bridge.publish_telemetry(b, dev)
    assert set(sent["vicohome_mqtt/cam/telemetry"]) == {"battery", "signal", "online", "charging", "ip"}


def test_ffmpeg_runs_without_the_supervisor_token(monkeypatch, tmp_path):
    import subprocess
    monkeypatch.setenv("SUPERVISOR_TOKEN", "secret-token")
    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: (seen.update(kw), types.SimpleNamespace(returncode=1, stdout=b""))[1])
    assert bridge.jpeg_frame(tmp_path / "x.mp4") is None
    assert "SUPERVISOR_TOKEN" not in seen["env"] and seen["env"]["PATH"]


def _mp4(seconds):
    """The smallest file mp4_seconds can read: a movie header with this length."""
    import struct
    mvhd = struct.pack(">IIIII", 0, 0, 0, 1000, int(seconds * 1000)) + bytes(80)
    box = struct.pack(">I4s", 8 + len(mvhd), b"mvhd") + mvhd
    return struct.pack(">I4s", 8 + len(box), b"moov") + box


@pytest.mark.parametrize("have,card,kept,src", [
    (14.3, 10.0, 14.3, "cloud"),      # the cloud's clip is longer: it stays
    (10.0, 14.3, 14.3, "sd"),         # the card's is longer: it replaces the cloud's
    (10.0, 10.3, 10.0, "cloud"),      # as good as equal: the cloud's stays
    (None, 10.0, 10.0, "sd"),         # no clip yet
])
def test_the_longer_of_cloud_and_card_clip_is_kept(tmp_path, monkeypatch, have, card, kept, src):
    rec = {"serial": "cam", "trace_id": "v1", "timestamp": 0, "clip_src": "cloud"}
    b = _fake_bridge("sd_only", 1)
    b.clips.path_for = lambda t: tmp_path / (t + ".mp4")
    b.clips.pending, b.clips.rechecks = {}, {"v1": {"size": (1, have)}}
    b.tracker.set_field = lambda s, t, k, v: rec.__setitem__(k, v)
    if have:
        (tmp_path / "v1.mp4").write_bytes(_mp4(have))
    assert bridge.Bridge._save_sd_clips(b, "cam", {"v1": _mp4(card)}) == 1
    assert bridge.mp4_seconds(tmp_path / "v1.mp4") == kept == rec["clip_seconds"]
    assert rec["clip_src"] == src and rec["clip_url"] == "/local/vicohome/v1.mp4"
    assert ("v1" in b.clips.rechecks) == (src == "cloud")     # a kept cloud clip may still grow
    assert not list(tmp_path.glob("*.sdpart"))

    calls = []                                                # and the camera isn't woken for it again
    monkeypatch.setattr(sdfetch, "fetch_sd_clips", lambda *a, **k: (calls.append(1), {})[1])
    bridge.Bridge.sd_backfill(b, 1000.0, [rec], {})
    assert calls == []
    (tmp_path / "v1.mp4").unlink()                            # unless the file is gone
    bridge.Bridge.sd_backfill(b, 1000.0, [rec], {})
    assert calls == [1]


def test_an_unreadable_card_clip_replaces_nothing(tmp_path):
    fields = {}
    b = _fake_bridge("sd_only", 1)
    b.clips.path_for = lambda t: tmp_path / (t + ".mp4")
    b.tracker.set_field = lambda s, t, k, v: fields.__setitem__(k, v)
    (tmp_path / "v1.mp4").write_bytes(_mp4(5))
    assert bridge.Bridge._save_sd_clips(b, "cam", {"v1": b"not an mp4"}) == 0
    assert bridge.mp4_seconds(tmp_path / "v1.mp4") == 5 and fields == {}


def test_refetch_looks_at_card_clips_too(tmp_path):
    import threading
    now = bridge.time.time()
    recs = [{"serial": "cam", "trace_id": "v1", "timestamp": now - 600, "clip_src": "sd", "clip_seconds": 10.0},
            {"serial": "cam", "trace_id": "v2", "timestamp": now - 700, "clip_src": "sd", "clip_seconds": 20.0}]
    asked = []
    b = _fake_bridge("sd_only", 1)
    b.lock, b.refetching, b.tz = threading.Lock(), True, None
    b.api.events = lambda start, stop: [types.SimpleNamespace(trace_id="v1", video_url="https://v/1")]
    b.kept_visits = lambda now: recs
    b.tracker = types.SimpleNamespace(refresh=lambda ev: None, set_field=lambda s, t, k, v: next(
        r for r in recs if r["trace_id"] == t).__setitem__(k, v))
    b.clips.remade = {"v1": 14.3}
    b.clips.refetch = lambda visits: (asked.extend(visits), {"remade": 1})[1]
    assert bridge.Bridge.refetch_clips(b, 2) == {"remade": 1}
    assert asked == [("v1", "https://v/1"), ("v2", "")]
    assert (recs[0]["clip_src"], recs[0]["clip_seconds"]) == ("cloud", 14.3)
    assert (recs[1]["clip_src"], recs[1]["clip_seconds"]) == ("sd", 20.0)
