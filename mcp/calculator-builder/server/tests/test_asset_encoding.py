import gzip
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx

from calculator_builder.assets import download_assets
from calculator_builder.contract import Asset
from calculator_builder.errors import BuildError
from calculator_builder.service import Builder
from calculator_builder.settings import Settings
from test_contract import package


class AssetStream(httpx.AsyncByteStream):
    def __init__(self, *chunks):
        self.chunks = chunks
        self.reads = 0
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            self.reads += 1
            yield chunk

    async def aclose(self):
        self.closed = True


class AssetEncodingTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_content_encoding_before_reading_the_body(self):
        content = b"example model"
        asset = Asset(
            path="model.txt",
            url="https://store.invalid/model?secret=hidden",
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )
        for encoding, body in (
            ("gzip", gzip.compress(content)),
            ("gzip, gzip", gzip.compress(gzip.compress(content))),
            (" GZip ", gzip.compress(content)),
            ("unknown", content),
            ("identity, gzip", gzip.compress(content)),
        ):
            with self.subTest(encoding=encoding):
                stream = AssetStream(body)

                async def respond(transport, request):
                    self.assertEqual(request.headers["Accept-Encoding"], "identity")
                    return httpx.Response(
                        200, headers={"Content-Encoding": encoding}, stream=stream
                    )

                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    destination = root / asset.path
                    destination.write_bytes(b"partial download")
                    with patch.object(
                        httpx.AsyncHTTPTransport, "handle_async_request", respond
                    ):
                        with self.assertRaises(BuildError) as caught:
                            await download_assets(
                                [asset], root, ["https://store.invalid"]
                            )
                    self.assertEqual(caught.exception.stage, "download")
                    self.assertNotIn("hidden", str(caught.exception))
                    self.assertFalse(destination.exists())
                self.assertEqual(stream.reads, 0)
                self.assertTrue(stream.closed)

    async def test_downloads_exact_identity_representation_bytes(self):
        content = gzip.compress(b"example model")
        asset = Asset(
            path="model.model",
            url="https://store.invalid/model",
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )
        for encoding in (None, "", "  ", "identity", " Identity "):
            with self.subTest(encoding=encoding):
                stream = AssetStream(content[:8], content[8:])
                headers = {} if encoding is None else {"Content-Encoding": encoding}

                async def respond(transport, request):
                    return httpx.Response(200, headers=headers, stream=stream)

                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    with patch.object(
                        httpx.AsyncHTTPTransport, "handle_async_request", respond
                    ):
                        await download_assets([asset], root, ["https://store.invalid"])
                    self.assertEqual((root / asset.path).read_bytes(), content)
                self.assertEqual(stream.reads, 2)
                self.assertTrue(stream.closed)

    async def test_identity_size_or_hash_mismatch_removes_partial_file(self):
        content = b"example model data"
        asset = Asset(
            path="model.txt",
            url="https://store.invalid/model",
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )
        for changes, expected_reads in (
            ({"size": 8}, 2),
            ({"size": len(content) - 1}, 3),
            ({"size": len(content) + 1}, 3),
            ({"sha256": "0" * 64}, 3),
        ):
            with self.subTest(changes=changes):
                stream = AssetStream(content[:8], content[8:13], content[13:])

                async def respond(transport, request):
                    return httpx.Response(
                        200, headers={"Content-Encoding": "identity"}, stream=stream
                    )

                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    with patch.object(
                        httpx.AsyncHTTPTransport, "handle_async_request", respond
                    ):
                        with self.assertRaises(BuildError) as caught:
                            await download_assets(
                                [asset.model_copy(update=changes)],
                                root,
                                ["https://store.invalid"],
                            )
                    self.assertEqual(caught.exception.stage, "download")
                    self.assertFalse((root / asset.path).exists())
                self.assertEqual(stream.reads, expected_reads)
                self.assertTrue(stream.closed)

    async def test_encoded_asset_never_reaches_verification_or_publication(self):
        content = b"example model"
        stream = AssetStream(gzip.compress(content))

        async def respond(transport, request):
            return httpx.Response(
                200, headers={"Content-Encoding": "gzip"}, stream=stream
            )

        payload = package()
        payload["assets"] = [
            {
                "path": "model.txt",
                "url": "https://store.invalid/model",
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        ]
        verifier, publisher = AsyncMock(), Mock()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            builder = Builder(
                Settings(work_dir=root, allowed_origins=("https://store.invalid",)),
                verifier=verifier,
                publisher=publisher,
            )
            with patch.object(
                httpx.AsyncHTTPTransport, "handle_async_request", respond
            ):
                result = await builder.build(payload)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["stage"], "download")
            self.assertEqual(list(root.iterdir()), [])
        verifier.assert_not_called()
        publisher.assert_not_called()
        self.assertEqual(stream.reads, 0)
        self.assertTrue(stream.closed)
