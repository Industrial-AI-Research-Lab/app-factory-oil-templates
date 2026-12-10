import asyncio
import hashlib
import json
import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import boto3
import httpx
from botocore.config import Config
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from packages import packages, with_dupuit_model


async def main():
    destination = Path(os.getenv("OUTPUT_DIR", "/out"))
    destination.mkdir(parents=True, exist_ok=True)
    s3 = boto3.client(
        "s3",
        endpoint_url="http://minio:9000",
        aws_access_key_id=os.environ["BUILDER_S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["BUILDER_S3_SECRET_KEY"],
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    assets = []
    for name in ("model.safetensors", "config.json"):
        path = destination / "model" / name
        key = "examples/" + name
        s3.upload_file(str(path), "calculators", key)
        assets.append(
            {
                "path": name,
                "url": s3.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": "calculators", "Key": key},
                    ExpiresIn=3600,
                ),
                "size": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    cases = packages()
    cases["dupuit"] = with_dupuit_model(assets)
    results = {}
    async with streamablehttp_client(
        "http://builder:8080/mcp",
        timeout=timedelta(seconds=900),
        sse_read_timeout=timedelta(seconds=900),
    ) as (read, write, _):
        async with ClientSession(
            read, write, read_timeout_seconds=timedelta(seconds=900)
        ) as session:
            await session.initialize()
            contract = await session.call_tool("get_builder_spec", {})
            assert not contract.isError
            for name, payload in cases.items():
                response = await session.call_tool(
                    "build_calculator", {"package": payload}
                )
                result = json.loads(response.content[0].text)
                if result.get("status") != "ready":
                    raise RuntimeError(f"{name}: {result}")
                parsed = urlsplit(result["url"])
                async with httpx.AsyncClient() as client:
                    download = await client.get(
                        "http://minio:9000" + parsed.path + "?" + parsed.query,
                        headers={"Host": parsed.netloc},
                    )
                    download.raise_for_status()
                assert hashlib.sha256(download.content).hexdigest() == result["sha256"]
                assert len(download.content) == result["size"]
                (destination / f"{name}.zip").write_bytes(download.content)
                (destination / f"{name}-input.json").write_text(json.dumps(payload))
                results[name] = result
                print(
                    json.dumps(
                        {
                            "calculator": name,
                            "status": "ready",
                            "bytes": result["size"],
                            "verification": result["verification"],
                        }
                    ),
                    flush=True,
                )
            broken = packages()["pressure"]
            broken["sources"][
                "pressure.py"
            ] = "def calculate(inputs, context):\n    raise ValueError('deliberate example failure')\n"
            failed = await session.call_tool("build_calculator", {"package": broken})
            failure = json.loads(failed.content[0].text)
            assert failure["status"] == "error" and "url" not in failure
            print(
                json.dumps(
                    {
                        "negative_case": "handler_failure",
                        "status": failure["status"],
                        "stage": failure["stage"],
                    }
                ),
                flush=True,
            )
    (destination / "results.json").write_text(json.dumps(results, indent=2))
    s3.close()


if __name__ == "__main__":
    asyncio.run(main())
