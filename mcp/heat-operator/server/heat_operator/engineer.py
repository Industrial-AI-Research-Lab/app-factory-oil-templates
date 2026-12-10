import argparse
import json
import os
import sys
import time

import httpx

from .control import CONTROL_PROFILE, CONTROL_TIME_S, verify
from .profiles import finite_number


def control_prompt():
    return (
        "Рассчитай температуру стержня. Вызови инструмент один раз "
        "с указанными аргументами и сообщи результат контрольной проверки.\n"
        + json.dumps({"profile": CONTROL_PROFILE, "time_s": CONTROL_TIME_S})
    )


def check_journal(messages, wire_name="ho_predict_temperature"):
    calls = [m for m in messages if m["type"] == "tool_call"]
    results = [m for m in messages if m["type"] == "tool_result"]
    if len(calls) != 1 or len(results) != 1:
        raise ValueError(
            f"expected one tool call and result, found {len(calls)} and {len(results)}"
        )
    call, result = calls[0].get("data"), results[0].get("data")
    if not isinstance(call, dict) or not isinstance(result, dict):
        raise TypeError("missing journal metadata")
    if (
        ("mcp_server" in call and call["mcp_server"] != "heat-operator")
        or call.get("name") != wire_name
        or result.get("name") != wire_name
        or not call.get("tool_call_id")
        or call["tool_call_id"] != result.get("tool_call_id")
        or not calls[0].get("run_id")
        or calls[0]["run_id"] != results[0].get("run_id")
    ):
        raise ValueError(
            "journal does not contain a matching heat-operator call/result pair"
        )
    response = json.loads(result["result"])
    if not isinstance(response, dict):
        raise TypeError("missing MCP result")
    if results[0].get("status") != "ok" or response.get("status") != "success":
        raise ValueError(
            f"MCP call failed: {response.get('error', 'no successful result')}"
        )
    args = json.loads(call["arguments"])
    data = response.get("data")
    if not isinstance(args, dict) or not isinstance(data, dict):
        raise TypeError("missing tool arguments or structured MCP response")
    temperatures = data.get("temperatures_c")
    check = verify(args.get("profile"), args.get("time_s"), temperatures)
    if check["status"] != "passed":
        raise ValueError(json.dumps(check))
    recorded = data.get("control")
    if recorded != check or not finite_number(recorded.get("max_error_c")):
        raise ValueError("MCP verdict disagrees with the journaled temperatures")
    return {"temperatures_c": temperatures, "control": check}


def run(api, wire_name="ho_predict_temperature"):
    created = api.post(
        "projects",
        json={
            "user_prompt": control_prompt(),
            "workflow_id": "heat_operator_demo",
        },
    )
    project_id = created.raise_for_status().json()["project_id"]
    print(f"project_id={project_id}", file=sys.stderr, flush=True)
    path = f"projects/{project_id}"
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        status = api.get(path).raise_for_status().json()["status"]
        if status in {"completed", "failed", "cancelled"}:
            messages = api.get(f"{path}/messages", params={"include_journal": "true"})
            report = check_journal(
                messages.raise_for_status().json()["messages"], wire_name
            )
            if status != "completed":
                raise ValueError(f"project {status}")
            return {"project_id": project_id, **report}
        time.sleep(2)
    raise ValueError("project did not finish within 300 seconds")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", help="AppFactory API base URL, including /api")
    parser.add_argument("--wire-name", default="ho_predict_temperature")
    args = parser.parse_args()
    if not args.api_url:
        print(control_prompt())
        return
    token = os.environ.get("AppFactory_ACCESS_TOKEN")
    if not token:
        parser.error("set AppFactory_ACCESS_TOKEN for the target tenant")
    try:
        with httpx.Client(
            base_url=args.api_url, headers={"Authorization": f"Bearer {token}"}
        ) as api:
            report = run(api, args.wire_name)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        print(json.dumps({"status": "failed", "reason": str(exc)}), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
