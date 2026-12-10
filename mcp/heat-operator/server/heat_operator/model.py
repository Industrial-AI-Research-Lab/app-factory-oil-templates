import numpy as np

from .profiles import GRID_SIZE, finite_number, valid_profile

MAX_TIME_S = 300
LENGTH_M = 0.1
DIFFUSIVITY_M2_S = 1e-5


class HeatOperator:
    def __init__(self):
        modes = np.array([1, 2])
        positions = np.linspace(0, 1, GRID_SIZE)
        self.basis = np.sin(np.pi * positions[:, None] * modes)
        self.basis[[0, -1]] = 0
        self.knots = np.arange(0, MAX_TIME_S, 5)
        times = np.arange(MAX_TIME_S + 1)[:, None]
        rates = DIFFUSIVITY_M2_S * (np.pi * modes / LENGTH_M) ** 2
        hidden = np.maximum(times - self.knots, 0)
        self.weights = np.linalg.lstsq(hidden, np.expm1(-times * rates), rcond=None)[0]

    def predict(self, profile: list[float], time_s: float) -> list[float]:
        if not finite_number(time_s) or not 0 <= time_s <= MAX_TIME_S:
            raise ValueError("time_s must be a finite number between 0 and 300 seconds")
        if not valid_profile(profile):
            raise ValueError("profile must contain 17 finite temperatures")
        scale = max(1.0, max(map(abs, profile)))
        scaled = np.asarray(profile, dtype=float) / scale
        amplitudes = (self.basis.T @ scaled) * (2 / (GRID_SIZE - 1))
        if not np.allclose(
            self.basis @ amplitudes, scaled, rtol=1e-10, atol=1e-6 / scale + 1e-14
        ):
            raise ValueError(
                "profile must be a mixture of the first two sine modes with zero ends"
            )
        decay = 1 + np.maximum(time_s - self.knots, 0) @ self.weights
        with np.errstate(over="raise"):
            return ((self.basis @ (amplitudes * decay)) * scale).tolist()
