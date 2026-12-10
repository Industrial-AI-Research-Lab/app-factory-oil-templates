from math import pi, sin

from .profiles import valid_profile

CONTROL_TIME_S = 70.23
CONTROL_PROFILE = tuple(round(100 * sin(pi * i / 16), 6) for i in range(17))
REFERENCE_C = tuple(value / 2 for value in CONTROL_PROFILE)
TOLERANCE_C = 1.0


def verify(profile, time_s, temperatures):
    if (
        time_s != CONTROL_TIME_S
        or not valid_profile(profile)
        or any(abs(a - b) > 1e-6 for a, b in zip(profile, CONTROL_PROFILE))
    ):
        return {"status": "failed", "reason": "control_input_mismatch"}
    if not valid_profile(temperatures):
        return {"status": "failed", "reason": "invalid_temperature_profile"}
    error = max(abs(a - b) for a, b in zip(temperatures, REFERENCE_C))
    if error > TOLERANCE_C:
        return {
            "status": "failed",
            "max_error_c": error,
            "reason": "tolerance_exceeded",
        }
    return {"status": "passed", "max_error_c": error}
