"""Keeps the passwords out of the add-on's settings.

Home Assistant shows add-on settings as plain text in its "Edit in YAML" view and in `ha apps info`. So once a
password from the settings has worked, the bridge saves it in its own /data folder and puts SAVED in its place in
the settings. The user types a password once, as before, and types a new one over it to change it.

The saved copy is not encrypted: the bridge has to log in again by itself, and a key would sit right next to it.

Nothing in here logs a password, an email address or what Supervisor answered.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Any, Callable

import requests

LOG = logging.getLogger("vicohome.logins")

SAVED = "saved by the bridge"   # stands in for a password in the settings
SUPERVISOR = "http://supervisor/addons/self"
RETRY_S = 900   # a password that hasn't worked yet, or settings that Supervisor didn't take


def account_key(login: dict[str, Any]) -> str:
    """Names an account by its login, not its place in the list, without the email itself."""
    email = str(login.get("email") or "").strip().lower()
    return hashlib.sha256(f"{login.get('provider') or 'vicohome'}:{email}".encode()).hexdigest()[:16]


def mqtt_key(opts: dict[str, Any]) -> str:
    login = f"mqtt:{opts.get('mqtt_username') or ''}@{opts.get('mqtt_host') or ''}"
    return hashlib.sha256(login.encode()).hexdigest()[:16]


def write_private(path: str, data: Any) -> None:
    """Replace a JSON file in one step, readable by the add-on only, and on disk before this returns."""
    tmp = f"{path}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


@dataclass
class _Typed:
    """A password that is still in the settings."""
    key: str
    password: str
    works: Callable[[], bool]   # True once it has logged in; may try a login
    retry_at: float = 0.0


class Logins:
    def __init__(self, file: str, options_file: str, clock: Callable[[], float] = time.time) -> None:
        self.file, self.options_file, self.clock = file, options_file, clock
        self.token = os.environ.get("SUPERVISOR_TOKEN") or ""   # without Supervisor the settings are left alone
        self.typed: list[_Typed] = []
        self._clean: dict[str, str] = {}   # key -> a password that is saved and can leave the settings
        self._clean_at = 0.0
        self.saved: dict[str, str] = {}
        try:
            with open(file, encoding="utf-8") as fh:
                data = json.load(fh)
            self.saved = {str(k): v for k, v in data.items() if isinstance(v, str) and v}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as err:
            LOG.error("Could not read the saved passwords: %s", err.__class__.__name__)

    def password(self, key: str, option: Any) -> str:
        """The password to use for a login: the one in the settings, or the saved one if it was moved here."""
        option = str(option or "")
        return self.saved.get(key, "") if option in ("", SAVED) else option

    def watch(self, key: str, option: Any, works: Callable[[], bool]) -> None:
        """Move a password out of the settings once `works` says it is right."""
        option = str(option or "")
        if not self.token or option in ("", SAVED):
            return
        if self.saved.get(key) == option:
            self._clean[key] = option   # saved before, but the settings still have it
        else:
            self.typed.append(_Typed(key, option, works))

    def keep_only(self, keys: set[str]) -> None:
        """Forget the passwords of logins that are no longer in the settings."""
        if set(self.saved) - keys:
            self._store({k: v for k, v in self.saved.items() if k in keys})

    def _store(self, saved: dict[str, str]) -> bool:
        """Save, and read back, before anything leaves the settings."""
        try:
            write_private(self.file, saved)
            with open(self.file, encoding="utf-8") as fh:
                if json.load(fh) != saved:
                    raise ValueError
        except (OSError, ValueError) as err:
            LOG.warning("Could not save the passwords: %s", err.__class__.__name__)
            return False
        self.saved = saved
        return True

    def settle(self) -> None:
        """Called after every poll: save the passwords that have worked, then take them out of the settings."""
        now = self.clock()
        due = [t for t in self.typed if now >= t.retry_at]
        if not due and not (self._clean and now >= self._clean_at):
            return
        self._clean_at = now + RETRY_S
        for item in due:
            item.retry_at = now + RETRY_S
        options = self._settings()
        if options is None:
            return
        if self._has_references(options):
            LOG.info("The settings use secrets.yaml, so the bridge leaves them as they are")
            mine = {t.key for t in self.typed} | set(self._clean)
            self.keep_only(set(self.saved) - mine)
            self.typed.clear()
            self._clean.clear()
            return
        for item in due:
            if item.works() and self._store({**self.saved, item.key: item.password}):
                self.typed.remove(item)
                self._clean[item.key] = item.password
        if self._clean and self._clean_settings(options):
            self._clean_options_file()
            self._clean.clear()

    # ---- the add-on's settings ------------------------------------------
    @staticmethod
    def _has_references(options: dict[str, Any]) -> bool:
        """Any `!secret name`? Supervisor before 2026.09.3 puts the real value in place of every reference when
        settings are saved, so such settings are never written."""
        extra = [a for a in options.get("extra_accounts") or [] if isinstance(a, dict)]
        return any(isinstance(v, str) and v.startswith("!secret ") for part in (options, *extra)
                   for v in part.values())

    def _without_passwords(self, options: dict[str, Any]) -> dict[str, Any]:
        """The settings with SAVED for each password that is saved for that very login. One typed since the start
        is different, so it stays until the restart that puts it to use."""
        def swap(part: dict[str, Any], name: str, key: str) -> dict[str, Any]:
            return {**part, name: SAVED} if key in self._clean and part.get(name) == self._clean[key] else part

        out = swap(options, "password", account_key(options))
        out = swap(out, "mqtt_password", mqtt_key(options))
        if isinstance(out.get("extra_accounts"), list):
            out = {**out, "extra_accounts": [swap(a, "password", account_key(a)) if isinstance(a, dict) else a
                                             for a in out["extra_accounts"]]}
        return out

    def _settings(self) -> dict[str, Any] | None:
        try:
            resp = requests.get(f"{SUPERVISOR}/info", timeout=10, headers={"Authorization": f"Bearer {self.token}"})
            resp.raise_for_status()
            options = resp.json()["data"]["options"]
            if isinstance(options, dict) and options:
                return options
        except (requests.RequestException, ValueError, KeyError, TypeError) as err:
            LOG.warning("Could not read the add-on's settings from Supervisor: %s", err.__class__.__name__)
        return None

    def _clean_settings(self, options: dict[str, Any]) -> bool:
        cleaned = self._without_passwords(options)
        if cleaned == options:
            return True
        try:
            requests.post(f"{SUPERVISOR}/options", json={"options": cleaned}, timeout=10,
                          headers={"Authorization": f"Bearer {self.token}"}).raise_for_status()
        except requests.RequestException as err:
            LOG.warning("Could not take the passwords out of the add-on's settings, will try again: %s",
                        err.__class__.__name__)
            return False
        LOG.info("Passwords are now saved by the bridge and no longer shown in the add-on's settings")
        return True

    def _clean_options_file(self) -> None:
        """Supervisor's copy of the settings for this run. It is written again at the next start."""
        try:
            with open(self.options_file, encoding="utf-8") as fh:
                options = json.load(fh)
            write_private(self.options_file, self._without_passwords(options))
        except (OSError, ValueError, AttributeError) as err:
            LOG.debug("Could not clean the options file: %s", err.__class__.__name__)
