import json
import math
from pathlib import Path

import torch
from huggingface_hub import PyTorchModelHubMixin
from safetensors.torch import load_file


class Predictor(torch.nn.Module, PyTorchModelHubMixin):
    def __init__(self):
        super().__init__()
        self.linear = torch.nn.Linear(1, 1, dtype=torch.float64)

    def forward(self, value):
        return self.linear(value)


def predict(inputs, context):
    if inputs["outer_radius_m"] <= inputs["well_radius_m"]:
        raise ValueError("outer_radius_m must exceed well_radius_m")
    root = Path(context["models_dir"])
    config = json.loads((root / "config.json").read_text())
    model = Predictor()
    model.load_state_dict(load_file(str(root / "model.safetensors")))
    model.eval()
    feature = (
        inputs["permeability_m2"]
        * inputs["thickness_m"]
        * inputs["pressure_drop_pa"]
        / (
            inputs["viscosity_pa_s"]
            * math.log(inputs["outer_radius_m"] / inputs["well_radius_m"])
        )
    )
    with torch.inference_mode():
        value = model(
            torch.tensor([[feature / config["feature_scale"]]], dtype=torch.float64)
        ).item()
    return {"flow_m3_s": value * config["output_scale"]}
