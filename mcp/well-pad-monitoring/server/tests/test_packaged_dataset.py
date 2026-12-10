from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = SERVER_ROOT.parents[2]
GENERATOR = REPOSITORY_ROOT / "experiments" / "well-pad-prototype" / "generate.py"
PACKAGED_DATA = SERVER_ROOT / "data" / "pad-7"


def _catalog_sha256(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.iterdir(), key=lambda item: item.name):
        if path.is_file():
            digest.update(path.name.encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
    return digest.hexdigest()


class PackagedDatasetTests(unittest.TestCase):
    def test_packaged_data_matches_canonical_generator_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            generated = Path(temporary_directory) / "pad-7"
            subprocess.run(
                [
                    sys.executable,
                    str(GENERATOR),
                    "pad-7",
                    "--seed",
                    "7",
                    str(generated),
                ],
                check=True,
                capture_output=True,
                text=True,
            )

            self.assertEqual(
                {path.name for path in PACKAGED_DATA.iterdir() if path.is_file()},
                {path.name for path in generated.iterdir() if path.is_file()},
            )
            self.assertEqual(
                _catalog_sha256(PACKAGED_DATA),
                _catalog_sha256(generated),
            )
