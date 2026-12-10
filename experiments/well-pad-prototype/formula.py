"""Ground-truth formulas used by the synthetic-data generator."""

from __future__ import annotations

import hashlib
from decimal import Decimal, ROUND_HALF_UP

FOUR = Decimal("0.0001")

PRODUCTIVITY = Decimal("0.001")
NOMINAL_FREQUENCY = Decimal("50")
NOMINAL_CURRENT = Decimal("30")
NOMINAL_INTAKE = Decimal("80")
NOMINAL_BUFFER = Decimal("15")
NOMINAL_LINE = Decimal("12")
NOMINAL_WATER_CUT = Decimal("0.2")
MEASUREMENT_NOISE_STEP = Decimal("0.001")
MEASUREMENT_NOISE_STEPS = 15
CANONICAL_SEED = 7

AS_OF = "2026-03-31T23:00:00Z"
SAMPLE_START = "2026-03-28T00:00:00Z"
DATASET_START = "2026-01-01T00:00:00Z"

ESP_WELL = "124"
ESP_ONSET = "2026-03-29T00:00:00Z"
BACKPRESSURE_WELLS = ("121", "122", "123")
BACKPRESSURE_ONSET = "2026-03-30T00:00:00Z"
FLOWMETER_WELL = "126"
FLOWMETER_ONSET = "2026-03-30T12:00:00Z"
DOWNTIME_WELL = "127"
DOWNTIME_STOP = "2026-03-31T00:00:00Z"
DOWNTIME_START = "2026-03-31T12:00:00Z"

MANIFOLD_A = ("121", "122", "123")
MANIFOLD_B = ("124", "125", "126", "127", "128")
SAMPLE_SERIES_WELLS = (*MANIFOLD_A, *MANIFOLD_B)


def quantize(value: Decimal) -> Decimal:
    return value.quantize(FOUR, rounding=ROUND_HALF_UP)


def format_decimal(value: Decimal) -> str:
    text = format(quantize(value), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def measurement_noise(seed: int, well_id: str, ts: str) -> Decimal:
    payload = f"{seed}\0{well_id}\0{ts}".encode("ascii")
    sample = int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")
    step = sample % (2 * MEASUREMENT_NOISE_STEPS + 1) - MEASUREMENT_NOISE_STEPS
    return MEASUREMENT_NOISE_STEP * step


def expected_liquid_rate(
    frequency: Decimal | None,
    intake: Decimal | None,
    line: Decimal | None,
    running: bool | None,
) -> Decimal | None:
    """A stopped well has expected rate 0. A missing input, other than that
    stopped case, has no expected rate.
    """
    if running is False:
        return Decimal("0")
    if frequency is None or intake is None or line is None or running is None:
        return None
    drawdown = intake - line
    if drawdown <= 0:
        return Decimal("0")
    return quantize(PRODUCTIVITY * frequency * drawdown)


def oil_rate(liquid: Decimal | None, water_cut: Decimal | None) -> Decimal | None:
    if liquid is None or water_cut is None:
        return None
    return quantize(liquid * (Decimal("1") - water_cut))


def actual_oil(
    liquid: Decimal | None,
    water_cut: Decimal | None,
    running: bool | None,
) -> Decimal | None:
    """Empty liquid, water cut, or running: the hour is not summed.

    A stopped well with a filled measurement has oil 0.
    """
    if running is None or liquid is None or water_cut is None:
        return None
    if running is False:
        return Decimal("0")
    return oil_rate(liquid, water_cut)


def nominal_liquid() -> Decimal:
    return expected_liquid_rate(NOMINAL_FREQUENCY, NOMINAL_INTAKE, NOMINAL_LINE, True)


def nominal_oil() -> Decimal:
    return oil_rate(nominal_liquid(), NOMINAL_WATER_CUT)


def esp_wear(hour_index: int) -> Decimal:
    """Fraction by which measured liquid falls below the formula rate.

    Hour 0 of the scenario is already 2% low. The loss reaches 30% at hour 47
    and then holds. Index is hours since ESP_ONSET; negative means background.
    """
    if hour_index < 0:
        return Decimal("0")
    if hour_index >= 47:
        return Decimal("0.30")
    return Decimal("0.02") + Decimal("0.28") * Decimal(hour_index) / Decimal(47)


def backpressure_line_delta(hour_index: int) -> Decimal:
    """Added line and buffer pressure, bar, before rounding to 4 places.

    Hour 0 of the scenario is already +1 bar. The rise reaches +8 bar at hour 47
    and then holds. Index is hours since BACKPRESSURE_ONSET; negative means background.
    """
    if hour_index < 0:
        return Decimal("0")
    if hour_index >= 47:
        return Decimal("8")
    return Decimal("1") + Decimal("7") * Decimal(hour_index) / Decimal(47)


def backpressure_pressures(hour_index: int) -> tuple[Decimal, Decimal]:
    """Line and buffer pressure after rounding half up to 4 decimal places.

    Liquid rate is computed from this rounded line pressure, not from the exact delta.
    """
    delta = backpressure_line_delta(hour_index)
    return (
        quantize(NOMINAL_LINE + delta),
        quantize(NOMINAL_BUFFER + delta),
    )
