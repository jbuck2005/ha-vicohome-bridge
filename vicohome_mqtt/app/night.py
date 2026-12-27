"""When the bridge leaves a camera alone for the night.

A feeder camera has little to show after dark, and waking it for its SD card costs battery. The pause runs from
30 minutes after sunset to 30 minutes before sunrise, worked out here for the location in the settings or, without
one, for the main city of the time zone, from the time zone tables the bridge already has. Home Assistant knows the
home's own sunset, but reading it takes a permission that opens all of its API, which is far too much for this. The
location is never logged, published or sent anywhere.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from importlib.resources import files
from math import asin, atan2, cos, degrees, radians, sin
from typing import Any
from zoneinfo import ZoneInfo

LOG = logging.getLogger("vicohome.night")

MARGIN_S = 30 * 60     # the pause starts this long after sunset and ends this long before sunrise
DAY_S = 24 * 3600
HORIZON = -0.833       # the sun's height at sunrise and sunset, in degrees
MAX_CLOCK_OFF_H = 4    # clocks differ from the sun by up to about 3 hours (western China); more is a wrong longitude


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


def location(latitude: Any, longitude: Any, tz: ZoneInfo, city: tuple[float, float] | None,
             now: float) -> tuple[float, float] | None:
    """The location from the settings, or None if it is empty or can't be right. The usual slip is a missing minus
    sign, which would put the night in the middle of the day or summer in winter. The log never says the values."""
    if latitude in (None, "") and longitude in (None, ""):
        return None
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError):
        LOG.warning("The night pause needs both latitude and longitude; ignoring the one that is set")
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        LOG.warning("The latitude or longitude is out of range; ignoring the location")
        return None
    if city:   # without a city the clock says nothing about the place
        clock = datetime.fromtimestamp(now, tz).utcoffset().total_seconds() / 3600
        if abs((clock - lon / 15 + 12) % 24 - 12) > MAX_CLOCK_OFF_H:
            LOG.warning("The longitude doesn't fit the time zone; ignoring the location. West of Greenwich, such as "
                        "in the Americas, it needs a minus sign")
            return None
        if lat * city[0] < 0 and min(abs(lat), abs(city[0])) > 15:
            LOG.warning("The latitude doesn't fit the time zone; ignoring the location. South of the equator it needs "
                        "a minus sign, north of it none")
            return None
    return lat, lon


class Night:
    def __init__(self, tz: ZoneInfo, latitude: Any = None, longitude: Any = None) -> None:
        city = zone_place(str(tz.key or ""))
        own = location(latitude, longitude, tz, city, time.time())
        self.place = own or city
        self._resting = False
        if own:
            LOG.info("The night pause goes by sunset and sunrise at the location in the settings")
        elif city:
            LOG.info("The night pause goes by sunset and sunrise in the time zone's main city")
        else:
            LOG.info("The time zone names no city and no location is set, so the bridge can't tell when it is night at "
                     "the camera; SD card fetches run around the clock")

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
