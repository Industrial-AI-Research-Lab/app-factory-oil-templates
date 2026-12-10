import argparse
import json
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import save_file


def train(destination):
    destination.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(42)
    feature = rng.uniform(0.001, 1, 512)
    target = 2 * np.pi * feature
    coefficients, _, _, _ = np.linalg.lstsq(
        np.column_stack((feature, np.ones_like(feature))), target, rcond=None
    )
    save_file(
        {
            "linear.weight": torch.tensor([[coefficients[0]]], dtype=torch.float64),
            "linear.bias": torch.tensor([coefficients[1]], dtype=torch.float64),
        },
        str(destination / "model.safetensors"),
    )
    config = {
        "architecture": "predictor.Predictor",
        "feature_scale": 0.001,
        "output_scale": 0.001,
        "training": "512 synthetic radial-flow features, linear least squares, seed 42",
    }
    (destination / "config.json").write_text(json.dumps(config, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    train(parser.parse_args().destination)
