import hashlib
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .errors import BuildError


def checked_url(url, allowed_origins, allow_http):
    try:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        valid = parts.scheme == "https" or (allow_http and parts.scheme == "http")
        if (
            not valid
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.fragment
            or origin not in allowed_origins
        ):
            raise ValueError
        return url
    except ValueError as exc:
        raise BuildError(
            "download", "Model URL origin or scheme is not allowed"
        ) from exc


async def download_assets(assets, root: Path, allowed_origins, allow_http=False):
    async with httpx.AsyncClient(
        timeout=30, follow_redirects=False, trust_env=False
    ) as client:
        for asset in assets:
            url = checked_url(asset.url, allowed_origins, allow_http)
            destination = root / asset.path
            destination.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            count = 0
            try:
                async with client.stream(
                    "GET", url, headers={"Accept-Encoding": "identity"}
                ) as response:
                    if response.status_code != 200:
                        raise BuildError(
                            "download",
                            f"Model download returned HTTP {response.status_code}",
                        )
                    encoding = (
                        response.headers.get("Content-Encoding", "").strip().lower()
                    )
                    if encoding not in ("", "identity"):
                        raise BuildError(
                            "download",
                            "Model download must use identity content encoding",
                        )
                    with destination.open("wb") as output:
                        async for chunk in response.aiter_raw():
                            count += len(chunk)
                            if count > asset.size:
                                raise BuildError(
                                    "download", "Model file exceeds declared size"
                                )
                            digest.update(chunk)
                            output.write(chunk)
                if count != asset.size or digest.hexdigest() != asset.sha256:
                    raise BuildError("download", "Model file size or SHA-256 mismatch")
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                destination.unlink(missing_ok=True)
                raise BuildError(
                    "download", "Model download failed or timed out"
                ) from exc
            except BaseException:
                destination.unlink(missing_ok=True)
                raise
