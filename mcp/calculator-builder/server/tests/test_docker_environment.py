import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from calculator_builder.contract import Package
from calculator_builder.errors import BuildError
from calculator_builder.sandbox import verify_package
from test_contract import package


class DockerEnvironmentTests(unittest.IsolatedAsyncioTestCase):
    async def test_verification_uses_configured_daemon_and_local_image(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docker = root / "docker"
            observed = root / "observed"
            docker.write_text(
                "#!/usr/bin/env python3\n"
                "import json, os, sys\n"
                "if '--entrypoint' in sys.argv:\n"
                "    print(json.dumps({'status': 'valid'}))\n"
                "elif sys.argv[1] == 'run':\n"
                f"    with open({str(observed)!r}, 'w') as stream:\n"
                "        json.dump([os.getenv('DOCKER_HOST'), sys.argv], stream)\n"
            )
            docker.chmod(0o755)
            host = "unix:///tmp/calculator-test.sock"
            environment = {
                "PATH": directory + os.pathsep + os.environ["PATH"],
                "DOCKER_HOST": host,
            }
            with patch.dict(os.environ, environment):
                with self.assertRaises(BuildError):
                    await verify_package(root, Package.model_validate(package()))
            actual_host, arguments = json.loads(observed.read_text())
            self.assertEqual(actual_host, host)
            self.assertIn("--pull=never", arguments)
