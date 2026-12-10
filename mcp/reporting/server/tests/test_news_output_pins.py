import hashlib

import pytest
from news_support import broad_news_document
from reader_support import news_sources, render_sources

FORMATS = ("json", "csv", "html", "txt", "docx", "xlsx", "pdf")
NEWS_1_2_0_NASA = {
    "json": "d7b9e59aeeaca9ed8fa13a606ded5c45e837119c279b60b1a18000babaab97b6",
    "csv": "b9d0d0676407107c109eaea989db5f940078ba8373961a2c7542b62783e406fb",
    "html": "1c46617cb2cce63924bd483557a0fac8f8a6cfec0c25be06c4e44479c1f69369",
    "txt": "10e56b6f41c1b69bf3e009e1a6ef4e126ae4896acfa424444f0eebbcf649f747",
    "docx": "c6c75f6facee9318375a02ec2b32886e581e93056b2d6d7e2db550abf1d4c795",
    "xlsx": "2ff305f586f601440ac0ff83ad78ccbe595f8fa5a8ca6122a0aacb4a7d06a19c",
    "pdf": "a8ed6ae5b53dd004e42f55175feb8727406bb9205ea9792d825a6eb2210ec394",
}
NEWS_1_3_0_WITHOUT_CARDS = {
    "json": "9086d46103fe0d3653278442763c0c8d58772ae737732a431f7c8a248f95b75a",
    "csv": "7eefe054c57696235190bce9afdfa0022aa4c085a105aa447216a3a475525ae2",
    "html": "7458544f33c4ef11abc3f7275dc7de3616b411a04e8087158c494d7ad255ba98",
    "txt": "3281155642e4c1ddfa5ba2e4e68e8d61dba32a8b1d62ab01ffe3baa2a377c788",
    "docx": "83eb33352430e16b346a7e0772afa1f57364fb94d9aa6f07119fd3f0230bdb93",
    "xlsx": "05ed1836afa30b22281988a6b0dc2dffddad402e783738d346bf61bbd5599a9e",
    "pdf": "1c6bb6a853eaf55d11dc9cd26a8e7afb1243204820f861394b81e560724bf95f",
}


TEXT_FORMATS = ("json", "csv", "html", "txt")


def pinned_sha(fmt, payload):
    if fmt in TEXT_FORMATS:
        payload = payload.replace(b"\r\n", b"\n")
    return hashlib.sha256(payload).hexdigest()


async def hashes(version, sources):
    _, uploads = await render_sources("news", version, sources, FORMATS)
    return {fmt: pinned_sha(fmt, uploads[f"/report.{fmt}"]) for fmt in FORMATS}


@pytest.mark.asyncio
async def test_news_1_2_0_output_is_unchanged_in_every_format():
    assert await hashes("1.2.0", news_sources()) == NEWS_1_2_0_NASA


@pytest.mark.asyncio
async def test_broad_document_without_cards_renders_as_before_in_every_format():
    sources = [(None, broad_news_document())]
    assert await hashes("1.3.0", sources) == NEWS_1_3_0_WITHOUT_CARDS
