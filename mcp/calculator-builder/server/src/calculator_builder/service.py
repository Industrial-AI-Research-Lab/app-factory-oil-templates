import asyncio
import hashlib
import logging
import tempfile
import traceback
import uuid
from pathlib import Path

import anyio

from .assets import download_assets
from .errors import BuildError, PackageValidationError
from .packaging import archive_package, write_package
from .sandbox import verify_package
from .storage import ArchiveStore
from .validation import validate_package

logger = logging.getLogger(__name__)


class Builder:
    def __init__(self, settings, verifier=verify_package, publisher=None):
        self.settings = settings
        self.verifier = verifier
        self.publisher = publisher or ArchiveStore(settings).publish
        self.lock = asyncio.Lock()

    async def build(self, payload):
        identifier = uuid.uuid4().hex
        if self.lock.locked():
            logger.warning(
                "[CALCULATOR_BUILD] id=%s stage=capacity status=error", identifier
            )
            return {
                "status": "error",
                "stage": "capacity",
                "message": "Another build is running; retry after it completes",
            }
        async with self.lock:
            try:
                package = await validate_package(payload)
                logger.info(
                    "[CALCULATOR_BUILD] id=%s calculator=%s status=started",
                    identifier,
                    package.id,
                )
                settings = self.settings
                settings.work_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=settings.work_dir) as directory:
                    root = Path(directory) / "package"
                    async with asyncio.timeout(settings.build_timeout):
                        write_package(package, root)
                        await download_assets(
                            package.assets,
                            root / "models",
                            settings.allowed_origins,
                            settings.allow_http,
                        )
                        report = await self.verifier(
                            root,
                            package,
                            timeout=settings.verification_timeout,
                            runtime_image=settings.runtime_image,
                        )
                        if report.get("status") != "passed":
                            raise BuildError(
                                "smoke", "Calculator verification did not pass"
                            )
                        path = Path(directory) / "calculator.zip"
                        key = f"calculators/{package.id}/{identifier}.zip"
                        publication = asyncio.create_task(
                            asyncio.to_thread(
                                self.publish_archive, root, path, report, key
                            )
                        )
                        try:
                            artifact = await asyncio.shield(publication)
                        except asyncio.CancelledError:
                            with anyio.CancelScope(shield=True):
                                await publication
                            raise
                        logger.info(
                            "[CALCULATOR_BUILD] id=%s calculator=%s status=ready",
                            identifier,
                            package.id,
                        )
                        return {
                            "status": "ready",
                            "build_id": identifier,
                            **artifact,
                            "verification": report,
                        }
            except PackageValidationError as exc:
                logger.warning(
                    "[CALCULATOR_BUILD] id=%s stage=validate status=error", identifier
                )
                return {"status": "error", "stage": "validate", "errors": exc.errors}
            except (BuildError, TimeoutError) as exc:
                stage = exc.stage if isinstance(exc, BuildError) else "timeout"
                logger.warning(
                    "[CALCULATOR_BUILD] id=%s stage=%s status=error", identifier, stage
                )
                return {
                    "status": "error",
                    "stage": stage,
                    "message": str(exc) or "Build timed out",
                }
            except Exception as exc:
                logger.error(
                    "[CALCULATOR_BUILD] id=%s stage=internal status=error type=%s\n%s",
                    identifier,
                    type(exc).__name__,
                    "".join(traceback.format_tb(exc.__traceback__)),
                )
                return {
                    "status": "error",
                    "stage": "internal",
                    "message": "Build failed; check local storage and service configuration",
                }

    def publish_archive(self, root, path, report, key):
        archive_package(root, path, report)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return {
            "url": self.publisher(path, key),
            "size": path.stat().st_size,
            "sha256": digest,
        }
