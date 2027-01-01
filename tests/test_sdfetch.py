import logging, sys, struct
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vicohome_mqtt" / "app"))

import aioice.ice  # noqa: E402
import sdfetch  # noqa: E402
from sdfetch import _clip_path, _match, _shape, assign_segments, segment_name, _Tunnel  # noqa: E402
from datetime import timezone, timedelta  # noqa: E402

EST = timezone(timedelta(hours=-5))


def test_segment_name_local_start():
    # 2027-01-15 03:00:00 -05:00 -> the camera's filename form
    assert segment_name(1800000000, EST) == "2027-01-15T03-00-00-05-00"


def test_match_picks_the_covering_segment():
    seg = [{"name": "a.mp4", "period": 20, "timestamp": 1800000000},
           {"name": "b.mp4", "period": 20, "timestamp": 1799999450}]
    # a visit at 02:59:52 is covered by the 03:00:00 segment (starts a few s later, within slack)
    assert _match(seg, 1799999992)["name"] == "a.mp4"
    # a visit far from any segment start
    assert _match(seg, 1799980000) is None


def test_match_never_takes_the_recording_before_the_visit():
    before = {"name": "before.mp4", "period": 20, "timestamp": 1800000000}
    for late in range(0, 9):                      # the card's stamps run a few seconds late
        own = {"name": "own.mp4", "period": 10, "timestamp": 1800000020 + late}
        assert _match([before, own], 1800000020)["name"] == "own.mp4"
    assert _match([before], 1800000020) is None   # its own isn't on the card: keep the cloud clip
    assert _match([before], 1800000010)["name"] == "before.mp4"    # a visit inside a longer recording


def test_one_recording_goes_to_one_visit():
    # one 120 s recording on the card, and two visits 99 s apart inside it
    seg = [{"name": "long.mp4", "period": 120, "timestamp": 1794517000},
           {"name": "short.mp4", "period": 20, "timestamp": 1794518000}]
    visits = [("visit-a", 1794517002), ("visit-b", 1794517101), ("visit-c", 1794518001), ("visit-d", 1794600000)]
    want, shared = assign_segments(seg, visits)
    assert want == {"long.mp4": ["visit-a"], "short.mp4": ["visit-c"]}   # visit-b keeps its cloud clip
    assert shared == 1                                                   # visit-d matched nothing at all


def test_closest_visit_wins_whatever_the_order():
    seg = [{"name": "long.mp4", "period": 120, "timestamp": 1794517000}]
    want, _ = assign_segments(seg, [("late", 1794517090), ("early", 1794517001)])
    assert want == {"long.mp4": ["early"]}


def test_too_short_recordings_are_skipped():
    seg = [{"name": "blip.mp4", "period": 2, "timestamp": 1794517000}]
    assert assign_segments(seg, [("v", 1794517000)]) == ({}, 0)


def frame(typ, sid, flags, payload=b""):
    return struct.pack(">HBBHHI", 0xABCD, typ, 0, sid, flags, len(payload)) + payload


def tunnel():
    return _Tunnel(None, "TESTSERIAL", None, logging.getLogger("test"))


def test_reassembles_status_body_and_end():
    t = tunnel()
    t.rx = [
        frame(0x12, 7, 0, b'{"httpCode":200,"errorCode":0,"contentLength":6}'),
        frame(0x16, 7, 1, b"abc"),
        frame(0x16, 7, 1, b"def"),
        frame(0x1A, 7, 2, b""),
    ]
    d = t._collected()[7]
    assert d["end"] is True
    assert d["body"] == b"abcdef"
    assert _Tunnel._declared(d) == 6


def test_parses_chunks_as_they_arrive_even_split_mid_frame():
    t = tunnel()
    raw = (frame(0x12, 9, 0, b'{"contentLength":4}') + frame(0x16, 9, 1, b"wxyz") + frame(0x1A, 9, 2, b""))
    t.rx.append(raw[:15])                 # the status frame, cut short
    assert 9 not in t._collected()
    t.rx.append(raw[15:31])
    assert t._collected()[9]["status"] == b'{"contentLength":4}'
    t.rx.append(raw[31:])
    d = t._collected()[9]
    assert d["body"] == b"wxyz" and d["end"] is True
    assert t._collected()[9]["body"] == b"wxyz"   # calling again doesn't add the frames twice


