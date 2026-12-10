
"""Smoke test: Docling JSON -> prepare -> optional build."""

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path

import httpx
from langchain_mcp_adapters.client import MultiServerMCPClient


MCP_URL = os.getenv(
    "REPORTING_MCP_URL",
    "http://127.0.0.1:8024/mcp",
)
LOCAL_STORAGE = os.getenv(
    "STORAGE_LOCAL_URL",
    "http://127.0.0.1:9000",
)
CONTAINER_STORAGE = os.getenv(
    "STORAGE_CONTAINER_URL",
    "http://host.docker.internal:9000",
)

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "server"
    / "tests"
    / "fixtures"
    / "test_complex_report_5_pages.json"
)

# Не отправляем локальные запросы через системный прокси
os.environ["NO_PROXY"] = "localhost,127.0.0.1,host.docker.internal"
os.environ["no_proxy"] = os.environ["NO_PROXY"]


def unpack(response):
    if response.isError:
        raise RuntimeError(
            "MCP tool failed: " + str(response.content)
        )

    if response.structuredContent is not None:
        payload = response.structuredContent
        if (
            isinstance(payload, dict)
            and len(payload) == 1
            and "result" in payload
        ):
            return payload["result"]
        return payload

    return json.loads(response.content[0].text)


def save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Saved: {path.resolve()}")


def parse_args():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        type=Path,
        default=FIXTURE,
        help="Path to source Docling JSON",
    )

    parser.add_argument(
        "--prepared-out",
        type=Path,
        default=Path("prepared_docling.json"),
        help="Where to save prepare_report_template response",
    )

    parser.add_argument(
        "--build",
        action="store_true",
        help="Run build_report_template after prepare",
    )

    parser.add_argument(
        "--build-config",
        type=Path,
        help="JSON with fields, tables and template_name",
    )

    return parser.parse_args()


async def main():
    args = parse_args()

    if args.build and args.build_config is None:
        raise ValueError(
            "Specify --build-config when using --build"
        )

    source = args.input.read_bytes()
    sha256 = hashlib.sha256(source).hexdigest()

    source_name = "example.docling.json"
    source_local_url = LOCAL_STORAGE + "/" + source_name
    source_container_url = CONTAINER_STORAGE + "/" + source_name

    async with httpx.AsyncClient(
        timeout=30.0,
        trust_env=False,
    ) as storage:
        response = await storage.put(
            source_local_url,
            content=source,
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()

        check = await storage.get(source_local_url)
        check.raise_for_status()

        if check.content != source:
            raise RuntimeError(
                "Test storage content changed after PUT"
            )

    source_args = {
        "source_url": source_container_url,
        "source_sha256": sha256,
        "source_format": "docling_json",
    }

    config = {
        "reporting": {
            "transport": "streamable_http",
            "url": MCP_URL,
        }
    }

    client = MultiServerMCPClient(config)

    async with client.session("reporting") as session:

        print("\n=== PREPARE REPORT TEMPLATE ===")

        prepare = unpack(
            await session.call_tool(
                "prepare_report_template",
                source_args,
            )
        )

        print("Docling version:", prepare.get("docling_version"))
        print("Warnings:", prepare.get("warnings"))
        print("Elements:", len(prepare.get("elements", [])))
        print("Tables:", len(prepare.get("tables", [])))

        # Preserve the COMPLETE response for the LLM agent
        save_json(args.prepared_out, prepare)

        if not args.build:
            print("\nBuild skipped.")
            print(
                "Send the prepared JSON to the agent "
                "to generate fields and tables."
            )
            return

        print("\n=== BUILD REPORT TEMPLATE ===")

        build_config = json.loads(
            args.build_config.read_text(encoding="utf-8")
        )

        template_name = build_config["template_name"]
        fields = build_config["fields"]
        tables = build_config.get("tables", [])

        result = unpack(
            await session.call_tool(
                "build_report_template",
                {
                    **source_args,
                    "template_name": template_name,
                    "fields": fields,
                    "tables": tables,
                    "template_upload_url": (
                        CONTAINER_STORAGE
                        + f"/{template_name}.html.j2"
                    ),
                    "schema_upload_url": (
                        CONTAINER_STORAGE
                        + f"/{template_name}.schema.json"
                    ),
                },
            )
        )

        print(
            "Build result:",
            json.dumps(result, ensure_ascii=False, indent=2),
        )

        save_json(
            args.prepared_out.parent / "build_result.json",
            result,
        )

        print("\nGenerated files:")
        print(f"  {template_name}.html.j2")
        print(f"  {template_name}.schema.json")


if __name__ == "__main__":
    asyncio.run(main())
