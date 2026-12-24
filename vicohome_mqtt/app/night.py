"""When the bridge leaves a camera alone for the night.

A feeder camera has little to show after dark, and waking it for its SD card costs battery. The pause runs from
30 minutes after sunset to 30 minutes before sunrise, worked out for the main city of the time zone from the time
zone tables the bridge already has. Home Assistant knows the home's own sunset, but reading it takes a permission
that opens all of its API, which is far too much for this. No location is asked for, looked up or sent anywhere.
"""

from __future__ import annotations

import logging
import re
from importlib.resources import files
from math import asin, atan2, cos, degrees, radians, sin
from zoneinfo import ZoneInfo

LOG = logging.getLogger("vicohome.night")

MARGIN_S = 30 * 60     # the pause starts this long after sunset and ends this long before sunrise
DAY_S = 24 * 3600
HORIZON = -0.833       # the sun's height at sunrise and sunset, in degrees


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


def zone_night(ts: float, lat: float, lon: float) -> bool:
    """True from 30 minutes after sunset to 30 minutes before sunrise at a place. Where the sun doesn't rise all
    day there is no night to wait out."""
    if any(sun_height(ts + d, lat, lon) >= HORIZON for d in (-MARGIN_S, 0, MARGIN_S)):
        return False
    return any(sun_height(ts + d, lat, lon) >= HORIZON for d in range(-DAY_S // 2, DAY_S // 2, 600))


class Night:
    def __init__(self, tz: ZoneInfo) -> None:
        self.place = zone_place(str(tz.key or ""))
        self._resting = False
        if not self.place:
            LOG.info("The time zone names no city, so the bridge can't tell when it is night at the camera; SD card "
                     "fetches run around the clock")

    def at(self, ts: float) -> bool:
        """True from 30 minutes after sunset to 30 minutes before sunrise."""
        return self.place is not None and zone_night(ts, *self.place)

    def resting(self, ts: float) -> bool:
        """True while the camera is to be left alone; logged once a night, when something first has to wait."""
        night = self.at(ts)
        if night and not self._resting:
            LOG.info("It is night: the camera's SD card waits until morning (sd_night_pause)")
        self._resting = night
        return night