def test_ice_interface_filter_is_installed_once():
    # Each connect used to wrap get_host_addresses again; a thousand wakes later ICE hit a RecursionError.
    assert aioice.ice.get_host_addresses is sdfetch._host_addresses
    sdfetch._ICE_IFACE[0] = "192.0.2.7"   # what connect() sets; it no longer wraps the function
    try:
        assert sdfetch._host_addresses(use_ipv4=True, use_ipv6=False) == ["192.0.2.7"]
        assert aioice.ice.get_host_addresses is sdfetch._host_addresses
    finally:
        sdfetch._ICE_IFACE[0] = None


def test_unanswered_consent_checks_keep_the_link_open(monkeypatch):
    """The camera stops answering ICE consent checks while it streams a clip; the link must stay up."""
    import asyncio
    from aioice import stun

    class Proto:
        calls = 0

        async def request(self, *a, **k):
            Proto.calls += 1
            raise stun.TransactionError()

    class Pair:
        protocol, remote_addr = Proto(), ("192.0.2.9", 9)
        stats = type("S", (), {"consent_requests_sent": 0})()

    class Conn:
        _nominated = {1: Pair()}
        _pair_request = aioice.ice.Connection._pair_request   # aioice's own, as the real connection has
        remote_password = "pw"
        closed = False

        def build_request(self, pair, nominate):
            return object()

        async def close(self):
            Conn.closed = True

    monkeypatch.setattr(aioice.ice, "CONSENT_INTERVAL", 0.001)
    assert aioice.ice.Connection.query_consent is sdfetch._query_consent_keep

    async def run():
        task = asyncio.ensure_future(sdfetch._query_consent_keep(Conn()))
        while Proto.calls < 3 * sdfetch.CONSENT_LOG_AFTER:
            await asyncio.sleep(0.001)
        task.cancel()

    asyncio.run(run())
    assert not Conn.closed
    assert Pair.stats.consent_requests_sent >= 3 * sdfetch.CONSENT_LOG_AFTER   # counted as consent checks


def test_clip_path_prefers_the_cameras_own_local_url():
    item = {"downloadUrl": "https://127.0.0.1:15000/dc/sd/file/DIR/a.mp4?sn=TESTSERIAL"}
    assert _clip_path(item, "a.mp4", "TESTSERIAL") == "/dc/sd/file/DIR/a.mp4?sn=TESTSERIAL"
    assert _clip_path({"videoUrl": "/dc/video/mp4/DIR/a.mp4"}, "a.mp4", "S") == "/dc/video/mp4/DIR/a.mp4"


def test_clip_path_ignores_cloud_urls_and_falls_back():
    item = {"downloadUrl": "https://cloud.example/a.mp4?sig=x", "videoUrl": ""}
    assert _clip_path(item, "a.mp4", "S") == "/dc/video/mp4/a.mp4?sn=S"
    assert _clip_path({}, "a.mp4", "S") == "/dc/video/mp4/a.mp4?sn=S"


def test_shape_masks_serial_and_digits():
    assert _shape("/dc/x/mp4/2026-01-02.mp4?sn=TESTSERIAL", "TESTSERIAL") == "/dc/x/mp4/####-##-##.mp4?sn=<serial>"


def test_gives_up_when_the_camera_stops_acknowledging(monkeypatch):
    import asyncio
    import sdfetch

    class Chunk:
        tsn = 5

    class Sctp:
        _sent_queue = [Chunk()]

    class Pc:
        sctp = Sctp()
        iceConnectionState = "completed"

    t = tunnel()
    t.pc = Pc()
    monkeypatch.setattr(sdfetch, "UNACKED_GIVE_UP_S", 0.5)
    assert asyncio.run(t._wait(3, 10, label="x.mp4")) is None
    assert t.stalled is True
    assert asyncio.run(t.fetch("y.mp4", 10)) is None   # the rest of the session is skipped


