"""Download and publication address objects through the configured S3 endpoint."""

from urllib.parse import urlsplit

import pytest
from mcp_transport import s3_worker
from test_support.s3 import S3PublicationContract, StopBeforeNetwork


def test_download_keeps_the_bucket_in_the_request_path(s3_requests, wait_seconds):
    bucket, key = "test-input", "table.csv"
    client = s3_worker.create_client(wait_seconds)

    with pytest.raises(StopBeforeNetwork):
        client.get_object(Bucket=bucket, Key=key)

    (request,) = s3_requests.requests
    assert urlsplit(request.url).netloc == urlsplit(s3_requests.endpoint).netloc
    assert urlsplit(request.url).path == f"/{bucket}/{key}"


class TestPublication(S3PublicationContract):
    worker_module = "mcp_transport.s3_operations_worker"
