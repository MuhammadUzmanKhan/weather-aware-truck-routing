"""Weather risk classification, implementing the assessment's risk and load rules.

Boundary handling (the spec's ranges share endpoints, e.g. rain "0.10-0.25" and
"0.25-0.50"): a value exactly on a shared boundary goes to the *higher* band,
which is the conservative choice for safety. "No Travel" for rain and snow is
specified as strictly greater than (">1.00", ">3.0"), so 1.00 in/hr rain is
Severe, not No Travel. Wind uses the integer mph bands as half-open ranges,
so 34.9 mph is Moderate and 35.0 mph is High.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Optional, Sequence, Tuple

import numpy as np


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()

    @property
    def key(self) -> str:
        return self.name.lower()


# (threshold, level reached, strict) in ascending order. A band is reached when
# value > threshold, or value >= threshold when not strict.
Band = Tuple[float, RiskLevel, bool]

WIND_BANDS_MPH: Sequence[Band] = (
    (25.0, RiskLevel.MODERATE, False),
    (35.0, RiskLevel.HIGH, False),
    (45.0, RiskLevel.SEVERE, False),
    (55.0, RiskLevel.NO_TRAVEL, False),
)
RAIN_BANDS_IN_HR: Sequence[Band] = (
    (0.10, RiskLevel.MODERATE, False),
    (0.25, RiskLevel.HIGH, False),
    (0.50, RiskLevel.SEVERE, False),
    (1.00, RiskLevel.NO_TRAVEL, True),
)
SNOW_BANDS_IN_HR: Sequence[Band] = (
    (0.5, RiskLevel.MODERATE, False),
    (1.0, RiskLevel.HIGH, False),
    (2.0, RiskLevel.SEVERE, False),
    (3.0, RiskLevel.NO_TRAVEL, True),
)

# Load rules (wind speed band + cargo weight escalate the wind risk).
LOAD_NO_TRAVEL_MIN_WIND_MPH = 45.0
LOAD_NO_TRAVEL_MIN_LBS = 30_000  # strictly greater than
LOAD_SEVERE_MIN_WIND_MPH = 35.0
LOAD_SEVERE_MIN_LBS = 40_000  # strictly greater than


def classify(value: float, bands: Sequence[Band]) -> RiskLevel:
    level = RiskLevel.LOW
    for threshold, band_level, strict in bands:
        if value > threshold or (not strict and value == threshold):
            level = band_level
    return level


def wind_level_with_load(wind_mph: float, load_lbs: float) -> Tuple[RiskLevel, Optional[str]]:
    """Wind risk after applying the load rules. Returns (level, load-rule note)."""
    level = classify(wind_mph, WIND_BANDS_MPH)
    if level == RiskLevel.SEVERE and load_lbs > LOAD_NO_TRAVEL_MIN_LBS:
        return RiskLevel.NO_TRAVEL, f"45-54 mph wind with load > {LOAD_NO_TRAVEL_MIN_LBS:,} lb"
    if level == RiskLevel.HIGH and load_lbs > LOAD_SEVERE_MIN_LBS:
        return RiskLevel.SEVERE, f"35-44 mph wind with load > {LOAD_SEVERE_MIN_LBS:,} lb"
    return level, None


@dataclass(frozen=True)
class Conditions:
    wind_mph: float
    rain_in_hr: float
    snow_in_hr: float
    gust_mph: Optional[float] = None
    temperature_f: Optional[float] = None
    weather_code: Optional[int] = None


@dataclass
class Assessment:
    level: RiskLevel
    wind_level: RiskLevel
    rain_level: RiskLevel
    snow_level: RiskLevel
    drivers: list = field(default_factory=list)  # human readable reasons

    def to_dict(self) -> dict:
        return {
            "level": int(self.level),
            "label": self.level.label,
            "wind": int(self.wind_level),
            "rain": int(self.rain_level),
            "snow": int(self.snow_level),
            "drivers": self.drivers,
        }


def assess(conditions: Conditions, load_lbs: float) -> Assessment:
    wind_level, load_note = wind_level_with_load(conditions.wind_mph, load_lbs)
    rain_level = classify(conditions.rain_in_hr, RAIN_BANDS_IN_HR)
    snow_level = classify(conditions.snow_in_hr, SNOW_BANDS_IN_HR)
    level = max(wind_level, rain_level, snow_level)

    drivers = []
    if level > RiskLevel.LOW:
        if wind_level == level:
            note = f" ({load_note})" if load_note else ""
            drivers.append(f"Wind {conditions.wind_mph:.0f} mph{note}")
        if rain_level == level:
            drivers.append(f"Rain {conditions.rain_in_hr:.2f} in/hr")
        if snow_level == level:
            drivers.append(f"Snow {conditions.snow_in_hr:.2f} in/hr")
    return Assessment(level, wind_level, rain_level, snow_level, drivers)


# Continuous score for the heatmap ------------------------------------------
# Piecewise-linear versions of the bands so the heatmap shows gradients
# instead of hard steps. The first knot is below the Moderate threshold so
# calm weather renders as (almost) transparent.
_WIND_KNOTS = ([15.0, 25.0, 35.0, 45.0, 55.0], [0, 1, 2, 3, 4])
_RAIN_KNOTS = ([0.02, 0.10, 0.25, 0.50, 1.00], [0, 1, 2, 3, 4])
_SNOW_KNOTS = ([0.05, 0.5, 1.0, 2.0, 3.0], [0, 1, 2, 3, 4])


def continuous_score(wind_mph, rain_in_hr, snow_in_hr, load_lbs: float) -> np.ndarray:
    """Vectorised 0..4 risk score; never below the discrete (load-adjusted) level."""
    wind = np.asarray(wind_mph, dtype=float)
    rain = np.asarray(rain_in_hr, dtype=float)
    snow = np.asarray(snow_in_hr, dtype=float)
    score = np.maximum.reduce(
        [
            np.interp(wind, *_WIND_KNOTS),
            np.interp(rain, *_RAIN_KNOTS),
            np.interp(snow, *_SNOW_KNOTS),
        ]
    )
    # Load rules escalate whole bands; apply them as floors.
    if load_lbs > LOAD_NO_TRAVEL_MIN_LBS:
        score = np.where((wind >= LOAD_NO_TRAVEL_MIN_WIND_MPH), 4.0, score)
    if load_lbs > LOAD_SEVERE_MIN_LBS:
        score = np.where((wind >= LOAD_SEVERE_MIN_WIND_MPH), np.maximum(score, 3.0), score)
    return score