def test_link_statistics_count_both_directions_without_addresses():
    import sdfetch

    class Proto:
        def __init__(self):
            self.sent = []

    class Transport:
        def __init__(self):
            self.sent = []

        def get_extra_info(self, name):
            return None

        def sendto(self, data, addr=None):
            self.sent.append(data)

    sdfetch.net_reset()
    p = sdfetch.aioice.ice.StunProtocol.__new__(sdfetch.aioice.ice.StunProtocol)
    p.receiver = type("R", (), {"data_received": lambda self, d, c: None,
                                 "is_paired": lambda self, p, a: True,
                                 "pair_data_received": lambda self, p, a, n: None})()
    p.local_candidate = type("C", (), {"component": 1})()
    t = Transport()
    sdfetch._sp_cm_count(p, t)
    p.transport.sendto(b"\x17" * 100, ("192.0.2.9", 5000))
    sdfetch._sp_dr_count(p, b"\x17" * 300, ("192.0.2.9", 5000))
    line = sdfetch.net_stats(None)
    assert "in 1 pkts" in line and "out 1 pkts" in line and "1 source(s)" in line
    assert "192.0.2.9" not in line
    sdfetch.NET.clear()


def test_receive_window_option_sets_the_advertised_window():
    import sdfetch

    sdfetch.RX_WINDOW_KB[0] = 128
    try:
        t = sdfetch.RTCSctpTransport.__new__(sdfetch.RTCSctpTransport)
        t._advertised_rwnd = 1024 * 1024
        orig = sdfetch._sctp_init
        sdfetch._sctp_init = lambda self, *a, **k: None
        try:
            sdfetch._sctp_init_rwnd(t)
        finally:
            sdfetch._sctp_init = orig
        assert t._advertised_rwnd == 128 * 1024
    finally:
        sdfetch.RX_WINDOW_KB[0] = 0


def test_advertised_candidate_swaps_only_the_private_address():
    import sdfetch

    line = "candidate:abc 1 udp 2130706431 172.30.33.2 41494 typ host"
    assert sdfetch._advertised(line, "172.30.33.2", "192.0.2.10") == \
        "candidate:abc 1 udp 2130706431 192.0.2.10 41494 typ host"
    assert sdfetch._advertised(line, "172.30.33.2", None) == line
    assert sdfetch._advertised(line, "198.51.100.1", "192.0.2.10") == line   # not our address: untouched


def test_mapped_address_is_read_from_a_check_response():
    import sdfetch
    from aioice import stun

    resp = stun.Message(message_method=stun.Method.BINDING, message_class=stun.Class.RESPONSE)
    resp.attributes["XOR-MAPPED-ADDRESS"] = ("192.0.2.10", 41494)
    sdfetch.net_reset()
    sdfetch._stun_count(bytes(resp), "in")
    assert sdfetch.NET["mapped"] == ("192.0.2.10", 41494) and sdfetch.NET["in_resp"] == 1
    sdfetch.NET.clear()


def test_nat_address_round_trips_through_the_data_file(tmp_path, monkeypatch):
    import sdfetch

    monkeypatch.setattr(sdfetch, "NAT_FILE", str(tmp_path / "sd_nat_ip"))
    assert sdfetch._load_nat_ip() is None
    sdfetch._save_nat_ip("192.0.2.10")
    assert sdfetch._load_nat_ip() == "192.0.2.10"
    (tmp_path / "sd_nat_ip").write_text("not an address")
    assert sdfetch._load_nat_ip() is None


def test_link_datagram_kinds():
    assert sdfetch._kind(b"\x00\x01" + b"\x00" * 18) == "stun"
    assert sdfetch._kind(b"\x17\xfe\xfd") == "dtls-data" and sdfetch._kind(b"\x15\xfe\xfd") == "dtls-alert"
    assert sdfetch._kind(b"\x2c\x00\x01") == "dtls13-data"   # DTLS 1.3 unified header
    assert sdfetch._kind(bytes([0x81, 205]) + b"\x00" * 10) == "rtcp-nack"
    assert sdfetch._kind(bytes([0x80, 96]) + b"\x00" * 10) == "rtp"
    assert sdfetch._kind(b"") == "empty" and sdfetch._kind(b"\xff") == "other"
    sdfetch.net_reset()
    sdfetch._count_kind(b"\x17\xfe", "out")
    sdfetch._count_kind(b"\x17\xfe", "out")
    assert "kinds in - out dtls-data=2" in sdfetch.net_stats(None)


