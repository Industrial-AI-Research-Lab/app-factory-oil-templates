import unittest

from pydantic import ValidationError

from calculator_builder.contract import Asset, Package
from test_contract import package


class LimitTests(unittest.TestCase):
    def test_asset_paths_and_size_boundaries(self):
        valid = {
            "path": "surrogate/model.safetensors",
            "url": "https://store.invalid/model",
            "size": 100 * 1024 * 1024,
            "sha256": "0" * 64,
        }
        self.assertEqual(Asset.model_validate(valid).size, valid["size"])
        changes = [
            {"path": value}
            for value in (
                "",
                "../config.json",
                "/config.json",
                "x/../config.json",
                "x//config.json",
                "x\\config.json",
                ".hidden/config.json",
                "model.pkl",
                "модель.json",
            )
        ] + [{"size": value} for value in (0, -1, True, "1", valid["size"] + 1)]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValidationError):
                Asset.model_validate({**valid, **change})

    def test_asset_collisions_and_total_limit_are_rejected(self):
        base = {
            "path": "config.json",
            "url": "https://store.invalid/a",
            "size": 1,
            "sha256": "0" * 64,
        }
        cases = [
            [base, {**base, "path": "CONFIG.json"}],
            [base, {**base, "path": "config.json/other.json"}],
            [{**base, "size": 100 * 1024 * 1024}, {**base, "path": "other.json"}],
        ]
        for assets in cases:
            with self.subTest(assets=assets), self.assertRaises(ValidationError):
                Package.model_validate({**package(), "assets": assets})

    def test_incomplete_wrong_shape_and_nonfinite_packages_are_rejected(self):
        for payload in (
            None,
            [],
            {},
            "",
            {**package(), "assets": None},
            {**package(), "sources": []},
            {**package(), "extra": 1},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                Package.model_validate(payload)
        payload = package()
        payload["methods"][0]["example"]["rho"] = float("nan")
        with self.assertRaises(ValidationError):
            Package.model_validate(payload)
