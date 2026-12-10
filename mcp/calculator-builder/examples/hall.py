import pandas as pd


def calculate(inputs, context):
    frame = pd.DataFrame(inputs["intervals"])
    return {
        "cumulative_volume_m3": frame["volume_m3"].cumsum().tolist(),
        "pressure_integral_pa_s": (frame["pressure_drop_pa"] * frame["duration_s"])
        .cumsum()
        .tolist(),
    }
