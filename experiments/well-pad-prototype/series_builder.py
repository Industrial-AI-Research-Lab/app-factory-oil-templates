from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from formula import (
    BACKPRESSURE_ONSET,
    BACKPRESSURE_WELLS,
    DOWNTIME_START,
    DOWNTIME_STOP,
    DOWNTIME_WELL,
    ESP_ONSET,
    ESP_WELL,
    FLOWMETER_ONSET,
    FLOWMETER_WELL,
    NOMINAL_BUFFER,
    NOMINAL_CURRENT,
    NOMINAL_FREQUENCY,
    NOMINAL_INTAKE,
    NOMINAL_LINE,
    NOMINAL_WATER_CUT,
    SAMPLE_SERIES_WELLS,
    backpressure_pressures,
    esp_wear,
    expected_liquid_rate,
    format_decimal,
    measurement_noise,
    quantize,
)


def parse_ts(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def format_ts(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hour_index(ts: datetime, onset: str) -> int:
    return int((ts - parse_ts(onset)).total_seconds() // 3600)


def background_point(well_id: str, ts: str) -> dict[str, str]:
    return {
        "well_id": well_id,
        "ts": ts,
        "esp_frequency_hz": format_decimal(NOMINAL_FREQUENCY),
        "esp_current_a": format_decimal(NOMINAL_CURRENT),
        "intake_pressure_bar": format_decimal(NOMINAL_INTAKE),
        "buffer_pressure_bar": format_decimal(NOMINAL_BUFFER),
        "line_pressure_bar": format_decimal(NOMINAL_LINE),
        "liquid_rate_m3_h": format_decimal(
            expected_liquid_rate(
                NOMINAL_FREQUENCY,
                NOMINAL_INTAKE,
                NOMINAL_LINE,
                True,
            )
        ),
        "water_cut": format_decimal(NOMINAL_WATER_CUT),
        "running": "true",
    }


def series_row(well_id: str, ts: datetime, seed: int) -> dict[str, str]:
    stamp = format_ts(ts)
    row = background_point(well_id, stamp)
    if well_id == ESP_WELL:
        wear = esp_wear(hour_index(ts, ESP_ONSET))
        if wear > 0:
            liquid = quantize(
                expected_liquid_rate(
                    NOMINAL_FREQUENCY,
                    NOMINAL_INTAKE,
                    NOMINAL_LINE,
                    True,
                )
                * (Decimal("1") - wear)
            )
            current = quantize(
                NOMINAL_CURRENT + Decimal("8") * wear / Decimal("0.30")
            )
            row["esp_current_a"] = format_decimal(current)
            row["liquid_rate_m3_h"] = format_decimal(liquid)
    elif well_id in BACKPRESSURE_WELLS:
        index = hour_index(ts, BACKPRESSURE_ONSET)
        if index >= 0:
            line, buffer = backpressure_pressures(index)
            liquid = expected_liquid_rate(
                NOMINAL_FREQUENCY,
                NOMINAL_INTAKE,
                line,
                True,
            )
            row["line_pressure_bar"] = format_decimal(line)
            row["buffer_pressure_bar"] = format_decimal(buffer)
            row["liquid_rate_m3_h"] = format_decimal(liquid)
    elif well_id == FLOWMETER_WELL and stamp >= FLOWMETER_ONSET:
        nominal = expected_liquid_rate(
            NOMINAL_FREQUENCY,
            NOMINAL_INTAKE,
            NOMINAL_LINE,
            True,
        )
        row["liquid_rate_m3_h"] = format_decimal(
            quantize(nominal * Decimal("0.5"))
        )
    elif well_id == DOWNTIME_WELL and DOWNTIME_STOP <= stamp < DOWNTIME_START:
        row["running"] = "false"
        row["esp_frequency_hz"] = "0"
        row["esp_current_a"] = "0"
        row["liquid_rate_m3_h"] = "0"
    if row["running"] == "true":
        liquid = Decimal(row["liquid_rate_m3_h"])
        row["liquid_rate_m3_h"] = format_decimal(
            quantize(liquid + measurement_noise(seed, well_id, stamp))
        )
    return row


def series_between(first: str, last: str, seed: int) -> list[dict[str, str]]:
    ts = parse_ts(first)
    final = parse_ts(last)
    rows = []
    while ts <= final:
        for well_id in SAMPLE_SERIES_WELLS:
            rows.append(series_row(well_id, ts, seed))
        ts += timedelta(hours=1)
    return rows
