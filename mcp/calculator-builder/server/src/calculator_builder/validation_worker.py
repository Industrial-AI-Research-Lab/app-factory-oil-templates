import json
import resource
import sys
from pathlib import Path


def main():
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from jsonschema import Draft202012Validator
    from pydantic import ValidationError

    from calculator_builder.contract import Package
    from calculator_builder.errors import MAX_DETAIL_CHARS

    limit = 2 * 1024 * 1024
    request = sys.stdin.buffer.read(limit + 1)
    if len(request) > limit:
        raise ValueError("Validation request too large")
    data = json.loads(request)
    if data["operation"] == "package":
        try:
            result = {
                "status": "valid",
                "package": Package.model_validate(data["payload"]).model_dump(),
            }
        except ValidationError as exc:
            result = {
                "status": "invalid",
                "errors": [
                    {
                        "field": ".".join(map(str, item["loc"]))[:256],
                        "message": item["msg"][:512],
                    }
                    for item in exc.errors(include_url=False, include_input=False)[:32]
                ],
            }
    elif data["operation"] == "output":
        error = next(
            Draft202012Validator(data["schema"]).iter_errors(data["value"]), None
        )
        if error is None:
            result = {"status": "valid"}
        else:
            reason = f"{error.json_path}: {error.message}"
            result = {"status": "invalid", "error": reason[:MAX_DETAIL_CHARS]}
    else:
        raise ValueError("Unknown validation operation")
    response = json.dumps(result, allow_nan=False).encode()
    if len(response) > limit:
        raise ValueError("Validation response too large")
    sys.stdout.buffer.write(response)


if __name__ == "__main__":
    main()
