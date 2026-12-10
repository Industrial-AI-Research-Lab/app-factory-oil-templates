import json
from pathlib import Path

HERE = Path(__file__).parent


def object_schema(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def number(unit, minimum=0, positive=False):
    return {
        "type": "number",
        "description": unit,
        "exclusiveMinimum" if positive else "minimum": minimum,
    }


def example(name, title, inputs, outputs, values, assumptions):
    return {
        "id": name,
        "version": "1.0.0",
        "title": title,
        "description": title + ". Educational synthetic-data example.",
        "assumptions": assumptions,
        "sources": {f"{name}.py": (HERE / f"{name}.py").read_text()},
        "methods": [
            {
                "name": "calculate",
                "description": title,
                "handler": f"{name}:calculate",
                "input_schema": object_schema(inputs),
                "output_schema": object_schema(outputs),
                "example": values,
            }
        ],
    }


def packages():
    pressure = example(
        "pressure",
        "Hydrostatic pressure",
        {
            "density_kg_m3": number("kg/m3", positive=True),
            "height_m": number("m"),
            "surface_pressure_pa": number("Pa"),
        },
        {"pressure_pa": number("Pa")},
        {"density_kg_m3": 1000, "height_m": 1000, "surface_pressure_pa": 100000},
        ["Constant density; p=p0+rho*g*h; g=9.80665 m/s2; no dynamic losses."],
    )
    pump = example(
        "pump",
        "Pump shaft power",
        {
            "density_kg_m3": number("kg/m3", positive=True),
            "flow_m3_s": number("m3/s", positive=True),
            "head_m": number("m"),
            "efficiency": {"type": "number", "exclusiveMinimum": 0, "maximum": 1},
        },
        {"power_w": number("W")},
        {"density_kg_m3": 1000, "flow_m3_s": 0.01, "head_m": 100, "efficiency": 0.7},
        [
            "Steady incompressible flow; shaft power=rho*g*Q*H/eta; motor losses excluded."
        ],
    )
    dupuit = example(
        "dupuit",
        "Steady radial single-phase flow",
        {
            "permeability_m2": number("m2", positive=True),
            "thickness_m": number("m", positive=True),
            "pressure_drop_pa": number("Pa"),
            "viscosity_pa_s": number("Pa*s", positive=True),
            "outer_radius_m": number("m", positive=True),
            "well_radius_m": number("m", positive=True),
        },
        {"flow_m3_s": number("m3/s")},
        {
            "permeability_m2": 1e-13,
            "thickness_m": 10,
            "pressure_drop_pa": 1e6,
            "viscosity_pa_s": 0.001,
            "outer_radius_m": 100,
            "well_radius_m": 0.1,
        },
        [
            "Homogeneous isotropic layer, steady single-phase Darcy flow; no skin or formation-volume-factor correction; outer radius must exceed well radius."
        ],
    )
    row = object_schema(
        {
            "duration_s": number("s", positive=True),
            "volume_m3": number("m3", positive=True),
            "pressure_drop_pa": number("Pa"),
        }
    )
    series = {"type": "array", "items": number("see field name"), "minItems": 1}
    hall = example(
        "hall",
        "Hall plot data",
        {
            "intervals": {
                "type": "array",
                "items": row,
                "minItems": 1,
                "maxItems": 10000,
            }
        },
        {"cumulative_volume_m3": series, "pressure_integral_pa_s": series},
        {
            "intervals": [
                {"duration_s": 3600, "volume_m3": 10, "pressure_drop_pa": 100000},
                {"duration_s": 3600, "volume_m3": 20, "pressure_drop_pa": 200000},
                {"duration_s": 3600, "volume_m3": 30, "pressure_drop_pa": 300000},
            ]
        },
        [
            "Intervals are chronological and nonoverlapping; constant pressure drop over each interval; supplied pressure drop is injection minus reservoir pressure. Returns cumulative volume and sum(delta_p*dt), without interpretation or plotting."
        ],
    )
    return {item["id"]: item for item in (pressure, pump, dupuit, hall)}


def with_dupuit_model(assets):
    payload = packages()["dupuit"]
    payload["id"] = "dupuit_ml"
    payload["sources"]["predictor.py"] = (HERE / "predictor.py").read_text()
    method = {
        **payload["methods"][0],
        "name": "predict",
        "handler": "predictor:predict",
        "description": "CPU linear surrogate fitted to synthetic radial-flow values",
    }
    payload["methods"].append(method)
    payload["assets"] = assets
    payload["assumptions"].append(
        "Surrogate learns the coefficient of the radial-flow feature; demonstrates packaging/inference, not field predictive accuracy."
    )
    return payload


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("name", choices=packages())
    print(
        json.dumps(packages()[parser.parse_args().name], ensure_ascii=False, indent=2)
    )
