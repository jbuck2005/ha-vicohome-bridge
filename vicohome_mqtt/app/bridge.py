"""Vicohome -> MQTT bridge for Home Assistant.

Polls the Vicohome cloud, publishes each NEW event once (oldest first), keeps the newest
event as the camera's "last" state, publishes the snapshot as image bytes, and creates
the Home Assistant entities through MQTT discovery.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import signal
import sys
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import paho.mqtt.client as mqtt
import requests

from accounts import Accounts
from clips import PERIOD_SLACK_S, TRACE_RE, TRUST_AFTER_S, ClipBudget, ClipMaker, mp4_seconds, tool_env
from logins import SAVED, Logins, account_key, mqtt_key
from night import Night
from tracker import MAX_WINDOW_S, OVERLAP_S, Tracker
from vicohome import AuthError, Device, Event, VicohomeClient, VicohomeError

VERSION = "0.5.1-dev.5"
LOG = logging.getLogger("vicohome")
OPTIONS_FILE = "/data/options.json"
STATE_FILE = "/data/state.json"
SD_KEY_FILE = "/data/sd_key"
TOKEN_FILE = "/data/token.json"
EXTRA_TOKEN_FILE = "/data/token-{}.json"   # one for each of extra_accounts
LOGINS_FILE = "/data/logins.json"          # the passwords, once they are out of the settings
MEDIA_ROOT = Path("/media")
RECENT_IN_ATTRIBUTES = 10
# Visits that reach the cloud late (a camera that was offline uploads them afterwards): the regular poll only looks
# back OVERLAP_S, so this often one looks back MAX_WINDOW_S. That is also how long clips are kept past the limit.
LOOK_BACK_EVERY_S = 15 * 60
# A new visit that isn't among the newest RECENT_IN_ATTRIBUTES is passed on in the "late" list of the today message,
# this many at a time: until its clip has been there for a while, or for an hour without one.
LATE_IN_ATTRIBUTES = 15
LATE_WITH_CLIP_S, LATE_WITHOUT_CLIP_S = 600, 3600
CLOUD_LINKS = ("image_url", "keyshot_url", "video_url")   # kept in the state file, never published
# Clip repair: how often the kept visits of the last REPAIR_WINDOW_S are checked against the cloud,
# how soon after a start, and how many times one clip is made again before it is left alone.
REPAIR_EVERY_S = 3600
SD_STATS_DAYS = 14          # days of SD card run counts kept in the state file and the sensor
KEEP_RECENT_S = 24 * 3600   # clips this young are kept past the limit on a busy day (up to clips_max)
NO_LINK_AFTER_S = 20 * 60   # log a visit the cloud still lists without a video link this long after it
REPAIR_FIRST_AFTER_S = 120
REPAIR_WINDOW_S = 48 * 3600
MAX_REPAIRS = 3
GONE_AFTER_POLLS = 3   # device lists in a row without a camera before it is shown as offline
# SD-card backfill: when the cloud clip is incomplete (receivedAllSlice false) and the camera has a
# card, pull the full recording from the card over WebRTC. Each fetch wakes the battery camera and
# briefly signs the phone app out, so it is capped per cycle and tried a limited number of times.
SD_MAX_PER_CYCLE = 6
SD_MAX_TRIES = 2
LONGER_BY_S = 0.5          # the card's clip replaces a saved one only when it is longer by more than this
# How often the camera may be woken to pull clips from its SD card (hours). The default, 1, matches the
# hourly clip repair. Higher means fewer camera wakes and longer battery life, at the cost of a longer wait
# before an incomplete (cloud_first) or SD-sourced (sd_only) clip appears. cloud_only never wakes the camera.
SD_FETCH_HOURS_DEFAULT, SD_FETCH_HOURS_MAX = 1, 24
# visit_source sd_poll: learn about visits by reading the camera's SD card every sd_poll_minutes instead
# of the cloud's event list. Each poll wakes the battery camera and signs the phone app out of live view
# for about half a minute, so the interval has a floor. A recording that started less than SD_SETTLE_S
# ago may still be growing and waits for the next poll; windows overlap by SD_POLL_OVERLAP_S so it is
# picked up then. At most SD_POLL_MAX_FETCH clips are pulled per poll; older ones are left to the backfill.
SD_POLL_MINUTES_DEFAULT, SD_POLL_MINUTES_MIN, SD_POLL_MINUTES_MAX = 60, 15, 1440
SD_POLL_WARN_BELOW = 30
SD_SETTLE_S = 90
SD_POLL_OVERLAP_S = 900
SD_POLL_MAX_FETCH = 30
# A read looks back a day at most, or, after the first one, far enough to cover the longest interval plus a night.
SD_POLL_LOOKBACK_FIRST_S, SD_POLL_LOOKBACK_S = 24 * 3600, 48 * 3600
# Re-fetch clips button: how many hours back the manual re-fetch lists by default, and its ceiling.
REFETCH_HOURS_DEFAULT, REFETCH_HOURS_MAX = 2, 24
# HA serves <config>/www at /local/. New-style map "homeassistant_config" mounts it at /homeassistant.
HA_CONFIG_DIRS = (Path("/homeassistant"), Path("/config"))


def jpeg_frame(path: Path, at_s: float = 1.0, ffmpeg: str = "ffmpeg", timeout_s: int = 30) -> bytes | None:
    """One JPEG frame from a video file, or None."""
    import subprocess
    try:
        out = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{at_s:.2f}",
                              "-i", str(path), "-frames:v", "1", "-q:v", "3", "-f", "image2", "-c:v", "mjpeg",
                              "pipe:1"], capture_output=True, timeout=timeout_s, check=False, env=tool_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 and out.stdout.startswith(b"\xff\xd8") else None


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "x"


def id_prefix(name: str, model: str) -> str | None:
    """The start of a camera's entity ids when Home Assistant can't make readable ones from its name, else None.

    Some cameras come with a Chinese factory name, which Home Assistant spells out in pinyin. Accented, Cyrillic
    and other names it can spell out are left to it."""
    if not any(unicodedata.name(ch, "").startswith("CJK ") for ch in name):
        return None
    return f"vicohome_{slug(model)}"


def folder_name(text: Any, default: str = "vicohome") -> str:
    """One folder name from an option: no path separators and no leading dots, so it stays inside /media."""
    return re.sub(r"[^A-Za-z0-9 _.-]+", "_", str(text or "")).strip(" ._") or default


def load_options() -> dict[str, Any]:
    defaults = {
        "provider": "vicohome", "email": "", "password": "", "region": "us",
        "api_base_override": "", "birdnee_base_override": "",
        "extra_accounts": [],
        "poll_interval": 60, "bootstrap_hours": 24, "base_topic": "vicohome_mqtt",
        "discovery_prefix": "homeassistant", "image_source": "keyshot",
        "save_images": True, "media_folder": "vicohome", "retention_days": 30,
        "motion_seconds": 60, "log_level": "info",
        "save_clips": True, "clips_to_keep": 60, "clips_max": 600, "clip_folder": "vicohome",
        "clip_source": "cloud_first", "sd_fetch_hours": 1, "sd_rx_window_kb": 1024, "sd_chunk_kb": 0, "sd_nat_candidate": True, "sd_send_audio": True, "sd_delayed_ack": True, "sd_night_pause": True,
        "visit_source": "cloud", "sd_poll_minutes": SD_POLL_MINUTES_DEFAULT,
        "mqtt_host": "", "mqtt_port": 1883, "mqtt_username": "", "mqtt_password": "",
    }
    try:
        with open(OPTIONS_FILE, encoding="utf-8") as fh:
            defaults.update({k: v for k, v in json.load(fh).items() if v is not None})
    except FileNotFoundError:
        pass
    return defaults


SD_TEST_DEFAULT = 2


def sd_test_count(payload: bytes) -> int:
    """Clips per camera for the SD test: the button sends PRESS (the default); an automation a number."""
    try:
        n = float(payload.decode().strip())
    except (UnicodeDecodeError, ValueError):
        return SD_TEST_DEFAULT
    if n != n or n in (float("inf"), float("-inf")):
        return SD_TEST_DEFAULT
    return max(1, min(SD_MAX_PER_CYCLE, int(n)))


def hours_from(payload: bytes, default: int) -> int:
    """Hours for a clip re-fetch: a number in the payload (1-24), otherwise the default."""
    try:
        hours = round(float(payload.decode().strip()))
    except (UnicodeDecodeError, ValueError, OverflowError):
        return default
    return min(REFETCH_HOURS_MAX, max(1, hours))


def sd_poll_minutes(opts: dict[str, Any]) -> int:
    """The SD poll interval, held to 15-1440 minutes (a bad value falls back to the default)."""
    try:
        minutes = int(opts.get("sd_poll_minutes") or SD_POLL_MINUTES_DEFAULT)
    except (TypeError, ValueError):
        minutes = SD_POLL_MINUTES_DEFAULT
    return min(SD_POLL_MINUTES_MAX, max(SD_POLL_MINUTES_MIN, minutes))


def sd_polling(opts: dict[str, Any]) -> bool:
    return opts.get("visit_source", "cloud") == "sd_poll"


def clip_mode(opts: dict[str, Any]) -> str:
    """clip_source, except that visits found on the SD card always take their clip from the card."""
    return "sd_only" if sd_polling(opts) else opts.get("clip_source", "cloud_first")


def _named_bird(rec: dict) -> bool:
    return str(rec.get("bird") or "").strip().lower() not in ("", "unidentified", "unknown")


_sd_key: bytes | None = None


def sd_key() -> bytes:
    """A random key kept in /data, made on first use. SD visit ids are keyed with it so they can't be guessed."""
    global _sd_key
    if _sd_key is None:
        try:
            _sd_key = Path(SD_KEY_FILE).read_bytes()
        except FileNotFoundError:
            _sd_key = b""
        if len(_sd_key) < 16:
            _sd_key = secrets.token_bytes(32)
            try:
                fd = os.open(SD_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(_sd_key)
            except OSError as err:   # still unguessable, just not stable across restarts
                LOG.warning("Could not save the SD visit key: %s", err.__class__.__name__)
    return _sd_key


def sd_trace_id(serial: str, ts: float) -> str:
    """A visit id for an SD recording: stable across polls, unique per camera, and free of the serial and the time.
    Clip files are named after it and served under /local/ without a login, so it must not be guessable: the
    old form (a hash of the serial plus the start time) let anyone who saw one link try timestamps for the rest."""
    mac = hmac.new(sd_key(), f"{serial}|{int(ts)}".encode(), hashlib.sha256).hexdigest()
    return f"sd-{mac[:24]}"


def legacy_sd_trace_id(serial: str, ts: float) -> str:
    """The id 0.4.2 gave an SD recording. Only used to recognise visits already in the history."""
    return f"sd-{hashlib.sha256(serial.encode()).hexdigest()[:6]}-{int(ts)}"


def mqtt_settings(opts: dict[str, Any], logins: Logins | None = None) -> dict[str, Any]:
    if opts.get("mqtt_host"):
        password = opts.get("mqtt_password")
        if logins:
            password = logins.password(mqtt_key(opts), password)
        if opts.get("mqtt_password") == SAVED and password in ("", SAVED):
            raise SystemExit("There is no saved password for this MQTT broker and user: type mqtt_password again")
        return {"host": opts["mqtt_host"], "port": int(opts.get("mqtt_port") or 1883),
                "username": opts.get("mqtt_username") or None,
                "password": password or None}
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise SystemExit("No mqtt_host option and no SUPERVISOR_TOKEN: cannot find the MQTT broker")
    resp = requests.get("http://supervisor/services/mqtt", timeout=10,
                        headers={"Authorization": f"Bearer {token}"})
    resp.raise_for_status()
    data = resp.json().get("data") or {}
    return {"host": data["host"], "port": int(data.get("port", 1883)),
            "username": data.get("username"), "password": data.get("password")}


def cloud_api(opts: dict[str, Any], tracker: Tracker, store: Logins | None = None) -> VicohomeClient | Accounts:
    """The cloud client: a plain one for one account, or Accounts when `extra_accounts` has any."""
    logins = [opts] + [a for a in opts.get("extra_accounts") or [] if isinstance(a, dict)]
    usable: dict[str, tuple[int, VicohomeClient]] = {}   # account key -> its number in the log, and its client
    listed = {mqtt_key(opts)}   # the logins whose saved password is kept
    for number, login in enumerate(logins, 1):
        email, password = str(login.get("email") or "").strip(), login.get("password") or ""
        provider = login.get("provider") or "vicohome"
        key = account_key(login)
        listed.add(key)
        if store and email:
            password = store.password(key, password)
            if not password and login.get("password") == SAVED:
                LOG.error("There is no saved password for account %d (was its email or provider changed?): type "
                          "the password again in the add-on configuration", number)
                continue
        if not email or not password:
            LOG.error("Account %d needs both an email and a password; leaving it out", number)
            continue
        if key in usable:
            LOG.error("Account %d is the same as account %d; using it once", number, usable[key][0])
            continue
        usable[key] = number, VicohomeClient(
            email, password, login.get("region") or "us", login.get("api_base_override") or "",
            token_file=TOKEN_FILE if login is opts else EXTRA_TOKEN_FILE.format(key), provider=provider,
            birdnee_base=login.get("birdnee_base_override") or "")
        if store:
            store.watch(key, login.get("password"), usable[key][1].password_works)
    if not usable:
        raise SystemExit("No account to use: check 'email' and 'password' in the add-on configuration")
    if store:
        store.keep_only(listed)
    for path in Path(EXTRA_TOKEN_FILE).parent.glob(Path(EXTRA_TOKEN_FILE).name.format("*")):
        if path.stem.split("-")[-1] not in usable:
            path.unlink(missing_ok=True)   # the login of an account that was removed
    if len(usable) == 1:
        tracker.account_polls.clear()
        tracker.account_since.clear()
        return next(iter(usable.values()))[1]
    if tracker.bootstrapped and not tracker.account_polls:
        # Accounts were just added: the first one carries on from the bridge's last poll.
        tracker.account_polls[next(iter(usable))] = tracker.last_poll or time.time()
    for key in set(tracker.account_polls) - set(usable):
        del tracker.account_polls[key]
        tracker.account_since.pop(key, None)
    LOG.info("Using %d accounts", len(usable))
    return Accounts([(n, key, client) for key, (n, client) in usable.items()], tracker.account_polls,
                    max(30, int(opts["poll_interval"])), since=tracker.account_since)


class Bridge:
    def __init__(self, opts: dict[str, Any]) -> None:
        self.opts = opts
        self.base = opts["base_topic"].strip("/")
        self.prefix = opts["discovery_prefix"].strip("/")
        try:
            self.tz = ZoneInfo(os.environ.get("TZ") or "UTC")
        except ZoneInfoNotFoundError:
            self.tz = ZoneInfo("UTC")
        self.status_topic = f"{self.base}/status"
        self.refetch_topic = f"{self.base}/clips/refetch"
        self.refetch_hours_topic = f"{self.base}/clips/refetch_hours"
        self.sd_test_topic = f"{self.base}/clips/sd_test"
        self.stop = threading.Event()
        self.discovered: dict[str, dict[str, Any]] = {}   # serial -> the device details last sent to HA
        self.missing: dict[str, int] = {}   # serial -> device lists in a row without that camera
        self.device_info: dict[str, Device] = {}
        self.last_error = ""
        self.last_ok: float | None = None
        self.tracker = Tracker(STATE_FILE, self.tz)
        self.media_folder = folder_name(opts["media_folder"])
        self.logins = Logins(LOGINS_FILE, OPTIONS_FILE)
        self.api = cloud_api(opts, self.tracker, self.logins)
        # A poll and a clip re-fetch (started from MQTT) never run at the same time.
        self.lock = threading.Lock()
        self.refetch_hours = REFETCH_HOURS_DEFAULT
        self.refetching = False
        self.sd_testing = False
        self._refetch_hours_known = False
        self.last_refetch: dict[str, Any] | None = None
        self.clips: ClipMaker | None = None
        self.mqtt_ok = False   # the broker has accepted the login since the start
        self.mqtt = self._mqtt_client()
        self._last_cleanup = 0.0
        self.clips = self._clip_maker()
        self.budget = ClipBudget(self.tracker.clip_budget, int(self.opts["clips_to_keep"]),
                                 int(self.opts["clips_max"]))
        self._no_link: set[str] = set()   # visits already logged as having no video link
        self._late_shown: dict[tuple[str, bool], float] = {}   # (visit, has a clip) -> in the "late" list since
        self._next_look_back = 0.0  # next poll that looks back a whole day (LOOK_BACK_EVERY_S)
        self._last_save = 0.0
        self._next_repair = time.time() + REPAIR_FIRST_AFTER_S
        self._next_sd_fetch = 0.0   # next time the camera may be woken for SD clips (sd_fetch_hours)
        self._next_sd_poll = 0.0    # next SD-card visit poll (visit_source sd_poll)
        uses_card = clip_mode(opts) != "cloud_only" and (self.clips or self.sd_polling())
        self.night = None   # None: no night pause
        if uses_card and opts["sd_night_pause"]:
            self.night = Night(self.tz, opts.get("latitude"), opts.get("longitude"))

    # ---- MQTT -----------------------------------------------------------
    def _mqtt_client(self) -> mqtt.Client:
        cfg = mqtt_settings(self.opts, self.logins)
        if self.opts.get("mqtt_host"):
            self.logins.watch(mqtt_key(self.opts), self.opts.get("mqtt_password"), lambda: self.mqtt_ok)
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"vicohome-mqtt-{os.getpid()}")
        if cfg["username"]:
            client.username_pw_set(cfg["username"], cfg["password"])
        client.will_set(self.status_topic, "offline", qos=1, retain=True)
        client.on_connect = self._on_connect
        client.on_disconnect = lambda *a: LOG.warning("MQTT disconnected, will reconnect")
        client.reconnect_delay_set(1, 60)
        LOG.info("Connecting to MQTT %s:%s", cfg["host"], cfg["port"])
        client.connect_async(cfg["host"], cfg["port"], keepalive=60)
        client.loop_start()
        return client

    def _on_connect(self, client, userdata, flags, reason, properties=None) -> None:
        if reason.is_failure:
            LOG.error("MQTT connect failed: %s", reason)
            return
        LOG.info("MQTT connected")
        self.mqtt_ok = True
        client.publish(self.status_topic, "online", qos=1, retain=True)
        client.subscribe(f"{self.prefix}/status")
        client.message_callback_add(f"{self.prefix}/status", self._on_ha_status)
        for topic, handler in ((self.refetch_topic, self._on_refetch),
                               (self.sd_test_topic, self._on_sd_test),
                               (f"{self.refetch_hours_topic}/set", self._on_refetch_hours),
                               (self.refetch_hours_topic, self._on_refetch_hours)):  # retained: restores it
            client.subscribe(topic)
            client.message_callback_add(topic, handler)
        # Re-send discovery after a reconnect (the broker may have restarted without persistence).
        for serial in list(self.discovered):
            self._publish_discovery(serial)

    def _on_ha_status(self, client, userdata, msg) -> None:
        if msg.payload == b"online":
            LOG.info("Home Assistant came online, re-sending discovery")
            for serial in list(self.discovered):
                self._publish_discovery(serial)

    def pub(self, topic: str, payload: Any, retain: bool = True) -> None:
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload)
        self.mqtt.publish(topic, payload, qos=1, retain=retain)

    # ---- discovery ------------------------------------------------------
    def _device(self, serial: str) -> dict[str, Any]:
        dev = self.device_info.get(serial)
        name = dev.name if dev else (self.tracker.cameras.get(serial) or {}).get("name") or f"Camera {serial}"
        info = {"identifiers": [f"vicohome_mqtt_{serial}"], "name": name,
                "manufacturer": "Vicohome", "model": dev.model if dev else "Camera",
                "sw_version": f"bridge {VERSION}"}
        if dev and dev.mac:
            info["connections"] = [["mac", dev.mac.lower()]]
        return info

    def _publish_discovery(self, serial: str) -> None:
        t = f"{self.base}/{serial}"
        avail = {"availability_topic": self.status_topic}
        dev = self._device(serial)
        uid = f"vicohome_mqtt_{serial}"
        ids = id_prefix(dev["name"], dev["model"])

        def cfg(component: str, key: str, body: dict[str, Any]) -> None:
            body = {**body, **avail, "unique_id": f"{uid}_{key}", "device": dev}
            body.setdefault("has_entity_name", True)
            if ids:   # only used for entities Home Assistant doesn't know yet; it keeps the ids it has
                body["default_entity_id"] = f"{component}.{ids}_{slug(body['name'])}"
            body.setdefault("origin", {"name": "ha-vicohome-mqtt", "sw_version": VERSION})
            self.pub(f"{self.prefix}/{component}/{uid}/{key}/config", body)

        cfg("sensor", "last_bird", {
            "name": "Last bird", "icon": "mdi:bird", "state_topic": f"{t}/last",
            "value_template": "{{ value_json.bird }}", "json_attributes_topic": f"{t}/last"})
        cfg("sensor", "last_visit", {
            "name": "Last visit", "device_class": "timestamp", "state_topic": f"{t}/last",
            "value_template": "{{ value_json.time }}"})
        cfg("sensor", "visits_today", {
            "name": "Visits today", "icon": "mdi:counter", "state_topic": f"{t}/today",
            "value_template": "{{ value_json.count }}", "unit_of_measurement": "visits",
            "state_class": "measurement", "json_attributes_topic": f"{t}/today"})
        cfg("image", "snapshot", {
            "name": "Snapshot", "image_topic": f"{t}/image", "content_type": "image/jpeg"})
        cfg("event", "visit", {
            "name": "Visit", "state_topic": f"{t}/event",
            "event_types": ["bird", "unidentified"]})
        cfg("binary_sensor", "motion", {
            "name": "Motion", "device_class": "motion", "state_topic": f"{t}/motion",
            "off_delay": int(self.opts["motion_seconds"])})
        cfg("sensor", "battery", {
            "name": "Battery", "device_class": "battery", "unit_of_measurement": "%",
            "state_class": "measurement", "state_topic": f"{t}/telemetry",
            "value_template": "{{ value_json.battery }}"})
        cfg("sensor", "wifi", {
            "name": "WiFi signal", "device_class": "signal_strength", "unit_of_measurement": "dBm",
            "state_class": "measurement", "entity_category": "diagnostic",
            "state_topic": f"{t}/telemetry", "value_template": "{{ value_json.signal }}"})
        cfg("binary_sensor", "online", {
            "name": "Online", "device_class": "connectivity", "entity_category": "diagnostic",
            "state_topic": f"{t}/telemetry",
            "value_template": "{{ 'ON' if value_json.online else 'OFF' }}"})
        cfg("binary_sensor", "charging", {
            "name": "Charging", "device_class": "battery_charging", "entity_category": "diagnostic",
            "state_topic": f"{t}/telemetry",
            "value_template": "{{ 'ON' if value_json.charging else 'OFF' }}"})
        cfg("sensor", "ip", {
            "name": "IP address", "icon": "mdi:ip-network", "entity_category": "diagnostic",
            "state_topic": f"{t}/telemetry", "value_template": "{{ value_json.ip }}"})
        cfg("sensor", "cloud_status", {
            "name": "Cloud status", "icon": "mdi:cloud-check", "entity_category": "diagnostic",
            "state_topic": f"{self.base}/bridge", "value_template": "{{ value_json.status }}",
            "json_attributes_topic": f"{self.base}/bridge"})
        cfg("sensor", "last_poll", {
            "name": "Last cloud poll", "device_class": "timestamp", "entity_category": "diagnostic",
            "state_topic": f"{self.base}/bridge", "value_template": "{{ value_json.last_ok }}"})
        if self.clips:
            cfg("sensor", "clip_storage", {
                "name": "Clip storage", "icon": "mdi:filmstrip-box-multiple", "unit_of_measurement": "MB",
                "device_class": "data_size", "state_class": "measurement", "entity_category": "diagnostic",
                "state_topic": f"{self.base}/clips", "value_template": "{{ value_json.size_mb }}",
                "json_attributes_topic": f"{self.base}/clips"})
            cfg("sensor", "clip_limit", {
                "name": "Clip limit", "icon": "mdi:arrow-expand-vertical", "unit_of_measurement": "clips",
                "entity_category": "diagnostic", "state_topic": f"{self.base}/clips",
                "value_template": "{{ value_json.limit }}"})
            cfg("button", "refetch_clips", {
                "name": "Re-fetch clips", "icon": "mdi:filmstrip-box-multiple",
                "command_topic": self.refetch_topic, "payload_press": "PRESS"})
            if clip_mode(self.opts) != "cloud_only":
                cfg("button", "sd_test", {
                    "name": "Test SD fetch", "icon": "mdi:sd", "entity_category": "diagnostic",
                    "command_topic": self.sd_test_topic, "payload_press": "PRESS"})
                cfg("sensor", "sd_clips_today", {
                    "name": "SD clips today", "icon": "mdi:sd", "unit_of_measurement": "clips",
                    "state_class": "total_increasing", "entity_category": "diagnostic",
                    "state_topic": f"{self.base}/sd", "value_template": "{{ value_json.pulled }}",
                    "json_attributes_topic": f"{self.base}/sd"})
            cfg("number", "refetch_hours", {
                "name": "Re-fetch hours", "icon": "mdi:history", "entity_category": "config",
                "command_topic": f"{self.refetch_hours_topic}/set", "state_topic": self.refetch_hours_topic,
                "min": 1, "max": REFETCH_HOURS_MAX, "step": 1, "mode": "box", "unit_of_measurement": "h"})
        self.discovered[serial] = dev

    def ensure_discovery(self, serial: str) -> None:
        """Send discovery once, and again when the name or model changes: after a restart it first goes out
        before the cloud's device list is in, so without the model."""
        if self.discovered.get(serial) != self._device(serial):
            LOG.info("Publishing Home Assistant discovery for camera %s", serial)
            self._publish_discovery(serial)

    # ---- clips ----------------------------------------------------------
    def _clip_maker(self) -> ClipMaker | None:
        if not self.opts["save_clips"]:
            return None
        root = next((d for d in HA_CONFIG_DIRS if (d / "configuration.yaml").exists()), None)
        if root is None:
            LOG.warning("Home Assistant config folder not mapped; clips disabled")
            return None
        sub = slug(self.opts["clip_folder"])
        # Plain http playlists only when an account's API was itself pointed at an http address (a test cloud).
        clients = [acc.client for acc in getattr(self.api, "accounts", [])] or [self.api]
        test_cloud = any(str(getattr(c, "base", "")).startswith("http://") for c in clients)
        return ClipMaker(root / "www" / sub, f"/local/{sub}", self.api.fetch_text,
                         schemes=("https", "http") if test_cloud else ("https",))

    def clip_keep(self, serial: str, now: float | None = None) -> int:
        """How many of a camera's newest clips to keep: the limit, or its visits of the last 24 hours if more.

        A busy day can have more visits than the limit (it only grows at the next midnight audit), and
        pruning by count alone would delete that morning's clips. Recent clips are kept up to clips_max,
        and only while the disk has room.
        """
        cap = self.budget.cap
        now = time.time() if now is None else now
        recent = sum(1 for r in self.tracker.recent(serial, self.budget.maximum) if r["timestamp"] >= now - KEEP_RECENT_S)
        if recent <= cap:
            return cap
        try:
            free = shutil.disk_usage(self.clips.folder.parent).free
        except (OSError, AttributeError):
            free = None
        if free is not None and free < ClipBudget.MIN_FREE_BYTES_TO_GROW:
            return cap
        return min(self.budget.maximum, recent)

    def kept_visits(self, now: float | None = None) -> list[dict[str, Any]]:
        """The visits whose clips are kept, newest first. Each camera has the limit to itself, so one
        camera's visits (with or without a clip) never push out another's clips."""
        recs = [r for serial in self.tracker.cameras
                for r in self.tracker.recent(serial, self.clip_keep(serial, now))
                if TRACE_RE.fullmatch(str(r["trace_id"]))]   # an id that can't name a file never has a clip
        return sorted(recs, key=lambda r: r["timestamp"], reverse=True)

    def handle_clips(self) -> None:
        if not self.clips:
            return
        changed = set()
        for serial, trace_id, url in self.clips.process():
            self.tracker.set_field(serial, trace_id, "clip_url", url)
            self.tracker.set_field(serial, trace_id, "clip_src", "cloud")
            changed.add(serial)
        for trace_id, (serial, seconds) in self.clips.saved.items():
            self.tracker.set_field(serial, trace_id, "clip_seconds", seconds)
            changed.add(serial)
        self.clips.saved.clear()
        keep = [r["trace_id"] for r in self.kept_visits()]
        removed = self.clips.prune(keep)
        if removed:
            LOG.info("Removed %d old clip(s); keeping the newest %d per camera, or the last 24 hours if more",
                     removed, self.budget.cap)
            keep_set = set(keep)
            for cam in self.tracker.cameras.values():
                for rec in cam.get("history", []):
                    if rec.get("clip_url") and rec["trace_id"] not in keep_set:
                        rec.pop("clip_url", None)
        if changed:
            now = time.time()
            for serial in changed:
                self.publish_camera_state(serial, now)
        if changed or removed:
            self.publish_clip_storage()

    def repair_clips(self, now: float) -> None:
        """Once an hour: the kept visits of the last two days get whole clips.

        A clip can be short because an older bridge saved the first seconds the cloud offered,
        or because the cloud only had part of the video within the rechecks; and a visit can
        have no file at all after the clip limit was raised. The cloud's links are signed and
        expire, so those visits are listed again for fresh ones, and a clip is only made again
        when the cloud's video is longer than the file.

        With clip_source sd_only the card is the source, so this is only for cameras without one.
        """
        if not self.clips or now < self._next_repair:
            return
        self._next_repair = now + REPAIR_EVERY_S
        recs = [r for r in self.kept_visits(now)
                if now - REPAIR_WINDOW_S <= r["timestamp"] <= now - TRUST_AFTER_S
                and int(r.get("clip_repairs") or 0) < MAX_REPAIRS and not self.clips.busy(r["trace_id"])]
        if not recs:
            return
        sd_only = self.clip_mode() == "sd_only"
        if sd_only:
            no_card = set()
            if not self.sd_polling():
                # Asks the cloud, not the camera. No answer (None) counts as a card, or an outage would
                # have the cloud's clips made again for a camera that has one.
                no_card = {s for s in {r["serial"] for r in recs} if self.api.sd_card(s) is False}
            self.sd_backfill(now, [r for r in recs if r["serial"] not in no_card], {})
            recs = [r for r in recs if r["serial"] in no_card]
            if not recs:
                return
        events = self.api.events(min(r["timestamp"] for r in recs) - 60, now)
        self.tracker.refresh(events)
        fresh = {e.trace_id: e for e in events}
        missing = short = 0
        for rec in recs:
            serial, trace_id = rec["serial"], rec["trace_id"]
            ev = fresh.get(trace_id)
            have = None
            if self.clips.path_for(trace_id).exists():
                have = rec.get("clip_seconds")
                if have is None:
                    have = mp4_seconds(self.clips.path_for(trace_id))
                    if have is None:
                        continue  # not a readable MP4; leave it alone
                    self.tracker.set_field(serial, trace_id, "clip_seconds", have)
                period = ev.period if ev and ev.period else rec.get("period")
                if not period or period <= have + PERIOD_SLACK_S:
                    continue
            if not ev or not ev.video_url:
                continue  # the cloud no longer lists it, so there is nothing to fetch
            if self.clips.remake(serial, trace_id, ev.video_url, ev.period, rec["timestamp"], have):
                self.tracker.set_field(serial, trace_id, "clip_repairs", int(rec.get("clip_repairs") or 0) + 1)
                if have is None:
                    missing += 1
                else:
                    short += 1
        if missing or short:
            LOG.info("Clip repair: making %d missing and %d short clip(s) of the last %d h again",
                     missing, short, REPAIR_WINDOW_S // 3600)
        if not sd_only:
            self.sd_backfill(now, recs, fresh)

    def sd_backfill(self, now: float, recs: list, fresh: dict) -> None:
        """Pull full recordings off the camera's SD card.

        With clip_source cloud_first this backfills only the visits the cloud left incomplete
        (receivedAllSlice false) whose clip is shorter than the cloud's; with sd_only the card is the
        source and every kept visit is fetched once. A longer clip already saved is kept (_save_sd_clips). Each run wakes the battery camera once and
        briefly signs the phone app out (one live session per camera), so wakes are spaced by sd_fetch_hours
        and capped per cycle. At night nothing is fetched (sd_night_pause); the visits wait for the first run of
        the morning. cloud_only never touches the card.
        """
        mode = clip_mode(self.opts)
        if mode == "cloud_only":
            return
        from collections import defaultdict
        want = defaultdict(list)   # serial -> [(trace, ts), ...]
        for rec in recs:
            serial, trace_id = rec["serial"], rec["trace_id"]
            if int(rec.get("sd_tries") or 0) >= SD_MAX_TRIES or self.clips.busy(trace_id):
                continue
            if rec.get("sd_seconds") and self.clips.path_for(trace_id).exists():
                continue  # the card's clip was fetched before and the longer of the two was kept
            if mode == "sd_only":
                if rec.get("clip_src") != "cloud" and self.clips.path_for(trace_id).exists():
                    continue  # already have this visit's clip from the card (a cloud stand-in is replaced)
            else:  # cloud_first: only what the cloud left incomplete and still short
                ev = fresh.get(trace_id)
                if ev is None or ev.received_all_slice:
                    continue  # the cloud has the whole clip (or we can't tell); the cloud path handles it
                have = rec.get("clip_seconds")
                if have is None and self.clips.path_for(trace_id).exists():
                    have = mp4_seconds(self.clips.path_for(trace_id))
                if have is not None and have > (ev.period or 0) + PERIOD_SLACK_S:
                    continue  # our clip is already as long as anything; nothing to gain
            want[serial].append((trace_id, rec["timestamp"]))
        if not want or (self.night and self.night.resting(now)):
            return
        # One camera wake per run; space the wakes out per the user's setting to spare the battery.
        interval = max(1, min(SD_FETCH_HOURS_MAX,
                              int(self.opts.get("sd_fetch_hours", SD_FETCH_HOURS_DEFAULT) or SD_FETCH_HOURS_DEFAULT)))
        if now < self._next_sd_fetch:
            LOG.debug("SD fetch: %d clip(s) waiting for the next window (every %d h)",
                      sum(len(v) for v in want.values()), interval)
            return
        self._next_sd_fetch = now + interval * 3600
        try:
            from sdfetch import fetch_sd_clips
            sd_tuning(getattr(self, "opts", None) or {})
        except Exception as err:
            LOG.warning("SD fetch unavailable (WebRTC deps missing?): %s", err)
            return
        iface = self._lan_ip()
        by_trace = {r["trace_id"]: r for r in recs}
        for serial, visits in want.items():
            # Named birds first, then the newest: with more visits than one wake can carry, the ones
            # worth watching get the card's full clip and the rest keep their cloud clip.
            visits.sort(key=lambda v: (not _named_bird(by_trace.get(v[0], {})), -v[1]))
            batch = visits[:SD_MAX_PER_CYCLE]
            if not self.api.sd_card_present(serial):
                LOG.info("SD backfill: camera %s has no card; leaving %d clip(s) to the cloud", serial, len(batch))
                continue
            LOG.info("SD backfill: fetching %d full clip(s) from camera %s's card", len(batch), serial)
            info: dict = {}
            got = fetch_sd_clips(self.api, serial, batch, iface_ip=iface, log=LOG, info=info)
            Bridge.record_sd_run(self, "backfill", len(batch), len(got), info)
            if info.get("listed"):
                # A try only counts once the camera answered the listing: a session that never came up
                # says nothing about the visits, and must not use up their tries.
                for trace_id, _ in batch:
                    if trace_id not in got:
                        self.tracker.set_field(serial, trace_id, "sd_tries",
                                               int(by_trace.get(trace_id, {}).get("sd_tries") or 0) + 1)
            if Bridge._save_sd_clips(self, serial, got):
                self.publish_clip_storage()

    def record_sd_run(self, kind: str, asked: int, pulled: int, info: dict, now: float | None = None) -> dict:
        """Count one SD card run for the day (counts only: no ids, names or addresses) and publish them."""
        now = time.time() if now is None else now
        if pulled >= asked:
            outcome = "ok"
        elif info.get("error"):
            outcome = info["error"]
        elif info.get("blocked"):
            outcome = "stalled"
        else:
            outcome = "partial" if pulled else "nothing pulled"
        st = getattr(self.tracker, "sd_stats", None)
        if st is None:
            return {}
        day = self.tracker.day_of(now)
        d = st.setdefault("days", {}).setdefault(day, {"runs": 0, "complete": 0, "asked": 0, "pulled": 0,
                                                       "tests": 0, "outcomes": {}})
        d["runs"] += 1
        d["tests"] += kind == "test"
        d["complete"] += outcome == "ok"
        d["asked"] += asked
        d["pulled"] += pulled
        d["outcomes"][outcome] = d["outcomes"].get(outcome, 0) + 1
        for key in ("list_retries", "blocked"):
            if info.get(key):
                d[key] = d.get(key, 0) + int(info[key])
        for old in sorted(st["days"])[:-SD_STATS_DAYS]:
            del st["days"][old]
        st["last"] = {"time": datetime.fromtimestamp(now, self.tz).isoformat(timespec="seconds"), "kind": kind,
                      "asked": asked, "pulled": pulled, "outcome": outcome,
                      "sessions": int(info.get("sessions") or 0)}
        self.tracker.dirty = True
        LOG.info("SD %s: %d of %d clip(s) (%s); today %d of %d from %d run(s)", kind, pulled, asked, outcome,
                 d["pulled"], d["asked"], d["runs"])
        Bridge.publish_sd_stats(self, now)
        return st["last"]

    def publish_sd_stats(self, now: float | None = None) -> None:
        if not getattr(self, "base", None):
            return
        st = self.tracker.sd_stats
        days = st.get("days") or {}
        today = days.get(self.tracker.day_of(time.time() if now is None else now)) or \
            {"runs": 0, "complete": 0, "asked": 0, "pulled": 0, "tests": 0, "outcomes": {}}
        self.pub(f"{self.base}/sd", {**today, "last": st.get("last"),
                                     "days": [{"date": k, **v} for k, v in sorted(days.items())[-SD_STATS_DAYS:]]})

    def _save_sd_clips(self, serial: str, got: dict) -> int:
        """Save clips fetched from the card, unless the clip already there is as long: the longer of the two is kept.
        Returns how many were readable."""
        saved = 0
        for trace_id, data in got.items():
            path = self.clips.path_for(trace_id)
            tmp = path.with_suffix(".sdpart")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(data)
                secs = mp4_seconds(tmp)
                have = mp4_seconds(path) if secs else None     # None when there is no clip yet, or not a readable one
                keep = have is not None and secs <= have + LONGER_BY_S
                if secs and not keep:
                    tmp.replace(path)
            except OSError as err:   # a full disk: skip this clip, keep the rest of the poll going
                LOG.warning("SD backfill: could not save %s: %s", trace_id, err)
                secs = None
            finally:
                tmp.unlink(missing_ok=True)
            if not secs:
                continue
            saved += 1
            self.tracker.set_field(serial, trace_id, "sd_seconds", secs)   # so it isn't fetched again
            if keep:
                LOG.info("SD backfill: %s keeps its %.1f s clip; the card's is %.1f s", trace_id, have, secs)
                self.tracker.set_field(serial, trace_id, "clip_seconds", have)
                self.tracker.set_field(serial, trace_id, "clip_url", self.clips.url_for(trace_id))
                continue
            for jobs in (getattr(self.clips, "pending", None), getattr(self.clips, "rechecks", None)):
                if jobs is not None:
                    jobs.pop(trace_id, None)   # those jobs measured the clip that was just replaced
            self.tracker.set_field(serial, trace_id, "clip_seconds", secs)
            self.tracker.set_field(serial, trace_id, "clip_url", self.clips.url_for(trace_id))
            self.tracker.set_field(serial, trace_id, "clip_src", "sd")
            LOG.info("SD backfill: %s now %.1f s from the card", trace_id, secs)
        return saved

    def _on_sd_test(self, client, userdata, msg) -> None:
        """The "Test SD fetch" button, or a number of clips from an automation."""
        if not self.clips:
            return
        if self.sd_testing:
            LOG.info("An SD test fetch is already running")
            return
        self.sd_testing = True
        count = sd_test_count(msg.payload)
        threading.Thread(target=self.sd_test, args=(count,), daemon=True).start()

    def sd_test(self, count: int) -> dict[str, int] | None:
        """Fetch each camera's newest visits from the card now, even if their clips exist.

        A test of the SD link: it ignores clip_source cloud_first, sd_fetch_hours, the night pause and the retry cap,
        and leaves the regular backfill window alone. cloud_only still never wakes the camera.
        """
        try:
            if clip_mode(self.opts) == "cloud_only":
                LOG.info("SD test: clip_source is cloud_only, so the camera's card is never used")
                return None
            try:
                from sdfetch import fetch_sd_clips
                sd_tuning(getattr(self, "opts", None) or {})
            except Exception as err:
                LOG.warning("SD fetch unavailable (WebRTC deps missing?): %s", err)
                return None
            with self.lock:
                from collections import defaultdict
                want = defaultdict(list)
                for rec in self.tracker.newest(10 ** 6):
                    if not TRACE_RE.fullmatch(str(rec["trace_id"])):
                        continue
                    if len(want[rec["serial"]]) < count and not self.clips.busy(rec["trace_id"]):
                        want[rec["serial"]].append((rec["trace_id"], rec["timestamp"]))
                result = {"cameras": 0, "asked": 0, "saved": 0}
                if not any(want.values()):
                    LOG.info("SD test: no visits on record yet to fetch")
                    return result
                iface = self._lan_ip()
                for serial, batch in want.items():
                    if not batch:
                        continue
                    if not self.api.sd_card_present(serial):
                        LOG.info("SD test: camera %s has no card", serial)
                        continue
                    LOG.info("SD test: fetching the newest %d clip(s) from camera %s's card", len(batch), serial)
                    info: dict = {}
                    got = fetch_sd_clips(self.api, serial, batch, iface_ip=iface, log=LOG, info=info)
                    Bridge.record_sd_run(self, "test", len(batch), len(got), info)
                    saved = Bridge._save_sd_clips(self, serial, got)
                    LOG.info("SD test: camera %s gave %d of %d clip(s)", serial, saved, len(batch))
                    result["cameras"] += 1
                    result["asked"] += len(batch)
                    result["saved"] += saved
                if result["saved"]:
                    self.publish_clip_storage()
                return result
        except Exception:  # a thread of its own: log the bug, keep the bridge going
            LOG.exception("Unexpected error during the SD test fetch")
            return None
        finally:
            self.sd_testing = False

    def sd_polling(self) -> bool:
        return sd_polling(self.opts)

    def clip_mode(self) -> str:
        return clip_mode(self.opts)

    @staticmethod
    def _lan_ip() -> str | None:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))   # no packet sent; just picks the default-route source IP
            return s.getsockname()[0]
        except OSError:
            return None
        finally:
            s.close()

    def clip_audit(self, now: float) -> None:
        """Once per day, after midnight: size the clip limit from the previous complete day(s)."""
        if not self.clips:
            return
        yesterday = datetime.fromtimestamp(now, self.tz).date() - timedelta(days=1)
        last = self.budget.last_audit_day
        first = date.fromisoformat(last) + timedelta(days=1) if last else yesterday
        if first > yesterday:
            return
        days = [(first + timedelta(days=i)).isoformat() for i in range((yesterday - first).days + 1)][-14:]
        free = shutil.disk_usage(self.clips.folder.parent).free if self.clips.folder.parent.exists() else None
        for day in days:
            if self.tracker.day_complete(day):
                self.budget.audit(day, self.tracker.busiest(day), free)   # the limit is per camera
            else:
                self.budget.state["last_audit_day"] = day
                LOG.info("Clip audit %s skipped: the bridge did not see the whole day", day)
        self.tracker.dirty = True
        self.publish_clip_storage()
        if clip_mode(self.opts) != "cloud_only":
            self.publish_sd_stats(now)   # a new day starts at zero

    def _on_refetch_hours(self, client, userdata, msg) -> None:
        hours = hours_from(msg.payload, self.refetch_hours)
        if msg.topic.endswith("/set"):
            self.pub(self.refetch_hours_topic, str(hours))
        self.refetch_hours = hours
        self._refetch_hours_known = True

    def publish_refetch_hours(self) -> None:
        """Give the hours entity a value on first start (later its retained state is read back)."""
        if self.clips and not self._refetch_hours_known:
            self._refetch_hours_known = True
            self.pub(self.refetch_hours_topic, str(self.refetch_hours))

    def _on_refetch(self, client, userdata, msg) -> None:
        """The "Re-fetch clips" button, or a number of hours from an automation."""
        if not self.clips:
            return
        if self.refetching:
            LOG.info("A clip re-fetch is already running")
            return
        self.refetching = True
        hours = hours_from(msg.payload, self.refetch_hours)
        threading.Thread(target=self.refetch_clips, args=(hours,), daemon=True).start()

    def refetch_clips(self, hours: int) -> dict[str, int] | None:
        """Make the saved clips of the last few hours again where the cloud now has more video."""
        try:
            with self.lock:
                now = time.time()
                start = now - hours * 3600
                LOG.info("Re-fetching the clips of the last %d hour(s)", hours)
                try:
                    events = self.api.events(start, now)
                except (VicohomeError, requests.RequestException, ValueError) as err:
                    LOG.warning("Clip re-fetch failed: %s", err)
                    return None
                self.tracker.refresh(events)
                urls = {e.trace_id: e.video_url for e in events}
                visits = [(r["trace_id"], urls.get(r["trace_id"], ""))
                          for r in self.kept_visits(now)
                          if r["timestamp"] >= start]   # card clips too: the cloud's can be longer
                counts = self.clips.refetch(visits)
                serials = {r["trace_id"]: r["serial"] for r in self.kept_visits(now)}
                for trace_id, seconds in self.clips.remade.items():
                    self.tracker.set_field(serials[trace_id], trace_id, "clip_seconds", seconds)
                    self.tracker.set_field(serials[trace_id], trace_id, "clip_src", "cloud")
                self.last_refetch = {"time": datetime.fromtimestamp(now, self.tz).isoformat(timespec="seconds"),
                                     "hours": hours, **counts}
                self.publish_clip_storage()
                return counts
        except Exception:  # a thread of its own: log the bug, keep the bridge going
            LOG.exception("Unexpected error during the clip re-fetch")
            return None
        finally:
            self.refetching = False

    def publish_clip_storage(self) -> None:
        if not self.clips:
            return
        files = list(self.clips.folder.glob("*.mp4")) if self.clips.folder.is_dir() else []
        size = sum(f.stat().st_size for f in files)
        try:
            free = shutil.disk_usage(self.clips.folder.parent).free
        except OSError:
            free = None
        st = self.budget.state
        self.pub(f"{self.base}/clips", {
            "size_mb": round(size / 1024 ** 2, 1), "count": len(files), "limit": self.budget.cap, "keeping": len(self.kept_visits()),
            "minimum": self.budget.minimum, "maximum": self.budget.maximum,
            "full_streak": st.get("full_streak", 0), "light_streak": st.get("light_streak", 0),
            "today_visits": self.tracker.daily.get(self.tracker.day_of(time.time()), 0),
            "free_gb": round(free / 1024 ** 3, 1) if free is not None else None,
            "last_audit": (st.get("audits") or [None])[-1], "audits": (st.get("audits") or [])[-14:],
            "last_refetch": self.last_refetch})

    # ---- images ---------------------------------------------------------
    def _fetch_image(self, rec: dict[str, Any]) -> tuple[bytes, str] | None:
        urls = [rec.get("keyshot_url"), rec.get("image_url")]
        if self.opts["image_source"] == "image":
            urls.reverse()
        for url in urls:
            if url:
                got = self.api.download(url)
                if got:
                    return got
        return None

    def _save_image(self, rec: dict[str, Any], data: bytes, ctype: str) -> str | None:
        if not self.opts["save_images"]:
            return None
        when = datetime.fromtimestamp(rec["timestamp"], self.tz)
        ext = ".png" if ctype == "image/png" else ".jpg"
        cam = slug((self.tracker.cameras.get(rec["serial"]) or {}).get("name") or rec["serial"])
        rel = Path(self.media_folder) / cam / when.strftime("%Y-%m-%d") / \
            f"{when.strftime('%H%M%S')}_{slug(rec['bird'])}{ext}"
        path = MEDIA_ROOT / rel
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        except OSError as err:
            LOG.warning("Could not save image to %s: %s", path, err)
            return None
        return str(rel)

    def handle_image(self, rec: dict[str, Any], publish: bool) -> None:
        got = self._fetch_image(rec)
        if not got:
            return
        data, ctype = got
        rel = self._save_image(rec, data, ctype)
        if rel:
            self.tracker.set_field(rec["serial"], rec["trace_id"], "saved_image", rel)
        if publish:
            self.mqtt.publish(f"{self.base}/{rec['serial']}/image", data, qos=1, retain=True)

    def cleanup_media(self, now: float) -> None:
        days = int(self.opts["retention_days"])
        if not self.opts["save_images"] or days <= 0 or now - self._last_cleanup < 6 * 3600:
            return
        self._last_cleanup = now
        root = MEDIA_ROOT / self.media_folder
        cutoff = datetime.fromtimestamp(now - days * 86400, self.tz).strftime("%Y-%m-%d")
        removed = 0
        for day_dir in root.glob("*/????-??-??"):
            if day_dir.is_dir() and day_dir.name < cutoff:
                for f in day_dir.iterdir():
                    f.unlink(missing_ok=True)
                    removed += 1
                day_dir.rmdir()
        if removed:
            LOG.info("Removed %d saved images older than %d days", removed, days)

    # ---- publishing -----------------------------------------------------
    def publish_telemetry(self, dev: Device) -> None:
        self.pub(f"{self.base}/{dev.serial}/telemetry", {
            "battery": dev.battery, "signal": dev.signal, "online": bool(dev.ip),
            "charging": dev.charging, "ip": dev.ip})

    def publish_camera_state(self, serial: str, now: float) -> None:
        last = self.tracker.last(serial)
        if last:
            # The cloud's links open the picture and the video without a login until they expire, and this
            # message is kept by the broker and in Home Assistant's history: say only whether a video exists.
            shown = {k: v for k, v in last.items() if k not in CLOUD_LINKS}
            shown["has_video"] = bool(last.get("video_url"))
            self.pub(f"{self.base}/{serial}/last", shown)
        today = self.tracker.today(serial, now)
        # Keep attributes small (HA's recorder skips attributes over 16 kB): no cloud URLs here.
        for key, recs in (("recent", self.tracker.recent(serial, RECENT_IN_ATTRIBUTES)),
                          ("late", self.late_visits(serial, now))):
            today[key] = [{k: r.get(k) for k in ("time", "bird", "latin", "confidence", "saved_image", "clip_url",
                                                 "trace_id")} for r in recs]
        self.pub(f"{self.base}/{serial}/today", today)

    def mark_late(self, new: list[Event]) -> None:
        """Have the new visits that the "recent" list has no room for passed on in the "late" list."""
        for serial in {ev.serial for ev in new}:
            shown = {r["trace_id"] for r in self.tracker.recent(serial, RECENT_IN_ATTRIBUTES)}
            for ev in new:
                if ev.serial == serial and ev.trace_id not in shown:
                    self.tracker.set_field(serial, ev.trace_id, "late", True)

    def late_visits(self, serial: str, now: float) -> list[dict[str, Any]]:
        """The visits for the "late" list, oldest first. One that has been in it long enough makes room."""
        out = []
        for rec in reversed(self.tracker.recent(serial, self.tracker.history_size)):
            if not rec.get("late"):
                continue
            trace_id, clip = rec["trace_id"], bool(rec.get("clip_url"))
            since = self._late_shown.setdefault((trace_id, clip), now)
            if now - since >= (LATE_WITH_CLIP_S if clip else LATE_WITHOUT_CLIP_S):
                self.tracker.set_field(serial, trace_id, "late", False)
                self._late_shown.pop((trace_id, True), None)
                self._late_shown.pop((trace_id, False), None)
                continue
            out.append(rec)
            if len(out) == LATE_IN_ATTRIBUTES:
                break
        return out

    def publish_live_event(self, rec: dict[str, Any], motion: bool = True) -> None:
        t = f"{self.base}/{rec['serial']}"
        self.pub(f"{t}/event", {
            "event_type": "bird" if rec["identified"] else "unidentified",
            **{k: rec.get(k) for k in ("bird", "latin", "confidence", "time", "trace_id",
                                        "period", "saved_image")}}, retain=False)
        if motion:
            self.pub(f"{t}/motion", "ON", retain=False)

    def publish_bridge(self, status: str) -> None:
        self.pub(f"{self.base}/bridge", {
            "status": status, "last_error": self.last_error, "version": VERSION,
            "last_ok": datetime.fromtimestamp(self.last_ok, self.tz).isoformat(timespec="seconds")
            if self.last_ok else None,
            "cameras": len(self.discovered),
            **({"accounts": self.api.summary()} if isinstance(self.api, Accounts) else {})})

    # ---- main loop ------------------------------------------------------
    def poll(self) -> None:
        now = time.time()
        devices = self.api.devices()
        for dev in devices:
            self.device_info[dev.serial] = dev
            self.ensure_discovery(dev.serial)
            self.publish_telemetry(dev)
        self.note_missing_cameras({dev.serial for dev in devices})

        if self.sd_polling():
            self.sd_poll(now)
        else:
            self.cloud_visits(now)

        for serial in set(self.tracker.cameras) | set(self.device_info):
            self.ensure_discovery(serial)
            self.publish_camera_state(serial, now)

        self.repair_clips(now)
        self.handle_clips()
        self.clip_audit(now)
        self.tracker.last_poll = now
        self.tracker.prune(now)
        # Only write the state file when something changed (it sits on the HA box's SD card).
        if self.tracker.dirty or now - self._last_save > 3600:
            self.tracker.save()
            self._last_save = now
        self.cleanup_media(now)

    def note_missing_cameras(self, listed: set[str]) -> None:
        """Show a camera that no account lists any more as offline; its retained telemetry would otherwise say
        online for good. A few lists in a row have to miss it, and while an account is failing nothing is
        counted: the camera may be on that one."""
        for serial in listed:
            self.missing.pop(serial, None)
        if getattr(self.api, "problem", None):
            return
        for serial in (set(self.tracker.cameras) | set(self.device_info)) - listed:
            self.missing[serial] = self.missing.get(serial, 0) + 1
            if self.missing[serial] == GONE_AFTER_POLLS:
                LOG.info("Camera %s is no longer on any account; showing it as offline", self._device(serial)["name"])
                self.pub(f"{self.base}/{serial}/telemetry", {
                    "battery": None, "signal": None, "online": False, "charging": None, "ip": None})

    def cloud_visits(self, now: float) -> None:
        """New visits from the cloud's event list (visit_source cloud)."""
        bootstrap = not self.tracker.bootstrapped
        look_back = now >= self._next_look_back
        start = self.tracker.window_start(now, float(self.opts["bootstrap_hours"]),
                                          MAX_WINDOW_S if look_back else OVERLAP_S)
        quiet: set[str] = set()   # history of an account listed for the first time: no events, like the first start
        if isinstance(self.api, Accounts):
            events = self.api.new_events(start, now, float(self.opts["bootstrap_hours"]))
            quiet = self.api.first_listing
        else:
            events = self.api.events(start, now)
        if look_back:
            self._next_look_back = now + LOOK_BACK_EVERY_S
        # An older visit can be one we have under another id.
        events = [e for e in events if e.trace_id in self.tracker.seen
                  or (e.trace_id not in quiet and e.timestamp >= now - OVERLAP_S) or not self._have_visit(e)]
        new: list[Event] = self.tracker.ingest(events)
        if new:
            LOG.info("%d new event(s)%s", len(new), " (initial history load)" if bootstrap else "")
            if not bootstrap:
                self.mark_late([e for e in new if e.trace_id not in quiet])
        # The query window overlaps earlier polls, so recent visits come back with the cloud's
        # newer video length: a clip can grow after the visit is first listed.
        self.tracker.refresh(events)
        self.note_missing_links(events, now)
        if self.clips:
            for ev in events:
                self.clips.update(ev.trace_id, ev.video_url, ev.period)

        newest: dict[str, dict[str, Any]] = {}
        for ev in new:
            self.ensure_discovery(ev.serial)
            rec = next((r for r in self.tracker.recent(ev.serial, self.tracker.history_size)
                        if r["trace_id"] == ev.trace_id), None)
            if rec is None:
                continue   # older than the whole history
            if bootstrap or ev.trace_id in quiet:
                newest[ev.serial] = rec
                self.handle_image(rec, publish=False)
            else:
                old = now - ev.timestamp > OVERLAP_S
                LOG.info("%s: %s%s at %s%s", ev.camera_name, ev.bird,
                         f" ({ev.confidence:.0f}%)" if ev.confidence else "", rec["time"],
                         f" (found {(now - ev.timestamp) // 60:.0f} min after it happened)" if old else "")
                # The snapshot entity shows the newest visit, so a late one's picture is only saved.
                self.handle_image(rec, publish=self.tracker.last(ev.serial)["trace_id"] == ev.trace_id)
                self.publish_live_event(rec, motion=not old)
                if self.clips:   # with sd_only the cloud clip stands in until the card's full clip replaces it
                    self.clips.queue(ev.serial, ev.trace_id, rec.get("video_url", ""),  # made at the end of the poll
                                     rec.get("period"), rec["timestamp"])
        for serial, rec in newest.items():  # show the newest picture once, no event/motion
            if self.tracker.last(serial)["trace_id"] == rec["trace_id"]:
                self.handle_image(rec, publish=True)
        if self.clips:  # cloud clips for recent visits (stand-ins with sd_only)
            for serial in self.tracker.cameras:
                for rec in self.tracker.recent(serial, min(RECENT_IN_ATTRIBUTES, self.budget.cap)):
                    if not rec.get("clip_url"):
                        url = self.clips.queue(serial, rec["trace_id"], rec.get("video_url", ""),
                                               rec.get("period"), rec["timestamp"])
                        if url:
                            self.tracker.set_field(serial, rec["trace_id"], "clip_url", url)

    def _have_visit(self, ev: Event) -> bool:
        """True if the history has this visit under another id: a camera moved to another account may have
        its earlier visits listed again there, and visits read off the SD card have ids of their own."""
        def same(r: dict[str, Any]) -> bool:
            if str(r["trace_id"]).startswith("sd-"):   # the card's recording starts a little before or after
                return r["timestamp"] - 5 <= ev.timestamp <= r["timestamp"] + float(r.get("period") or 20) + 2
            return abs(r["timestamp"] - ev.timestamp) < 2
        return any(r["trace_id"] != ev.trace_id and same(r)
                   for r in (self.tracker.cameras.get(ev.serial) or {}).get("history", []))

    def note_missing_links(self, events: list[Event], now: float) -> None:
        """Log once for each recent visit the cloud still lists without a video link, with the names (never the
        values) of the fields it did send."""
        waiting = {e.trace_id: e for e in events if not e.video_url and NO_LINK_AFTER_S <= now - e.timestamp < OVERLAP_S}
        for trace_id, ev in waiting.items():
            if trace_id not in self._no_link:
                LOG.info("%s: no video link from the cloud %d min after a visit, so no clip (length %s s; fields: %s)",
                         ev.camera_name, (now - ev.timestamp) // 60, ev.period, ", ".join(ev.raw_keys))
        self._no_link = set(waiting)

    def sd_poll(self, now: float) -> None:
        """New visits read off each camera's SD card (visit_source sd_poll).

        Every recording on the card is a motion recording, so each new one is a visit: it gets its clip
        straight from the card and a snapshot taken from that clip. The card knows nothing of species, so
        these visits are "Unidentified". The cloud is still used for the device list and to open the
        session (ticket and signalling), but not for the event list or images.
        """
        minutes = sd_poll_minutes(self.opts)
        if not self._next_sd_poll and self.tracker.last_sd_poll:
            self._next_sd_poll = self.tracker.last_sd_poll + minutes * 60   # a restart doesn't wake the camera early
        if now < self._next_sd_poll or (self.night and self.night.resting(now)):
            return
        self._next_sd_poll = now + minutes * 60
        bootstrap = not self.tracker.last_sd_poll
        if bootstrap:
            start = now - float(self.opts["bootstrap_hours"]) * 3600
            if self.tracker.tracked_since is None:
                self.tracker.tracked_since = start
        else:
            start = self.tracker.last_sd_poll - SD_POLL_OVERLAP_S
        start = max(start, now - (SD_POLL_LOOKBACK_FIRST_S if bootstrap else SD_POLL_LOOKBACK_S))
        try:
            from sdfetch import poll_sd_recordings
            sd_tuning(getattr(self, "opts", None) or {})
        except Exception as err:
            LOG.warning("SD polling unavailable (WebRTC deps missing?): %s", err)
            return
        iface = self._lan_ip()
        # With an account down its cameras may be missing here, so the window stays open for them.
        all_ok = not getattr(self.api, "problem", None)
        for serial in sorted(s for s in self.device_info if self.missing.get(s, 0) < GONE_AFTER_POLLS):
            known = self._sd_known(serial)

            LOG.info("SD poll: reading camera %s's card", self.device_info[serial].name or serial)
            got = poll_sd_recordings(self.api, serial, start, now, known=known, max_fetch=SD_POLL_MAX_FETCH,
                                     iface_ip=iface, log=LOG)
            if got is None:
                all_ok = False
                continue
            self.ingest_sd_recordings(serial, got, now, bootstrap)
        if all_ok:
            # Recordings still being written were skipped; the overlap brings them back next time.
            self.tracker.last_sd_poll = now
            self.tracker.dirty = True

    def _sd_known(self, serial: str):
        """A test for SD recordings this camera's history already has: one read on an earlier poll, or a
        visit the cloud listed before the switch to sd_poll (same matching as the SD backfill)."""
        seen = self.tracker.seen
        cloud = [r["timestamp"] for r in self.tracker.recent(serial, 1000) if not str(r["trace_id"]).startswith("sd-")]

        def known(seg: dict) -> bool:
            ts = float(seg["timestamp"])
            if sd_trace_id(serial, ts) in seen or legacy_sd_trace_id(serial, ts) in seen:
                return True
            end = ts + float(seg.get("period") or 20) + 2
            return any(ts - 5 <= v <= end for v in cloud)
        return known

    def ingest_sd_recordings(self, serial: str, recs: list[dict], now: float, bootstrap: bool) -> int:
        """Turn SD recordings into visits; returns how many were new."""
        dev = self.device_info.get(serial)
        name = (dev.name if dev else "") or (self.tracker.cameras.get(serial) or {}).get("name") or f"Camera {serial}"
        events, data = [], {}
        for r in recs:
            ts = float(r["timestamp"])
            if ts > now - SD_SETTLE_S:
                continue   # may still be recording; the next poll's window covers it
            trace = sd_trace_id(serial, ts)
            events.append(Event(trace_id=trace, serial=serial, camera_name=name, timestamp=ts,
                                bird="Unidentified", latin="", confidence=None,
                                period=float(r["period"]) if r.get("period") else None,
                                image_url="", keyshot_url="", video_url=""))
            if r.get("data"):
                data[trace] = r["data"]
        new = self.tracker.ingest(events)
        if new:
            LOG.info("%d new visit(s) on the SD card%s", len(new), " (initial history load)" if bootstrap else "")
            if not bootstrap:
                self.mark_late(new)
        newest = None
        for ev in new:
            self.ensure_discovery(serial)
            rec = next(r for r in self.tracker.recent(serial, 500) if r["trace_id"] == ev.trace_id)
            newest = rec
            clip = data.get(ev.trace_id)
            frame = self._save_sd_clip(rec, clip) if clip else None
            if bootstrap:
                continue
            LOG.info("%s: visit at %s (from the SD card)", name, rec["time"])
            if frame:
                self.mqtt.publish(f"{self.base}/{serial}/image", frame, qos=1, retain=True)
            self.publish_live_event(rec)
        if bootstrap and newest and newest.get("saved_image"):
            try:
                self.mqtt.publish(f"{self.base}/{serial}/image", (MEDIA_ROOT / newest["saved_image"]).read_bytes(),
                                  qos=1, retain=True)
            except OSError:
                pass
        if data:
            self.publish_clip_storage()
        return len(new)

    def _save_sd_clip(self, rec: dict[str, Any], clip: bytes) -> bytes | None:
        """Keep an SD visit's MP4 (when clips are on) and return a JPEG frame from it for the snapshot."""
        serial, trace_id = rec["serial"], rec["trace_id"]
        folder = self.clips.folder if self.clips else Path("/tmp")
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            LOG.warning("Could not create %s: %s", folder, err)
            return None
        tmp = folder / f"{trace_id}.sdpart"
        frame = None
        try:
            tmp.write_bytes(clip)
            secs = mp4_seconds(tmp)
            if not secs:
                LOG.warning("SD poll: %s is not a readable MP4", trace_id)
                return None
            frame = jpeg_frame(tmp, at_s=min(1.0, secs / 2), ffmpeg=self.clips.ffmpeg if self.clips else "ffmpeg")
            if self.clips:
                path = self.clips.path_for(trace_id)
                tmp.replace(path)
                self.tracker.set_field(serial, trace_id, "clip_seconds", secs)
                self.tracker.set_field(serial, trace_id, "clip_url", self.clips.url_for(trace_id))
                LOG.info("Saved clip %s (%.1f s, from the SD card)", path.name, secs)
        except OSError as err:
            LOG.warning("Could not save the SD clip for %s: %s", trace_id, err)
        finally:
            tmp.unlink(missing_ok=True)
        if frame:
            rel = self._save_image(rec, frame, "image/jpeg")
            if rel:
                self.tracker.set_field(serial, trace_id, "saved_image", rel)
        return frame

    def settle_logins(self) -> None:
        """Take passwords that have worked out of the add-on's settings (see logins.py)."""
        try:
            with self.lock:
                self.logins.settle()
        except Exception as err:   # never worth stopping the bridge for; the message could hold a password
            LOG.error("Unexpected error while saving the passwords: %s", err.__class__.__name__)

    def run(self) -> None:
        interval = max(30, int(self.opts["poll_interval"]))
        LOG.info("Vicohome MQTT bridge %s: polling every %ss, base topic %s", VERSION, interval, self.base)
        if self.sd_polling():
            minutes = sd_poll_minutes(self.opts)
            LOG.info("Visits come from the camera's SD card, read every %d min", minutes)
            if minutes < SD_POLL_WARN_BELOW:
                LOG.warning("SD polling every %d min wakes the camera often and can run a battery camera flat", minutes)
        # Re-publish what we already know so entities come back right away after a restart.
        for serial in self.tracker.cameras:
            self.ensure_discovery(serial)
            self.publish_camera_state(serial, time.time())
        self.publish_clip_storage()
        if self.clips and clip_mode(self.opts) != "cloud_only":
            self.publish_sd_stats()
        failures = 0
        while not self.stop.is_set():
            wait = interval
            try:
                with self.lock:
                    self.poll()
                self.publish_refetch_hours()  # after the first poll: the retained value has arrived by now
                failures = 0
                self.last_ok = time.time()
                problem = getattr(self.api, "problem", None)   # one of several accounts is failing
                self.last_error = str(problem or "")
                self.publish_bridge("ok" if not problem else
                                    "login error" if isinstance(problem, AuthError) else "error")
            except AuthError as err:
                failures += 1
                self.last_error = str(err)
                LOG.error("%s login problem: %s", self.api.provider.capitalize(), err)
                self.publish_bridge("login error")
                wait = max(interval, 900)  # don't hammer the login endpoint
            except (VicohomeError, requests.RequestException, ValueError) as err:
                failures += 1
                self.last_error = str(err)
                LOG.warning("Poll failed (%d in a row): %s", failures, err)
                self.publish_bridge("error")
                wait = min(interval * (2 ** min(failures - 1, 4)), 1800)
            except Exception:  # keep the bridge alive; log the bug
                failures += 1
                LOG.exception("Unexpected error during poll")
                self.last_error = "internal error (see add-on log)"
                self.publish_bridge("error")
            self.settle_logins()
            self.stop.wait(wait)
        LOG.info("Stopping")
        try:
            self.mqtt.publish(self.status_topic, "offline", qos=1, retain=True).wait_for_publish(5)
        except (RuntimeError, ValueError):
            pass
        self.mqtt.loop_stop()
        self.mqtt.disconnect()


def sd_tuning(opts: dict) -> None:
    """Pass the SD link settings to sdfetch (sd_rx_window_kb, sd_chunk_kb, sd_nat_candidate, sd_send_audio,
    sd_delayed_ack)."""
    import sdfetch
    try:
        sdfetch.RX_WINDOW_KB[0] = max(64, min(4096, int(opts.get("sd_rx_window_kb") or 1024)))
    except (TypeError, ValueError):
        sdfetch.RX_WINDOW_KB[0] = 1024
    try:
        chunk = int(opts.get("sd_chunk_kb") or 0)
        sdfetch.CHUNK_KB[0] = max(64, min(4096, chunk)) if chunk > 0 else 0
    except (TypeError, ValueError):
        sdfetch.CHUNK_KB[0] = 0
    sdfetch.NAT_CANDIDATE[0] = bool(opts.get("sd_nat_candidate", True))
    sdfetch.SEND_AUDIO[0] = bool(opts.get("sd_send_audio", True))
    sdfetch.SACK_EVERY[0] = 2 if opts.get("sd_delayed_ack", True) else 1


def main() -> None:
    opts = load_options()
    logging.basicConfig(level=getattr(logging, str(opts["log_level"]).upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S", stream=sys.stdout)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    if not opts["email"] or not (opts["password"] or os.path.exists(LOGINS_FILE)):
        LOG.error("Set 'email' and 'password' in the add-on configuration")
        sys.exit(1)
    bridge = Bridge(opts)
    signal.signal(signal.SIGTERM, lambda *a: bridge.stop.set())
    signal.signal(signal.SIGINT, lambda *a: bridge.stop.set())
    bridge.run()


if __name__ == "__main__":
    main()
