"""Phoenix 2 grade, plate, Pumbility, Co-op and skill rating formulas."""

from __future__ import annotations

import math
from functools import lru_cache


GRADE_BANDS: tuple[tuple[int, str, int], ...] = (
    (995_000, "SSS+", 0),
    (990_000, "SSS", 1),
    (985_000, "SS+", 2),
    (980_000, "SS", 3),
    (975_000, "S+", 4),
    (970_000, "S", 5),
    (960_000, "AAA+", 7),
    (950_000, "AAA", 9),
    (940_000, "AA+", 11),
    (920_000, "AA", 14),
    (900_000, "A+", 17),
    (800_000, "A", 22),
    (700_000, "B", 30),
    (600_000, "C", 40),
    (500_000, "D", 50),
    (0, "F", 60),
)
SINGLE_GRADE_PENALTY_UNITS = {grade: units for _, grade, units in GRADE_BANDS}
DOUBLE_GRADE_PENALTY_UNITS = {
    **SINGLE_GRADE_PENALTY_UNITS,
    "AA": 13,
    "A+": 15,
    "A": 20,
    "B": 25,
    "C": 30,
    "D": 40,
    "F": 50,
}
GRADE_PENALTY_UNITS_BY_TYPE = {
    "Single": SINGLE_GRADE_PENALTY_UNITS,
    "Double": DOUBLE_GRADE_PENALTY_UNITS,
}

SINGLE_PLATE_BONUS_UNITS: dict[str, float] = {
    "Rough Game": 0,
    "Fair Game": 1,
    "Talented Game": 2,
    "Marvelous Game": 3,
    "Superb Game": 4,
    "Extreme Game": 7,
    "Ultimate Game": 8.5,
    "Perfect Game": 10,
}
DOUBLE_PLATE_BONUS_UNITS: dict[str, float] = {
    **SINGLE_PLATE_BONUS_UNITS,
    "Extreme Game": 6,
    "Ultimate Game": 8,
}
PLATE_BONUS_UNITS_BY_TYPE = {
    "Single": SINGLE_PLATE_BONUS_UNITS,
    "Double": DOUBLE_PLATE_BONUS_UNITS,
}
COOP_BASE_RATING = 120.0
PLATE_CODES = {
    "Rough Game": "RG",
    "Fair Game": "FG",
    "Talented Game": "TG",
    "Marvelous Game": "MG",
    "Superb Game": "SG",
    "Extreme Game": "EG",
    "Ultimate Game": "UG",
    "Perfect Game": "PG",
}
PLATE_ALIASES = {
    **{name.casefold(): name for name in SINGLE_PLATE_BONUS_UNITS},
    **{code.casefold(): name for name, code in PLATE_CODES.items()},
}
PLATES = tuple(SINGLE_PLATE_BONUS_UNITS)
SKILL_RATING_REFERENCE_GRADE = "S"
SKILL_RATING_REFERENCE_PLATE = "Fair Game"
SKILL_RATING_REFERENCE_MULTIPLIER = (
    750
    - 5 * SINGLE_GRADE_PENALTY_UNITS[SKILL_RATING_REFERENCE_GRADE]
    + SINGLE_PLATE_BONUS_UNITS[SKILL_RATING_REFERENCE_PLATE]
) / 750

def grade_for_score(score: object) -> str | None:
    """Return the Phoenix 2 letter grade for a finite raw score."""
    if isinstance(score, bool):
        return None
    try:
        value = int(float(score))  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    if value < 0:
        return None
    value = min(value, 1_000_000)
    return next(grade for threshold, grade, _ in GRADE_BANDS if value >= threshold)


def normalize_plate(value: object) -> str | None:
    if value is None:
        return None
    return PLATE_ALIASES.get(str(value).strip().casefold())


@lru_cache(maxsize=None)
def phoenix2_pumbility(
    chart_type: str,
    level: int,
    grade: str,
    plate: str,
) -> float:
    """Calculate projected Phoenix 2 chart Pumbility, truncated to two decimals."""
    if chart_type not in {"Single", "Double"}:
        raise ValueError(f"Unsupported chart type: {chart_type!r}")
    grade_penalties = GRADE_PENALTY_UNITS_BY_TYPE[chart_type]
    plate_bonuses = PLATE_BONUS_UNITS_BY_TYPE[chart_type]
    normalized_grade = str(grade).strip().upper()
    if normalized_grade not in grade_penalties:
        raise ValueError(f"Unsupported Phoenix 2 grade: {grade!r}")
    normalized_plate = normalize_plate(plate)
    if normalized_plate is None:
        raise ValueError(f"Unsupported Phoenix 2 plate: {plate!r}")
    effective_level = int(level) - (1 if chart_type == "Double" else 0)
    base = (
        7.5 * (effective_level + 27)
        if effective_level <= 23
        else 375.0 + 15.0 * (effective_level - 23)
    )
    multiplier = (
        750
        - 5 * grade_penalties[normalized_grade]
        + plate_bonuses[normalized_plate]
    ) / 750
    raw = max(0.0, base * multiplier)
    return math.floor((raw + 1e-9) * 100) / 100


@lru_cache(maxsize=None)
def phoenix2_coop_rating(grade: str, plate: str) -> float:
    """Calculate one Phoenix 2 Co-op chart rating to two decimal places."""
    normalized_grade = str(grade).strip().upper()
    if normalized_grade not in DOUBLE_GRADE_PENALTY_UNITS:
        raise ValueError(f"Unsupported Phoenix 2 grade: {grade!r}")
    normalized_plate = normalize_plate(plate)
    if normalized_plate is None:
        raise ValueError(f"Unsupported Phoenix 2 plate: {plate!r}")
    raw = (
        COOP_BASE_RATING
        - 0.8 * DOUBLE_GRADE_PENALTY_UNITS[normalized_grade]
        + 0.16 * DOUBLE_PLATE_BONUS_UNITS[normalized_plate]
    )
    return math.floor((raw + 1e-9) * 100) / 100


def skill_rating_for_pumbility(chart_type: str, pumbility: object) -> float:
    """Invert average Pumbility to the continuous level earning S with FG."""
    if chart_type not in {"Single", "Double"}:
        raise ValueError(f"Unsupported chart type: {chart_type!r}")
    if isinstance(pumbility, bool):
        raise ValueError("Pumbility must be a finite non-negative number.")
    try:
        value = float(pumbility)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Pumbility must be a finite non-negative number.") from exc
    if not math.isfinite(value) or value < 0:
        raise ValueError("Pumbility must be a finite non-negative number.")

    base = value / SKILL_RATING_REFERENCE_MULTIPLIER
    effective_level = (
        base / 7.5 - 27.0
        if base <= 375.0
        else 23.0 + (base - 375.0) / 15.0
    )
    return effective_level + (1.0 if chart_type == "Double" else 0.0)
