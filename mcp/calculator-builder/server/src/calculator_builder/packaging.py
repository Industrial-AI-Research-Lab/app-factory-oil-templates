import json
import shutil
import zipfile
from pathlib import Path

from .contract import Package

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"


def write_package(package: Package, root: Path):
    root.mkdir(parents=True, exist_ok=True)
    (root / "sources").mkdir()
    (root / "models").mkdir()
    for name, source in package.sources.items():
        (root / "sources" / name).write_text(source, encoding="utf-8")
    manifest = package.model_dump(exclude={"sources", "assets"})
    manifest["assets"] = [asset.model_dump(exclude={"url"}) for asset in package.assets]
    (root / "calculator.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for name in (
        "runtime.py",
        "server.py",
        "requirements.txt",
        "Dockerfile",
        "README.md",
    ):
        shutil.copyfile(TEMPLATES / name, root / name)
    shutil.copyfile(
        Path(__file__).with_name("source_names.py"), root / "source_names.py"
    )


def archive_package(root: Path, destination: Path, report: dict):
    (root / "verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            archive.write(path, path.relative_to(root).as_posix())
