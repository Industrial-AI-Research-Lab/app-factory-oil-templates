from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from well_pad_monitoring_mcp.contract import envelope
from well_pad_monitoring_mcp.dataset import (
    WellPadDataset,
    format_timestamp,
    parse_timestamp,
)
from well_pad_monitoring_mcp.expected_rate import calculate_expected_rate
from well_pad_monitoring_mcp.operating_model import (
    OperatingModelFit,
    fit_operating_model,
)
from well_pad_monitoring_mcp.shortfall import (
    SHORTFALL_METHOD,
    decompose_well,
    empty_summary,
    summarize,
)
from well_pad_monitoring_mcp.trend import (
    TREND_METHOD,
    detect_trend_change as detect_trend,
)


def _interval(start: str, end: str) -> tuple[datetime, datetime] | None:
    try:
        parsed_start = parse_timestamp(start)
        parsed_end = parse_timestamp(end)
    except (TypeError, ValueError):
        return None
    if parsed_end < parsed_start:
        return None
    return parsed_start, parsed_end


class WellPadCalculations:
    def __init__(self, dataset: WellPadDataset) -> None:
        self.dataset = dataset
        self.wells = {row["well_id"]: row for row in dataset.wells}

    def detect_trend_change(
        self,
        well_id: str,
        signal: str,
        start: str,
        end: str,
    ) -> dict[str, Any]:
        if signal != "oil_rate":
            return envelope(status="error", reason="unsupported_signal")
        interval = _interval(start, end)
        if interval is None:
            return envelope(status="error", reason="invalid_interval")
        if well_id not in self.dataset.well_ids:
            return envelope(status="error", reason="unknown_well")
        parsed_start, parsed_end = interval
        history = self.dataset.series_by_well[well_id]
        if not history:
            return envelope(status="empty", reason="no_rows", data={})
        available_start = history[0]["_timestamp"]
        available_end = history[-1]["_timestamp"]
        if parsed_start < available_start or parsed_end > available_end:
            return envelope(
                status="empty",
                reason="insufficient_history",
                data={
                    "method": TREND_METHOD,
                    "inputs": {
                        "well_id": well_id,
                        "signal": signal,
                        "start": start,
                        "end": end,
                        "available_start": format_timestamp(available_start),
                        "available_end": format_timestamp(available_end),
                        "available_hours": len(history),
                    },
                },
            )
        rows = [
            row
            for row in history
            if parsed_start <= row["_timestamp"] <= parsed_end
        ]
        if not rows:
            return envelope(status="empty", reason="no_rows", data={})
        return detect_trend(
            rows,
            self.wells[well_id],
            well_id=well_id,
            signal=signal,
            start=start,
            end=end,
        )

    def _target_wells(
        self, well_id: str | None, pad_id: str | None
    ) -> tuple[set[str] | None, dict[str, Any] | None]:
        if well_id is not None and pad_id is not None:
            return None, envelope(status="error", reason="ambiguous_target")
        if well_id is None and pad_id is None:
            return None, envelope(status="error", reason="missing_target")
        if well_id is not None:
            if well_id not in self.dataset.well_ids:
                return None, envelope(status="error", reason="unknown_well")
            return {well_id}, None
        assert pad_id is not None
        if pad_id not in self.dataset.pad_ids:
            return None, envelope(status="error", reason="unknown_pad")
        return self.dataset.well_ids_for_pad(pad_id), None

    def expected_liquid_rate(
        self,
        ts: str,
        *,
        well_id: str | None = None,
        pad_id: str | None = None,
    ) -> dict[str, Any]:
        return calculate_expected_rate(
            self.dataset,
            self.wells,
            ts,
            well_id=well_id,
            pad_id=pad_id,
        )

    def decompose_shortfall(
        self,
        start: str,
        end: str,
        *,
        well_id: str | None = None,
        pad_id: str | None = None,
    ) -> dict[str, Any]:
        interval = _interval(start, end)
        if interval is None:
            return envelope(status="error", reason="invalid_interval")
        target_wells, target_error = self._target_wells(well_id, pad_id)
        if target_error is not None:
            return target_error
        assert target_wells is not None
        parsed_start, parsed_end = interval
        inputs = {
            "start": start,
            "end": end,
            **({"well_id": well_id} if well_id is not None else {"pad_id": pad_id}),
        }
        histories = [
            self.dataset.series_by_well[target_well]
            for target_well in target_wells
            if self.dataset.series_by_well[target_well]
        ]
        if not histories:
            return envelope(status="empty", reason="no_rows", data={})
        available_start = min(history[0]["_timestamp"] for history in histories)
        available_end = max(history[-1]["_timestamp"] for history in histories)
        if parsed_start < available_start or parsed_end > available_end:
            return envelope(
                status="empty",
                reason="insufficient_history",
                data={
                    "method": SHORTFALL_METHOD,
                    "inputs": {
                        **inputs,
                        "available_start": format_timestamp(available_start),
                        "available_end": format_timestamp(available_end),
                    },
                },
            )
        rows_by_well = {
            target_well: [
                row
                for row in self.dataset.series_by_well[target_well]
                if parsed_start <= row["_timestamp"] <= parsed_end
            ]
            for target_well in sorted(target_wells)
        }
        if not any(rows_by_well.values()):
            return envelope(status="empty", reason="no_rows", data={})

        summaries: dict[str, dict[str, Any]] = {}
        fits: dict[str, OperatingModelFit] = {}
        missing_fields: list[str] = []
        for target_well, rows in rows_by_well.items():
            fit = fit_operating_model(
                self.dataset.series_by_well[target_well], parsed_start
            )
            fits[target_well] = fit
            missing_fields.extend(fit.missing_fields)
            if not fit.is_valid:
                summaries[target_well] = {
                    **empty_summary(excluded_hours=len(rows)),
                    "calculation_status": "empty",
                    "reason": fit.reason,
                }
                continue
            summary, well_missing = decompose_well(
                target_well, rows, self.wells[target_well], fit
            )
            summaries[target_well] = {
                **summary,
                "calculation_status": (
                    "ok" if summary["included_hours"] > 0 else "empty"
                ),
                "reason": (
                    "" if summary["included_hours"] > 0 else "insufficient_data"
                ),
            }
            missing_fields.extend(well_missing)

        available = [
            summary for summary in summaries.values() if summary["included_hours"] > 0
        ]
        if not available:
            reasons = {summary["reason"] for summary in summaries.values()}
            reason = reasons.pop() if len(reasons) == 1 else "insufficient_data"
            return envelope(
                status="empty",
                reason=reason,
                data={"method": SHORTFALL_METHOD, "inputs": inputs},
                missing_fields=list(dict.fromkeys(missing_fields)),
            )

        totals = summarize(
            downtime=sum(
                (Decimal(str(item["downtime_m3"])) for item in available),
                Decimal("0"),
            ),
            regime=sum(
                (Decimal(str(item["regime_m3"])) for item in available), Decimal("0")
            ),
            performance=sum(
                (Decimal(str(item["performance_m3"])) for item in available),
                Decimal("0"),
            ),
            expected_oil=sum(
                (Decimal(str(item["expected_oil_m3"])) for item in available),
                Decimal("0"),
            ),
            actual_oil_value=sum(
                (Decimal(str(item["actual_oil_m3"])) for item in available),
                Decimal("0"),
            ),
            included_hours=sum(item["included_hours"] for item in summaries.values()),
            excluded_hours=sum(item["excluded_hours"] for item in summaries.values()),
        )
        data: dict[str, Any] = {
            **totals,
            "method": SHORTFALL_METHOD,
            "inputs": inputs,
        }
        if well_id is not None:
            data["training"] = fits[well_id].metadata()
        else:
            data["by_well"] = [
                {
                    "well_id": target_well,
                    "manifold_id": self.wells[target_well]["manifold_id"],
                    **summaries[target_well],
                    "training": fits[target_well].metadata(),
                }
                for target_well in sorted(target_wells)
            ]
        return envelope(
            status="ok",
            data=data,
            missing_fields=list(dict.fromkeys(missing_fields)),
        )
