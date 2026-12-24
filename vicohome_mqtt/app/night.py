"""When the bridge leaves a camera alone for the night.

A feeder camera has little to show after dark, and waking it for its SD card costs battery. It is night when
the clock is between 8 PM and 6:30 AM and it is also dark, so a long summer evening is never cut short. How dark
it is comes from the main city of the time zone, out of the time zone tables the bridge already has: no location
is asked for, looked up or sent anywhere.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, time as clock
from importlib.resources import files
from math import asin, atan2, cos, degrees, radians, sin
from zoneinfo import ZoneInfo

LOG = logging.getLogger("vicohome.night")

NIGHT_FROM, NIGHT_TO = clock(20, 0), clock(6, 30)
DARK_BELOW = -6.0   # degrees: civil dusk and dawn, about half an hour after sunset and before sunrise
# With one of these the real local time isn't known, so there is no telling when night is.
NO_PLACE = {"UTC", "UCT", "GMT", "Zulu", "Universal", "Greenwich"}


def _degrees(text: str) -> float:
    """+4339, -07923 or +404251 (degrees, minutes and maybe seconds) as degrees."""
    digits = text[1:]
    whole = len(digits) - (2 if len(digits) <= 5 else 4)
    value = int(digits[:whole]) + int(digits[whole:whole + 2]) / 60 + int(digits[whole + 2:] or 0) / 3600
    return -value if text[0] == "-" else value


def zone_place(zone: str) -> tuple[float, float] | None:
    """Latitude and longitude of a time zone's main city, or None if the tables don't have it."""
    try:
        tables = files("tzdata") / "zoneinfo"
        rows = [line.split("\t") for line in (tables / "zone.tab").read_text(encoding="utf-8").splitlines()
                if line and not line.startswith("#")]
        links = {new: old for kind, old, new in
                 (line.split() for line in (tables / "tzdata.zi").read_text(encoding="utf-8").splitlines()
                  if line.startswith("L "))}
        places = {row[2]: row[1] for row in rows}
        while zone not in places and zone in links:   # an older name, such as US/Eastern
            zone = links[zone]
        lat, lon = re.fullmatch(r"([+-]\d+)([+-]\d+)", places[zone]).groups()
        return _degrees(lat), _degrees(lon)
    except (ImportError, OSError, ValueError, KeyError, AttributeError):
        return None


def sun_height(ts: float, lat: float, lon: float) -> float:
    """The sun's height above the horizon in degrees (the Astronomical Almanac's short formula, good to a
    fraction of a degree)."""
    d = ts / 86400 - 10957.5   # days since noon UTC on 1 January 2000
    anomaly = radians(357.529 + 0.98560028 * d)
    ecliptic = radians(280.459 + 0.98564736 * d + 1.915 * sin(anomaly) + 0.020 * sin(2 * anomaly))
    tilt = radians(23.439 - 0.00000036 * d)
    ascension = atan2(cos(tilt) * sin(ecliptic), cos(ecliptic))
    declination = asin(sin(tilt) * sin(ecliptic))
    hour_angle = radians((18.697374558 + 24.06570982441908 * d) * 15 + lon) - ascension
    return degrees(asin(sin(radians(lat)) * sin(declination)
                        + cos(radians(lat)) * cos(declination) * cos(hour_angle)))


class Night:
    def __init__(self, tz: ZoneInfo) -> None:
        self.tz = tz
        zone = str(tz.key or "")
        self.known = zone.removeprefix("Etc/") not in NO_PLACE
        self.place = zone_place(zone) if self.known else None
        self._resting = False
        if not self.known:
            LOG.info("The time zone is %s, so the bridge can't tell when it is night at the camera; "
                     "SD card fetches run around the clock", zone)

    def at(self, ts: float) -> bool:
        now = datetime.fromtimestamp(ts, self.tz).time()
        if not self.known or NIGHT_TO <= now < NIGHT_FROM:
            return False
        return self.place is None or sun_height(ts, *self.place) < DARK_BELOW

    def resting(self, ts: float) -> bool:
        """True while the camera is to be left alone; logged once a night, when something first has to wait."""
        night = self.at(ts)
        if night and not self._resting:
            LOG.info("It is night: the camera's SD card waits until morning (sd_night_pause)")
        self._resting = night
        return night