def _range_tunnel(data, cut, honour=True):
    """A tunnel whose camera stalls after `cut` bytes of each answer and honours (or ignores) Range."""
    import asyncio  # noqa: F401
    t = tunnel()
    sent = []

    def send_http(method, path, headers=None, body=""):
        start = int([h for h in headers if h.startswith("Range:")][0].split("=")[1].rstrip("-"))
        sent.append(start)
        return len(sent)

    async def wait(sid, timeout, label=None, stall_s=None):
        start = sent[sid - 1] if honour else 0
        part = data[start:]
        body = part if stall_s is None else part[:cut]
        return {"status": ('{"contentLength":%d}' % len(part)).encode(), "body": bytearray(body), "end": False}

    t._send_http, t._wait = send_http, wait
    return t, sent


def test_fetch_resumes_a_stalled_clip_from_where_it_stopped():
    import asyncio
    data = bytes(range(256)) * 40          # 10240 bytes
    t, sent = _range_tunnel(data, 3000)
    assert asyncio.run(t.fetch("c.mp4", 30)) == data
    assert sent == [0, 3000, 6000, 9000]  # three retries, each from the last byte received


def test_fetch_restarts_when_the_camera_ignores_the_range():
    import asyncio
    data = b"x" * 5000
    t, sent = _range_tunnel(data, 3000, honour=False)
    assert asyncio.run(t.fetch("c.mp4", 30)) == data   # each retry starts the file over; the last one finishes
    assert sent == [0, 3000, 3000, 3000]


def test_a_blocking_recording_gets_the_rest_a_fresh_session(monkeypatch):
    import asyncio
    sessions, gets = [], []
    seg = [{"name": "bad.mp4", "timestamp": 1000, "period": 20, "path": "/dl/bad",
            "paths": [("downloadUrl", "/dl/bad"), ("videoUrl", "/vid/bad")]},
           {"name": "good.mp4", "timestamp": 2000, "period": 20, "path": "/dl/good",
            "paths": [("downloadUrl", "/dl/good")]}]

    class FakeTunnel:
        def __init__(self, *a):
            self.stalled = False
            sessions.append(self)

        async def connect(self): pass
        async def prepare(self, frame_wait=35): pass
        async def close(self): pass
        async def list_segments(self, lo, hi): return seg

        async def fetch(self, name, timeout, path):
            gets.append((len(sessions), path))
            if path.startswith("/dl/bad"):
                self.stalled = True     # never acknowledged: the session is no use after this
                return None
            return b"mp4:" + name.encode()

    monkeypatch.setattr(sdfetch, "_Tunnel", FakeTunnel)
    out = asyncio.run(sdfetch._run(None, "S", [("vbad", 1000), ("vgood", 2000)], None, 30, logging.getLogger("t")))
    assert out == {"vgood": b"mp4:good.mp4", "vbad": b"mp4:bad.mp4"}
    # session 1 blocks on bad; session 2 fetches good first, then bad by its videoUrl
    assert gets == [(1, "/dl/bad"), (2, "/dl/good"), (2, "/vid/bad")]


def _listing_tunnel(answers, gets, sessions):
    class FakeTunnel:
        def __init__(self, *a):
            self.stalled = False
            sessions.append(self)

        async def connect(self): pass
        async def prepare(self, frame_wait=35): self.frame_wait = frame_wait
        async def close(self): pass
        async def list_segments(self, lo, hi): return answers[len(sessions) - 1]

        async def fetch(self, name, timeout, path):
            gets.append((len(sessions), path))
            return b"mp4:" + name.encode()
    return FakeTunnel


