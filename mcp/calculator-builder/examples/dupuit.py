import math


def calculate(inputs, context):
    if inputs["outer_radius_m"] <= inputs["well_radius_m"]:
        raise ValueError("outer_radius_m must exceed well_radius_m")
    flow = (
        2
        * math.pi
        * inputs["permeability_m2"]
        * inputs["thickness_m"]
        * inputs["pressure_drop_pa"]
        / (
            inputs["viscosity_pa_s"]
            * math.log(inputs["outer_radius_m"] / inputs["well_radius_m"])
        )
    )
    return {"flow_m3_s": flow}
