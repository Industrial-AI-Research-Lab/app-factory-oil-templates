import json
import sys
from importlib.metadata import packages_distributions

RESERVED_MODULES = (
    sys.stdlib_module_names
    | frozenset(packages_distributions())
    | {"server", "runtime", "source_names"}
)


def reserved_filenames(filenames):
    return sorted(name for name in filenames if name[:-3] in RESERVED_MODULES)


def check_source_names(filenames):
    conflicts = reserved_filenames(filenames)
    if conflicts:
        raise ValueError(f"Source filenames {', '.join(conflicts)} are reserved")


if __name__ == "__main__":
    conflicts = reserved_filenames(json.load(sys.stdin))
    print(
        json.dumps(
            {"status": "invalid" if conflicts else "valid", "conflicts": conflicts}
        )
    )