def test_an_unanswered_listing_gets_a_fresh_session(monkeypatch):
    import asyncio
    seg = [{"name": "a.mp4", "timestamp": 1000, "period": 20, "path": "/dl/a", "paths": [("downloadUrl", "/dl/a")]}]
    sessions, gets, info = [], [], {}
    monkeypatch.setattr(sdfetch, "_Tunnel", _listing_tunnel([None, seg], gets, sessions))
    out = asyncio.run(sdfetch._run(None, "S", [("va", 1000)], None, 30, logging.getLogger("t"), info))
    assert out == {"va": b"mp4:a.mp4"}
    assert len(sessions) == 2 and gets == [(2, "/dl/a")]
    assert sessions[1].frame_wait == 35          # the fresh session waits for the camera like the first
    assert info.get("listed") is True


def test_a_listing_retry_leaves_the_blocked_clip_session(monkeypatch):
    import asyncio
    sessions, gets, info = [], [], {}
    monkeypatch.setattr(sdfetch, "_Tunnel", _listing_tunnel([None, None, None], gets, sessions))
    out = asyncio.run(sdfetch._run(None, "S", [("va", 1000)], None, 30, logging.getLogger("t"), info))
    assert out == {} and gets == []
    assert len(sessions) == 1 + sdfetch.LIST_RETRIES   # one retry, then the hourly run tries again
    assert "listed" not in info                        # an unanswered listing uses up no tries


def test_an_empty_card_is_not_retried(monkeypatch):
    import asyncio
    sessions, gets, info = [], [], {}
    monkeypatch.setattr(sdfetch, "_Tunnel", _listing_tunnel([[], []], gets, sessions))
    assert asyncio.run(sdfetch._run(None, "S", [("va", 1000)], None, 30, logging.getLogger("t"), info)) == {}
    assert len(sessions) == 1 and info.get("listed") is True


def test_clip_paths_lists_every_local_form():
    item = {"downloadUrl": "/dc/download/mp4/a.mp4?sn=S", "videoUrl": "https://cloud.example/x.mp4"}
    assert sdfetch._clip_paths(item, "a.mp4", "S") == [("downloadUrl", "/dc/download/mp4/a.mp4?sn=S"),
                                                       ("name", "/dc/video/mp4/a.mp4?sn=S")]


def test_deaf_camera_detection(monkeypatch):
    import time as _t
    now = _t.time()
    sdfetch.net_reset()
    sdfetch.NET.update({"out_req": 5, "in_resp": 2, "last_in_resp": now - 8, "last_in_req": now - 1})
    assert sdfetch._deaf()
    sdfetch.NET.update({"last_in_req": now - 10})    # the camera went quiet too: not one-way
    assert not sdfetch._deaf()
    sdfetch.NET.update({"last_in_req": now - 1, "in_resp": 4})
    assert not sdfetch._deaf()                       # only one unanswered check


def test_send_audio_option():
    import bridge
    bridge.sd_tuning({})
    assert sdfetch.SEND_AUDIO[0] is True          # on by default: the camera needs it
    bridge.sd_tuning({"sd_send_audio": False})
    assert sdfetch.SEND_AUDIO[0] is False
    bridge.sd_tuning({})


def test_peer_out_fields_name_keys_not_values():
    f = sdfetch._peer_out_fields
    assert f({"method": "PEER_OUT", "senderClientId": "CAM1", "name": "phone"}, "CAM1") == \
        (["name", "senderClientId"], ["senderClientId"])
    assert f({"method": "PEER_OUT"}, "CAM1") == ([], [])

def test_a_stalled_clip_gets_a_fresh_acknowledgement_before_a_new_request(monkeypatch):
    import asyncio

    class Sctp:
        _sent_queue = []
        _sack_misordered = set()
        sent = 0

    async def fake_sack(self):
        Sctp.sent += 1

    monkeypatch.setattr(sdfetch, "_sctp_sack", fake_sack)

    class Pc:
        sctp = Sctp()
        iceConnectionState = "completed"

    sdfetch.net_reset()
    t = tunnel()
    t.pc = Pc()
    t.rx = [frame(0x12, 3, 0, b'{"contentLength":10}'), frame(0x16, 3, 1, b"abc")]
    monkeypatch.setattr(sdfetch, "NUDGE_AFTER_S", 0.2)
    d = asyncio.run(t._wait(3, 0.8, label="x.mp4", stall_s=5))
    assert bytes(d["body"]) == b"abc" and Sctp.sent == 1   # one nudge per stall, not one per poll


