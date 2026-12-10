"""Convert the joint reference JSON into a normative catalog and, optionally, the semantic reference list.

    python scripts/import_joint_catalog.py --input joint.json --output catalog.json [--reference reference-works.json]

Point PLANNING_NORMATIVE_CATALOG at the output. Input and output are real project data: keep them in
mcp/planning/data/, which git ignores.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shared_code"))

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))

from planning_adapter.catalog_import import import_joint_records, reference_works  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--reference", help="also write the reference works for semantic mapping")
    parser.add_argument("--catalog-id", default="joint-reference")
    parser.add_argument("--version", default="1")
    args = parser.parse_args(argv)
    records = json.loads(Path(args.input).read_text(encoding="utf-8"))
    catalog, report = import_joint_records(records, catalog_id=args.catalog_id, version=args.version)
    if report.imported == 0:
        # An empty catalog passes validation, but every work would fail with E_NORM_MISSING.
        print(
            f"imported=0 skipped={len(report.skipped)} -- nothing written; first reasons: {report.skipped[:3]}",
            file=sys.stderr,
        )
        return 1
    Path(args.output).write_text(catalog.model_dump_json(by_alias=True, exclude_none=True), encoding="utf-8")
    if args.reference:
        Path(args.reference).write_text(
            json.dumps({"works": reference_works(catalog)}, ensure_ascii=False), encoding="utf-8"
        )
    print(f"imported={report.imported} skipped={len(report.skipped)} resource_kinds={len(catalog.resource_names)}")
    for work_id, reason in report.skipped:
        print(f"  skipped {work_id}: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
