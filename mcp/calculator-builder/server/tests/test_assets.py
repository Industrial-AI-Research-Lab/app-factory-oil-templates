import asyncio
import hashlib
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Response(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "/model")
            self.end_headers()
        elif self.path.startswith("/expired"):
            self.send_response(403)
            self.end_headers()
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class AssetTests(unittest.IsolatedAsyncioTestCase):
    async def test_downloads_and_verifies_content_with_real_http(self):
        try:
            from calculator_builder.assets import download_assets
        except ImportError:
            self.fail("Asset download is not implemented")
        from calculator_builder.contract import Asset

        server = ThreadingHTTPServer(("127.0.0.1", 0), Response)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                asset = Asset(
                    path="config.json",
                    url=origin + "/model?secret=hidden",
                    size=2,
                    sha256=hashlib.sha256(b"{}").hexdigest(),
                )
                await download_assets([asset], root, [origin], allow_http=True)
                self.assertEqual((root / "config.json").read_bytes(), b"{}")
                from calculator_builder.errors import BuildError

                for changes in (
                    {"url": origin + "/model?secret=hid\tden"},
                    {"url": origin + "/redirect?secret=hidden"},
                    {"url": origin + "/expired?secret=hidden"},
                    {"size": 1},
                    {"size": 3},
                    {"sha256": "f" * 64},
                ):
                    with self.subTest(changes=changes):
                        with self.assertRaises(BuildError) as caught:
                            await download_assets(
                                [asset.model_copy(update=changes)],
                                root,
                                [origin],
                                allow_http=True,
                            )
                        self.assertNotIn("hidden", str(caught.exception))
                        self.assertFalse((root / "config.json").exists())
                for allowed, insecure in (([], True), ([origin], False)):
                    with self.assertRaises(BuildError):
                        await download_assets(
                            [asset], root, allowed, allow_http=insecure
                        )
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            thread.join()