def test_a_camera_that_goes_silent_ends_the_session(monkeypatch):
    import asyncio
    import time as _t

    class Pc:
        sctp = None
        iceConnectionState = "completed"

    sdfetch.net_reset()
    sdfetch.NET["last_in"] = _t.time() - 30
    t = tunnel()
    t.pc = Pc()
    assert asyncio.run(t._wait(3, 10, label="x.mp4")) is None
    assert t.stalled is True


def test_resent_chunks_are_counted_for_the_whole_session():
    sdfetch.net_reset()
    s = type("S", (), {})()
    s._last_received_tsn, s._sack_misordered, s._sack_duplicates = 10, set(), []
    assert sdfetch.RTCSctpTransport._mark_received(s, 10) is True     # already had it
    assert sdfetch.RTCSctpTransport._mark_received(s, 11) is False
    assert sdfetch.NET["rtx"] == 1 and "resent to us 1" in sdfetch.net_stats(type("P", (), {"sctp": s})())


def test_signalling_stage_text_has_counts_not_ids():
    text = sdfetch.stage_text({"auth": "ok", "join": "ok", "peer_in": 1, "offers": 2, "answer": False,
                               "candidates": 0, "peer_out": 1})
    assert text == "auth ok, join ok, peer-in 1, offers 2, no answer, 0 candidate(s), peer-out 1"


def test_delayed_ack_every_second_packet_and_at_once_on_a_gap(monkeypatch):
    import asyncio
    sent = []

    async def fake_sack(self):
        sent.append(1)
        self._sack_needed = False

    monkeypatch.setattr(sdfetch, "_sctp_sack", fake_sack)
    sdfetch.net_reset()

    async def run():
        s = type("S", (), {})()
        s._sack_misordered, s._sack_duplicates, s._sack_needed = set(), [], True
        s._loop = asyncio.get_running_loop()
        await sdfetch._sctp_sack_delayed(s)           # first packet: wait for a second one
        assert sent == []
        await sdfetch._sctp_sack_delayed(s)           # second packet: acknowledge both
        assert sent == [1]
        s._sack_needed = True
        await sdfetch._sctp_sack_delayed(s)           # a lone packet is acknowledged by the timer
        await asyncio.sleep(sdfetch.SACK_DELAY_S + 0.1)
        assert sent == [1, 1]
        s._sack_needed, s._sack_misordered = True, {5}
        await sdfetch._sctp_sack_delayed(s)           # a gap: at once
        assert sent == [1, 1, 1]
    asyncio.run(run())
    assert sdfetch.NET["sacks"] == 3


def test_delayed_ack_option(monkeypatch):
    import bridge
    bridge.sd_tuning({"sd_delayed_ack": False})
    assert sdfetch.SACK_EVERY[0] == 1
    bridge.sd_tuning({})
    assert sdfetch.SACK_EVERY[0] == 2


def test_run_reports_sessions_blocks_and_retries(monkeypatch):
    import asyncio
    seg = [{"name": "a.mp4", "timestamp": 1000, "period": 20, "path": "/dl/a", "paths": [("downloadUrl", "/dl/a")]}]
    sessions, gets, info = [], [], {}
    monkeypatch.setattr(sdfetch, "_Tunnel", _listing_tunnel([None, seg], gets, sessions))
    asyncio.run(sdfetch._run(None, "S", [("va", 1000)], None, 30, logging.getLogger("t"), info))
    assert (info["sessions"], info["list_retries"], info["blocked"]) == (2, 1, 0) and "error" not in info
    sessions.clear(); info = {}
    monkeypatch.setattr(sdfetch, "_Tunnel", _listing_tunnel([None, None], gets, sessions))
    asyncio.run(sdfetch._run(None, "S", [("va", 1000)], None, 30, logging.getLogger("t"), info))
    assert info["error"] == "listing unanswered"


