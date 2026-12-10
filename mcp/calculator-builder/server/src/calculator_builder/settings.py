import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    work_dir: Path = Path("/tmp/calculator-builds")
    allowed_origins: tuple[str, ...] = ()
    allow_http: bool = False
    runtime_image: str = "calculator-runtime:1"
    verification_timeout: int = 60
    build_timeout: int = 600
    s3_endpoint: str = ""
    s3_public_endpoint: str = ""
    s3_bucket: str = "calculators"
    s3_region: str = "us-east-1"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    link_ttl: int = 3600

    @classmethod
    def from_env(cls):
        result = cls(
            work_dir=Path(os.getenv("BUILDER_WORK_DIR", "/tmp/calculator-builds")),
            allowed_origins=tuple(
                x.strip().rstrip("/")
                for x in os.getenv("MODEL_ALLOWED_ORIGINS", "").split(",")
                if x.strip()
            ),
            allow_http=os.getenv("ALLOW_HTTP_MODELS", "false").lower() == "true",
            runtime_image=os.getenv("CALCULATOR_RUNTIME_IMAGE", "calculator-runtime:1"),
            verification_timeout=int(os.getenv("VERIFY_TIMEOUT_SECONDS", "60")),
            build_timeout=int(os.getenv("BUILD_TIMEOUT_SECONDS", "600")),
            s3_endpoint=os.getenv("BUILDER_S3_ENDPOINT", ""),
            s3_public_endpoint=os.getenv("BUILDER_S3_PUBLIC_ENDPOINT", ""),
            s3_bucket=os.getenv("BUILDER_S3_BUCKET", "calculators"),
            s3_region=os.getenv("BUILDER_S3_REGION", "us-east-1"),
            s3_access_key=os.getenv("BUILDER_S3_ACCESS_KEY", ""),
            s3_secret_key=os.getenv("BUILDER_S3_SECRET_KEY", ""),
            link_ttl=int(os.getenv("BUILDER_LINK_TTL", "3600")),
        )
        if (
            not 1 <= result.verification_timeout <= 300
            or not 1 <= result.build_timeout <= 1800
            or not 1 <= result.link_ttl <= 604800
        ):
            raise ValueError("Builder timeout or link TTL is out of range")
        return result
