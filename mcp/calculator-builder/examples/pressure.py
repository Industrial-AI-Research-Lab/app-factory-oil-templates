def calculate(inputs, context):
    return {
        "pressure_pa": inputs["surface_pressure_pa"]
        + inputs["density_kg_m3"] * 9.80665 * inputs["height_m"]
    }
