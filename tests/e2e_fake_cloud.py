"""End-to-end check: fake Vicohome API + real MQTT broker + the bridge.

Run (needs a broker at $MQTT_HOST, anonymous):  python tests/e2e_fake_cloud.py
Poll 1 = initial history (no events fired), poll 2 adds a new bird that must fire. As the real
cloud does since Nov 2026, its clip is first listed with only one segment and grows by poll 3;
the bridge must wait and save the whole clip on poll 4. Two older visits are saved short at once
(they are hours old): old3, whose cloud video has grown by then, is made whole by the hourly clip
repair brought forward to poll 4; old1 grows only afterwards, and the "Re-fetch clips" command
must then make it again.
"""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import paho.mqtt.client as mqtt

# BRIDGE_APP=/app runs it inside the add-on image (the AppArmor job in CI).
APP = Path(os.environ.get("BRIDGE_APP") or Path(__file__).resolve().parent.parent / "vicohome_mqtt" / "app")
sys.path.insert(0, str(APP))

NOW = int(time.time())
CALLS = {"login": 0, "events": 0}
OLD1_GROWN = threading.Event()
JPEG = b"\xff\xd8\xff\xe0fakejpeg\xff\xd9"
HLS_DIR = Path("/tmp/hls")
SEGMENTS: dict[str, Path] = {}  # segment name -> file; the fake server only serves these


def make_hls():
    import subprocess
    HLS_DIR.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000", "-t", "4",
                    "-c:v", "libx264", "-g", "20", "-keyint_min", "20", "-sc_threshold", "0",  # a keyframe every 2 s
                    "-c:a", "aac", "-f", "hls", "-hls_time", "2",
                    "-hls_list_size", "0", str(HLS_DIR / "p.m3u8")], check=True)
    playlist = (HLS_DIR / "p.m3u8").read_text().splitlines()
    SEGMENTS.update({l: HLS_DIR / l for l in playlist if l.endswith(".ts")})
    lines = [(f"http://127.0.0.1:8765/seg/{l}?X-Amz-Signature=abc" if l.endswith(".ts") else l) for l in playlist]
    return "\n".join(lines) + "\n"


def first_segment(playlist):
    lines = playlist.splitlines()
    first = next(i for i, l in enumerate(lines) if not l.startswith("#"))
    assert sum(1 for l in lines if not l.startswith("#")) >= 2, "the test stream must have several segments"
    return "\n".join(lines[:first + 1] + ["#EXT-X-ENDLIST"]) + "\n"


PLAYLIST = ""


def live_grown():
    return CALLS["events"] >= 3


def ev(trace, ts, bird=None, period=20.0):
    e = {"traceId": trace, "timestamp": ts, "serialNumber": "cam0001", "deviceName": "Bird Cam",
         "period": period, "imageUrl": f"http://127.0.0.1:8765/img/{trace}",
         "keyshots": [{"imageUrl": f"http://127.0.0.1:8765/img/{trace}"}],
         "videoUrl": f"http://127.0.0.1:8765/vid/{trace}"}
    if bird:
        e["subcategoryInfoList"] = [{"objectType": "bird", "objectName": bird, "confidence": 0.9}]
    return e


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/account/login":
            CALLS["login"] += 1
            return self._json({"result": 0, "data": {"token": {"token": "tok"}}})
        if self.headers.get("Authorization") != "tok":
            return self._json({"code": -1026, "msg": "token invalid"})
        if self.path == "/device/listuserdevices":
            return self._json({"code": 0, "data": {"list": [
                {"serialNumber": "cam0001", "deviceName": "Bird Cam", "modelNo": "CG625",
                 "ip": "192.168.1.50", "batteryLevel": 96, "signalStrength": -60, "isCharging": 0}]}})
        if self.path == "/library/newselectlibrary":
            CALLS["events"] += 1
            items = [ev("old2", NOW - 3600, "Robin"), ev("old3", NOW - 5400, "Finch", 4.0),
                     ev("old1", NOW - 7200, period=2.0)]  # newest first
            if CALLS["events"] >= 2:
                items.insert(0, ev("live1", NOW - 5, "Blue Jay", 4.0 if live_grown() else 2.0))
            return self._json({"code": 0, "data": {"list": items}})
        self._json({"code": 404, "msg": "nope"})

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/vid/"):
            short = (path in ("/vid/live1", "/vid/old3") and not live_grown()) \
                or (path == "/vid/old1" and not OLD1_GROWN.is_set())
            text = first_segment(PLAYLIST) if short else PLAYLIST
            body, ctype = text.encode(), "application/vnd.apple.mpegurl"
        elif path.startswith("/seg/"):
            seg = SEGMENTS.get(path[5:])  # never build a path from the request
            if seg is None:
                self.send_error(404)
                return
            body, ctype = seg.read_bytes(), "application/octet-stream"
        else:
            body, ctype = JPEG, "image/jpeg"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def duration(trace):
    import subprocess
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                            f"/homeassistant/www/vicohome/{trace}.mp4"], capture_output=True, text=True)
    try:
        return float(probe.stdout)
    except ValueError:
        return 0.0


