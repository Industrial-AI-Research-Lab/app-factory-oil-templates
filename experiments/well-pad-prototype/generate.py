from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from build_sample import (
    EVENT_COLUMNS,
    SCENARIO_COLUMNS,
    SERIES_COLUMNS,
    WELL_COLUMNS,
    events,
    scenarios,
    wells,
    write_csv,
)
from formula import AS_OF, CANONICAL_SEED, DATASET_START
from series_builder import series_between

ROOT = Path(__file__).resolve().parent
RUN_NAME = "pad-7"
FILES = ("wells.csv", "series.csv", "events.csv", "scenarios.csv")
MAX_SEED_DIGITS = 18


def _require_seed(seed: int) -> None:
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a non-negative integer")


def dataset_rows(seed: int) -> list[dict[str, str]]:
    _require_seed(seed)
    return series_between(DATASET_START, AS_OF, seed)


def write_dataset(directory: Path, seed: int) -> None:
    built = dataset_rows(seed)
    write_csv(directory / "wells.csv", WELL_COLUMNS, wells())
    write_csv(directory / "series.csv", SERIES_COLUMNS, built)
    write_csv(directory / "events.csv", EVENT_COLUMNS, events())
    write_csv(directory / "scenarios.csv", SCENARIO_COLUMNS, scenarios(built))


def file_sha256(directory: Path) -> dict[str, str]:
    return {
        name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
        for name in FILES
    }


def catalog_sha256(directory: Path) -> str:
    digest = hashlib.sha256()
    for name in FILES:
        digest.update(name.encode("ascii"))
        digest.update(b"\0")
        digest.update((directory / name).read_bytes())
    return digest.hexdigest()


def parse_run(args: list[str]) -> tuple[int, Path] | None:
    if len(args) not in (3, 4) or args[0] != RUN_NAME or args[1] != "--seed":
        return None
    seed_text = args[2]
    if (
        not seed_text.isascii()
        or not seed_text.isdigit()
        or len(seed_text) > MAX_SEED_DIGITS
    ):
        return None
    seed = int(seed_text)
    if len(args) == 4 and not args[3].strip():
        return None
    default_name = RUN_NAME if seed == CANONICAL_SEED else f"{RUN_NAME}-seed-{seed}"
    out = Path(args[3]) if len(args) == 4 else ROOT / default_name
    return seed, out


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parsed = parse_run(args)
    if parsed is None:
        print("usage: python generate.py pad-7 --seed <integer> [out_dir]", file=sys.stderr)
        return 2
    seed, out = parsed
    write_dataset(out, seed)
    print(f"pad-7 ok: {out}")
    print(f"seed {seed}")
    for name, digest in file_sha256(out).items():
        print(f"sha256 {name} {digest}")
    print(f"sha256 {RUN_NAME} {catalog_sha256(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