def _chunk_tunnel(data, cut=None, honour=True, past_end="416", declares="file"):
    """A tunnel whose camera answers closed ranges, optionally stalling after `cut` bytes of the first answer.
    declares: "file" (what the real camera does: the whole file's length whatever the range) or "range"
    (plain HTTP: the range's own length). past_end: what a range past the end gets ("416" or "empty")."""
    t = tunnel()
    sent = []

    def send_http(method, path, headers=None, body=""):
        lo, hi = [h for h in headers if h.startswith("Range:")][0].split("=")[1].split("-")
        sent.append((int(lo), int(hi)))
        return len(sent)

    async def wait(sid, timeout, label=None, stall_s=None, want=None):
        lo, hi = sent[sid - 1] if honour else (0, len(data) - 1)
        if lo >= len(data):
            if past_end == "416":
                return {"status": b'{"httpCode":416,"contentLength":0}', "body": bytearray(), "end": True}
            return {"status": b'{"httpCode":206,"contentLength":0}', "body": bytearray(), "end": True}
        part = data[lo:hi + 1]
        body = part[:cut] if (cut and sid == 1 and stall_s is not None) else part
        length = len(data) if declares == "file" else len(part)
        return {"status": ('{"httpCode":206,"contentLength":%d}' % length).encode(), "body": bytearray(body),
                "end": False}

    t._send_http, t._wait = send_http, wait
    return t, sent


def test_chunked_fetch_with_the_camera_declaring_the_whole_file():
    import asyncio
    data = bytes(range(256)) * 10          # 2560 bytes
    sdfetch.CHUNK_KB[0] = 1
    try:
        t, sent = _chunk_tunnel(data)
        assert asyncio.run(t.fetch("c.mp4", 30)) == data
        assert sent == [(0, 1023), (1024, 2047), (2048, 2559)]   # the last range stops at the file's end
    finally:
        sdfetch.CHUNK_KB[0] = 0


def test_chunked_fetch_with_plain_http_range_lengths():
    import asyncio
    data = bytes(range(256)) * 10
    sdfetch.CHUNK_KB[0] = 1
    try:
        t, sent = _chunk_tunnel(data, declares="range")
        assert asyncio.run(t.fetch("c.mp4", 30)) == data
        assert sent == [(0, 1023), (1024, 2047), (2048, 3071)]
        for past_end in ("416", "empty"):             # a whole number of ranges ends one request past the end
            t, sent = _chunk_tunnel(b"y" * 2048, declares="range", past_end=past_end)
            assert asyncio.run(t.fetch("c.mp4", 30)) == b"y" * 2048
            assert sent == [(0, 1023), (1024, 2047), (2048, 3071)]
    finally:
        sdfetch.CHUNK_KB[0] = 0


def test_chunked_fetch_resumes_a_stalled_range():
    import asyncio
    data = bytes(range(256)) * 6           # 1536 bytes
    sdfetch.CHUNK_KB[0] = 1
    try:
        t, sent = _chunk_tunnel(data, cut=300)
        assert asyncio.run(t.fetch("c.mp4", 30)) == data
        assert sent == [(0, 1023), (300, 1323), (1324, 1535)]
    finally:
        sdfetch.CHUNK_KB[0] = 0


def test_chunked_fetch_takes_the_whole_file_when_the_range_is_ignored():
    import asyncio
    data = b"z" * 3000
    sdfetch.CHUNK_KB[0] = 1
    try:
        t, sent = _chunk_tunnel(data, honour=False)
        assert asyncio.run(t.fetch("c.mp4", 30)) == data
        assert len(sent) == 1
    finally:
        sdfetch.CHUNK_KB[0] = 0


def test_wait_returns_once_the_wanted_bytes_are_in():
    import asyncio
    t = tunnel()
    t.rx = [frame(0x12, 7, 0, b'{"httpCode":206,"contentLength":5000}'), frame(0x16, 7, 1, b"a" * 1024)]
    d = asyncio.run(t._wait(7, 2, want=1024))
    assert len(d["body"]) == 1024


def test_chunk_option_is_clamped_and_zero_turns_it_off():
    import bridge
    bridge.sd_tuning({"sd_chunk_kb": 10})
    assert sdfetch.CHUNK_KB[0] == 64
    bridge.sd_tuning({"sd_chunk_kb": 0})
    assert sdfetch.CHUNK_KB[0] == 0
    bridge.sd_tuning({"sd_chunk_kb": "junk"})
    assert sdfetch.CHUNK_KB[0] == 0
