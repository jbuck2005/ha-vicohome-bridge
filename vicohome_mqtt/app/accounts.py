"""Several cloud accounts behind one client, for cameras that live on different accounts.

Accounts offers the calls the bridge uses on a VicohomeClient. Each camera belongs to the first account that
lists it, and calls about a camera go to that account only. An account that fails is left alone for a while and
the others carry on; only when every account fails does a call raise, as a single client would.

Nothing in here logs an email address, a password or a token: accounts are called "account 1" (the main login),
"account 2" and so on, in the order of the add-on's settings.
"""

from __future__ import annotations

import logging
import time
from collections import OrderedDict
from typing import Any, Callable

import requests

from tracker import MAX_WINDOW_S, OVERLAP_S
from vicohome import AuthError, Device, Event, VicohomeClient, VicohomeError

LOG = logging.getLogger("vicohome.accounts")

FAILURES = (VicohomeError, requests.RequestException, ValueError)
LOGIN_RETRY_S = 900      # after a refused login: don't hammer the login endpoint
MAX_RETRY_S = 1800
URLS_KEPT = 4000         # links whose account is remembered


class _Account:
    def __init__(self, number: int, key: str, client: VicohomeClient) -> None:
        self.number, self.name = number, f"account {number}"
        self.key = key                  # where its last event listing is kept in the state file
        self.client = client
        self.serials: set[str] = set()  # cameras of its last device list
        self.error: Exception | None = None
        self.failures = 0
        self.retry_at = 0.0


def _named(acc: _Account, err: Exception) -> VicohomeError:
    return (AuthError if isinstance(err, AuthError) else VicohomeError)(f"{acc.name}: {err}")


class Accounts:
    """`polls` maps an account's key to the end of its last event listing. The caller keeps it across restarts,
    so visits of an account that was down are still found when it comes back. `since` maps it to the start of its
    first listing, kept the same way: a longer look back must not take older visits for new ones."""

    provider = "account"

    def __init__(self, clients: list[tuple[int, str, VicohomeClient]], polls: dict[str, float], interval: float = 60,
                 clock: Callable[[], float] = time.time, since: dict[str, float] | None = None) -> None:
        self.accounts = [_Account(*c) for c in clients]
        self.polls = polls
        self.since = {} if since is None else since
        self.interval = interval
        self.clock = clock
        self.first_listing: set[str] = set()   # trace ids from accounts listed for the first time (last new_events)
        self._urls: OrderedDict[str, _Account] = OrderedDict()

    # ---- account state --------------------------------------------------
    def _each(self, call: Callable[[_Account], Any]) -> list[tuple[_Account, Any]]:
        """Run `call` for every account that isn't being left alone. Raises only if no account worked."""
        out = []
        for acc in self.accounts:
            if acc.error and self.clock() < acc.retry_at:
                continue
            try:
                out.append((acc, call(acc)))
            except FAILURES as err:
                self._failed(acc, err)
        if not out:
            errors = [(a, a.error) for a in self.accounts if a.error]
            # A refused login makes the bridge wait 15 minutes, so an outage on another account goes first.
            acc, err = next(((a, e) for a, e in errors if not isinstance(e, AuthError)), errors[0])
            raise _named(acc, err)
        return out

    def _failed(self, acc: _Account, err: Exception) -> None:
        acc.failures += 1
        wait = LOGIN_RETRY_S if isinstance(err, AuthError) else \
            min(MAX_RETRY_S, self.interval * 2 ** min(acc.failures - 1, 4))
        acc.error, acc.retry_at = err, self.clock() + wait
        LOG.warning("%s failed (%d in a row), next try in %d s: %s", acc.name.capitalize(), acc.failures, wait, err)

    @property
    def problem(self) -> Exception | None:
        """The error of an account that is failing while the bridge carries on, or None."""
        return next((_named(a, a.error) for a in self.accounts if a.error), None)

    def summary(self) -> list[dict[str, Any]]:
        return [{"account": a.number, "status": "ok" if not a.error else
                 "login error" if isinstance(a.error, AuthError) else "error", "cameras": len(a.serials)}
                for a in self.accounts]

    def _owner(self, serial: str) -> _Account | None:
        return next((a for a in self.accounts if serial in a.serials), None)

    # ---- the VicohomeClient calls the bridge uses -----------------------
    def devices(self) -> list[Device]:
        listed = self._each(lambda acc: acc.client.devices())
        for acc, devs in listed:
            acc.serials = {d.serial for d in devs}
            if acc.error:
                LOG.info("%s works again", acc.name.capitalize())
            acc.error, acc.failures = None, 0
        return [d for acc, devs in listed for d in devs if self._owner(d.serial) is acc]

    def _merge(self, listed: list[tuple[_Account, list[Event]]]) -> list[Event]:
        """One list without the second copy of a camera that several accounts see."""
        out: dict[str, Event] = {}
        for acc, events in listed:
            for ev in events:
                if self._owner(ev.serial) in (acc, None) and ev.trace_id not in out:
                    out[ev.trace_id] = ev
                    for url in (ev.image_url, ev.keyshot_url, ev.video_url):
                        if url:
                            self._urls[url] = acc
                            self._urls.move_to_end(url)
        while len(self._urls) > URLS_KEPT:
            self._urls.popitem(last=False)
        return list(out.values())

    def events(self, start: float, end: float) -> list[Event]:
        return self._merge(self._each(lambda acc: acc.client.events(start, end)))

    def new_events(self, start: float, end: float, bootstrap_hours: float) -> list[Event]:
        """The regular poll's listing. `start` suits the accounts that worked last time; one that was down is
        listed from where it stopped, and one never listed before from `bootstrap_hours` ago."""
        def listing(acc: _Account) -> list[Event]:
            last = self.polls.get(acc.key)
            if not last:
                return acc.client.events(end - bootstrap_hours * 3600, end)
            since = min(start, last - OVERLAP_S)
            return acc.client.events(max(since, end - MAX_WINDOW_S, self.since.get(acc.key, 0)), end)

        listed = self._each(listing)
        first = {acc.name for acc, _ in listed if not self.polls.get(acc.key)}
        for acc, _ in listed:
            if not self.polls.get(acc.key):
                self.since[acc.key] = end - bootstrap_hours * 3600
            self.polls[acc.key] = end
        self.first_listing = {ev.trace_id for acc, events in listed if acc.name in first for ev in events}
        return self._merge(listed)

    def sd_card(self, serial: str) -> bool | None:
        acc = self._owner(serial)
        return acc.client.sd_card(serial) if acc else None

    def sd_card_present(self, serial: str) -> bool:
        return self.sd_card(serial) is True

    def webrtc_ticket(self, serial: str) -> dict:
        acc = self._owner(serial)
        if acc is None:
            raise VicohomeError("no account lists this camera at the moment")
        return acc.client.webrtc_ticket(serial)

    def _by_url(self, url: str, method: str) -> Any:
        """Fetch a link with the account that listed it. A link from before a restart is tried with each:
        most are signed and need no login at all."""
        acc = self._urls.get(url)
        for a in [acc] if acc else self.accounts:
            got = getattr(a.client, method)(url)
            if got:
                return got
        return None

    def fetch_text(self, url: str) -> str | None:
        return self._by_url(url, "fetch_text")

    def download(self, url: str) -> tuple[bytes, str] | None:
        return self._by_url(url, "download")
