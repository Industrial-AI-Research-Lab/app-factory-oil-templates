def calculate(inputs, context):
    power = (
        inputs["density_kg_m3"]
        * 9.80665
        * inputs["flow_m3_s"]
        * inputs["head_m"]
        / inputs["efficiency"]
    )
    return {"power_w": power}
