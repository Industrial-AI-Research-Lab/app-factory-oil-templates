import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from pydantic import ValidationError

from calculator_builder.contract import Package
from test_contract import package


def with_assets(*paths):
    return {
        **package(),
        "assets": [
            {
                "path": path,
                "url": "https://store.invalid/model",
                "size": 2,
                "sha256": "0" * 64,
            }
            for path in paths
        ],
    }


class AssetPathTests(unittest.TestCase):
    def test_rejects_bare_device_names_in_directory_components(self):
        names = ("con", "prn", "aux", "nul") + tuple(
            f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)
        )
        for name in names:
            for path in (f"{name}/config.json", f"weights/{name.upper()}/config.json"):
                with (
                    self.subTest(path=path),
                    self.assertRaisesRegex(ValidationError, "[Dd]irector"),
                ):
                    Package.model_validate(with_assets(path))

    def test_rejects_directory_components_ending_in_a_period(self):
        for path in ("weights./config.json", "weights/encoder./config.json"):
            with (
                self.subTest(path=path),
                self.assertRaisesRegex(ValidationError, "[Dd]irector"),
            ):
                Package.model_validate(with_assets(path))

    def test_rejects_case_aliases_in_shared_directory_prefixes(self):
        for paths in (
            ("Weights/config.json", "weights/tokenizer.json"),
            ("weights/Encoder/config.json", "weights/encoder/tokenizer.json"),
        ):
            for ordered in (paths, paths[::-1]):
                with (
                    self.subTest(paths=ordered),
                    self.assertRaisesRegex(ValidationError, "[Cc]asing"),
                ):
                    Package.model_validate(with_assets(*ordered))

    def test_accepts_consistent_uppercase_and_independent_directory_names(self):
        paths = (
            "config.json",
            "Weights/config.json",
            "Weights/ENCODER/config.json",
            "Weights/ENCODER/tokenizer.json",
            "Other/encoder/config.json",
            "con.json",
            "con.meta/config.json",
            "com0/config.json",
            "com10/config.json",
            "lpt0/config.json",
            "lpt10/config.json",
        )
        result = Package.model_validate(with_assets(*paths))
        self.assertEqual([asset.path for asset in result.assets], list(paths))


class AssetPathBuildTests(unittest.IsolatedAsyncioTestCase):
    async def test_nonportable_assets_fail_validation_before_external_work(self):
        from calculator_builder.service import Builder
        from calculator_builder.settings import Settings

        cases = (
            ("Weights/config.json", "weights/tokenizer.json"),
            ("weights/Encoder/config.json", "weights/encoder/tokenizer.json"),
            ("weights./config.json",),
            ("weights/encoder./config.json",),
            ("con/config.json",),
            ("weights/CON/config.json",),
        )
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("httpx.AsyncClient") as http_client,
        ):
            verifier = AsyncMock(return_value={"status": "passed"})
            publisher = Mock(return_value="https://store.invalid/calculator.zip")
            builder = Builder(
                Settings(work_dir=Path(directory)),
                verifier=verifier,
                publisher=publisher,
            )
            for paths in cases:
                for ordered in (paths, paths[::-1]) if len(paths) > 1 else (paths,):
                    with self.subTest(paths=ordered):
                        result = await builder.build(with_assets(*ordered))
                        self.assertEqual(result["status"], "error")
                        self.assertEqual(result["stage"], "validate")
                        self.assertTrue(result["errors"])
            http_client.assert_not_called()
            verifier.assert_not_called()
            publisher.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [])