def main():
    global PLAYLIST
    PLAYLIST = make_hls()
    assert PLAYLIST.count("#EXTINF") >= 2, "the test clip needs several segments to test a growing playlist"
    os.makedirs("/homeassistant/www", exist_ok=True)
    if not Path("/homeassistant/configuration.yaml").exists():  # the add-on can't write it under AppArmor
        Path("/homeassistant/configuration.yaml").write_text("# test\n")
    host = os.environ.get("MQTT_HOST", "127.0.0.1")
    srv = ThreadingHTTPServer(("127.0.0.1", 8765), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    got = []
    sub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    sub.on_message = lambda c, u, m: got.append((m.topic, m.retain, m.payload))
    # Subscribe on every connect: a broker that is still starting can drop the first connection, and paho
    # reconnects by itself but doesn't subscribe again.
    ready = threading.Event()
    sub.on_connect = lambda c, u, f, rc, p: rc.is_failure or c.subscribe("#")
    sub.on_subscribe = lambda *a: ready.set()
    sub.connect(host, 1883)
    sub.loop_start()
    assert ready.wait(30), f"no MQTT broker answered at {host}"

    os.makedirs("/data", exist_ok=True)
    for f in ("/data/state.json", "/data/token.json"):
        if os.path.exists(f):
            os.remove(f)
    with open("/data/options.json", "w") as fh:
        json.dump({"email": "x@example.com", "password": "pw", "api_base_override": "http://127.0.0.1:8765",
                   "poll_interval": 30, "mqtt_host": host, "log_level": "debug"}, fh)

    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    import bridge
    b = bridge.Bridge(bridge.load_options())
    b._next_repair = time.time() + 75  # the hourly clip repair, on poll 4 (the polls are 30 s apart)
    t = threading.Thread(target=b.run, daemon=True)
    t.start()
    time.sleep(96)  # four polls
    old1_before = duration("old1")
    OLD1_GROWN.set()
    sub.publish("vicohome_mqtt/clips/refetch", "3")  # hours, as an automation would send
    time.sleep(8)
    b.stop.set()
    t.join(10)
    time.sleep(1)
    sub.loop_stop()

    topics = {}
    for topic, retain, payload in got:
        topics.setdefault(topic, []).append(payload)
    fails = []

    def check(cond, msg):
        print(("PASS " if cond else "FAIL ") + msg)
        if not cond:
            fails.append(msg)

    disc = [t for t in topics if t.startswith("homeassistant/") and t.endswith("/config")]
    check(len(disc) == 19, f"19 discovery configs ({len(disc)})")
    for d in disc:
        json.loads(topics[d][-1])
    last = json.loads(topics["vicohome_mqtt/cam0001/last"][-1])
    check(last["trace_id"] == "live1" and last["bird"] == "Blue Jay", f"last = newest ({last['trace_id']})")
    evs = [json.loads(p) for p in topics.get("vicohome_mqtt/cam0001/event", [])]
    check([e["trace_id"] for e in evs] == ["live1"], f"only the live event fired ({[e['trace_id'] for e in evs]})")
    check(evs and evs[0]["event_type"] == "bird", "event_type bird")
    check(topics.get("vicohome_mqtt/cam0001/motion") == [b"ON"], "one motion pulse")
    check(topics["vicohome_mqtt/cam0001/image"][-1] == JPEG, "image bytes published")
    today = json.loads(topics["vicohome_mqtt/cam0001/today"][-1])
    check(today["recent"][0]["trace_id"] == "live1" and len(today["recent"]) == 4, "recent list newest first")
    check(len(json.dumps(today)) < 16000, f"today attributes small ({len(json.dumps(today))} bytes)")
    tel = json.loads(topics["vicohome_mqtt/cam0001/telemetry"][-1])
    check(tel["battery"] == 96 and tel["online"] is True, "telemetry")
    check(topics["vicohome_mqtt/status"][-1] == b"offline" and b"online" in topics["vicohome_mqtt/status"],
          "status online, then offline on stop")
    bridge_state = json.loads(topics["vicohome_mqtt/bridge"][-1])
    check(bridge_state["status"] == "ok", "bridge status ok")
    saved = list(Path("/media/vicohome").rglob("*.jpg"))
    check(len(saved) == 4, f"4 images saved to /media ({len(saved)})")
    check(CALLS["login"] == 1, f"logged in once ({CALLS['login']})")
    clips = sorted(p.name for p in Path("/homeassistant/www/vicohome").glob("*.mp4"))
    check(clips == ["live1.mp4", "old1.mp4", "old2.mp4", "old3.mp4"], f"4 MP4 clips made ({clips})")
    check(duration("live1") > 3, f"clip is a valid MP4 with every segment, not just the first ({duration('live1')} s)")
    # old3: short on disk, then made whole by the hourly clip repair on poll 4
    check(duration("old3") > 3, f"old short clip was made again whole by the clip repair ({duration('old3')} s)")
    from clips import mp4_seconds
    check(abs((mp4_seconds(Path("/homeassistant/www/vicohome/old3.mp4")) or 0) - duration("old3")) < 0.1,
          "mp4_seconds agrees with ffprobe")
    old3 = next(r for r in b.tracker.recent("cam0001", 10) if r["trace_id"] == "old3")
    check(old3.get("clip_repairs") == 1 and (old3.get("clip_seconds") or 0) > 3,
          f"state records the repair ({old3.get('clip_repairs')}) and the length ({old3.get('clip_seconds')})")
    # old1: still short after the polls, then made whole by the manual Re-fetch command
    check(old1_before < 3 < duration("old1"), f"re-fetch made the short old1 clip again ({old1_before} s -> {duration('old1')} s)")
    check(last.get("period") == 4.0, f"last has the cloud's newer period ({last.get('period')})")
    check(last.get("clip_url") == "/local/vicohome/live1.mp4", f"last has clip_url ({last.get('clip_url')})")
    check(today["recent"][0].get("clip_url") == "/local/vicohome/live1.mp4", "recent rows have clip_url")
    cs = json.loads(topics["vicohome_mqtt/clips"][-1])
    check((cs.get("last_refetch") or {}).get("remade") == 1 and cs["last_refetch"]["checked"] == 4
          and cs["last_refetch"]["hours"] == 3, f"re-fetch summary published ({cs.get('last_refetch')})")
    check(topics.get("vicohome_mqtt/clips/refetch_hours", [b""])[-1] == b"2", "re-fetch hours entity has its default")
    check(cs["count"] == 4 and cs["limit"] == 60 and cs["size_mb"] >= 0, f"clip storage published ({cs['count']} clips, limit {cs['limit']})")
    from datetime import date, timedelta
    yday = (date.today() - timedelta(days=1)).isoformat()
    check(b.budget.last_audit_day == yday and not b.budget.state["audits"],
          f"first start: yesterday ({yday}) marked, not audited (incomplete day): {b.budget.last_audit_day}")
    check(cs["today_visits"] >= 1, f"today's visits counted ({cs['today_visits']})")
    print("RESULT:", "OK" if not fails else f"{len(fails)} failed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
