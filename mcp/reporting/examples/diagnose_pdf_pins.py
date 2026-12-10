import argparse
import asyncio
import hashlib
import json
import os
import platform
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


TESTS = Path(__file__).resolve().parents[1] / "server" / "tests"
sys.path.insert(0, str(TESTS))

from news_support import broad_news_document
from reader_support import news_sources, render_sources
from test_news_output_pins import NEWS_1_2_0_NASA, NEWS_1_3_0_WITHOUT_CARDS


def environment():
    result = {"python": sys.version, "platform": platform.platform(), "packages": {}}
    for package in ("weasyprint", "pydyf", "fonttools", "pypdf", "brotli"):
        try:
            result["packages"][package] = version(package)
        except PackageNotFoundError:
            result["packages"][package] = None
    try:
        process = subprocess.run(
            ["dpkg-query", "-W", "libpango*", "libharfbuzz*", "fonts-*"],
            capture_output=True, text=True, timeout=10,
        )
        result["native_packages"] = process.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        result["native_packages"] = str(exc)
    return result


async def diagnose(destination):
    os.environ["REPORTING_UPLOAD_ALLOWED_ORIGINS"] = "https://uploads.test"
    destination.mkdir(parents=True, exist_ok=True)
    report = {"environment": environment(), "cases": {}}
    cases = (
        ("news-1.2.0", "1.2.0", news_sources(), NEWS_1_2_0_NASA["pdf"]),
        ("news-1.3.0", "1.3.0", [(None, broad_news_document())],
         NEWS_1_3_0_WITHOUT_CARDS["pdf"]),
    )
    for name, template_version, sources, expected in cases:
        digests = []
        for attempt in (1, 2):
            _, uploads = await render_sources("news", template_version, sources, ("pdf",))
            payload = uploads["/report.pdf"]
            (destination / f"{name}-run-{attempt}.pdf").write_bytes(payload)
            digests.append(hashlib.sha256(payload).hexdigest())
        report["cases"][name] = {
            "expected_sha256": expected, "actual_sha256": digests,
            "repeatable": digests[0] == digests[1],
            "matches_golden": all(item == expected for item in digests),
        }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    (destination / "diagnostics.json").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export PDF golden mismatches without updating pins")
    parser.add_argument("destination", type=Path)
    asyncio.run(diagnose(parser.parse_args().destination))
