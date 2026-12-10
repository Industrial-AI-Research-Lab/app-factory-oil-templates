from contextlib import closing

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .errors import BuildError


class ArchiveStore:
    def __init__(self, settings):
        self.settings = settings

    def client(self, public=False):
        settings = self.settings
        if (
            not settings.s3_endpoint
            or not settings.s3_access_key
            or not settings.s3_secret_key
        ):
            raise BuildError("publish", "Builder S3 configuration is incomplete")
        return boto3.client(
            "s3",
            endpoint_url=(
                (settings.s3_public_endpoint or settings.s3_endpoint)
                if public
                else settings.s3_endpoint
            ),
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            config=Config(
                signature_version="s3v4",
                connect_timeout=10,
                read_timeout=30,
                retries={"max_attempts": 1},
                s3={"addressing_style": "path"},
            ),
        )

    def publish(self, path, key):
        try:
            with closing(self.client()) as client:
                client.upload_file(
                    str(path),
                    self.settings.s3_bucket,
                    key,
                    ExtraArgs={"ContentType": "application/zip"},
                )
            with closing(self.client(public=True)) as client:
                return client.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": self.settings.s3_bucket, "Key": key},
                    ExpiresIn=self.settings.link_ttl,
                )
        except (BotoCoreError, ClientError) as exc:
            raise BuildError(
                "publish", "Archive upload or link generation failed"
            ) from exc
