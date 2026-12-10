import json
import unittest

import httpx
from heat_operator import engineer
from heat_operator.control import CONTROL_PROFILE


def journal():
    name = "ho_predict_temperature"
    arguments = {"profile": list(CONTROL_PROFILE), "time_s": 70.23}
    data = {
        "temperatures_c": [x / 2 for x in CONTROL_PROFILE],
        "control": {"status": "passed", "max_error_c": 0.0},
    }
    return [
        {
            "type": "tool_call",
            "run_id": "r",
            "data": {
                "name": name,
                "mcp_server": "heat-operator",
                "tool_call_id": "c",
                "arguments": json.dumps(arguments),
            },
        },
        {
            "type": "tool_result",
            "run_id": "r",
            "status": "ok",
            "data": {
                "name": name,
                "tool_call_id": "c",
                "result_is_preview": True,
                "result": json.dumps({"status": "success", "data": data}),
            },
        },
    ]


class EngineerTests(unittest.TestCase):
    def test_matches_registered_function_when_journal_omits_server_name(self):
        call, result = journal()
        del call["data"]["mcp_server"]
        self.assertEqual(
            engineer.check_journal([call, result])["control"]["status"], "passed"
        )
        with self.assertRaises(ValueError):
            engineer.check_journal([call, result], wire_name="another_prediction")

    def test_posts_control_input_and_uses_the_completed_projects_journal(self):
        def respond(request):
            if request.method == "POST" and request.url.path == "/api/projects":
                body = json.loads(request.content)
                self.assertEqual(body["workflow_id"], "heat_operator_demo")
                self.assertIn(json.dumps(list(CONTROL_PROFILE)), body["user_prompt"])
                self.assertIn("70.23", body["user_prompt"])
                return httpx.Response(201, json={"project_id": "project-1"})
            if request.url.path == "/api/projects/project-1":
                return httpx.Response(200, json={"status": "completed"})
            self.assertEqual(request.url.path, "/api/projects/project-1/messages")
            self.assertEqual(request.url.params["include_journal"], "true")
            return httpx.Response(200, json={"messages": journal()})

        with httpx.Client(
            base_url="https://AppFactory.test/api/", transport=httpx.MockTransport(respond)
        ) as api:
            result = engineer.run(api)
        self.assertEqual(result["project_id"], "project-1")
        self.assertEqual(result["control"], {"status": "passed", "max_error_c": 0.0})
        self.assertEqual(result["temperatures_c"][8], 50)

    def test_chat_or_unpaired_or_failed_calls_cannot_pass(self):
        call, result = journal()
        for messages in [
            [{"type": "agent", "content": "passed"}],
            [call],
            [result],
            [call, call, result],
            [call, {**result, "run_id": "other"}],
            [call, {**result, "status": "error"}],
            [call, {**result, "data": {**result["data"], "tool_call_id": "other"}}],
            [{**call, "data": {**call["data"], "mcp_server": "other"}}, result],
        ]:
            with self.subTest(messages=messages), self.assertRaises(ValueError):
                engineer.check_journal(messages)

    def test_rechecks_temperatures_from_wire_even_when_report_claims_pass(self):
        call, result = journal()
        payload = json.loads(result["data"]["result"])
        payload["data"]["temperatures_c"][1] += 2
        result["data"]["result"] = json.dumps(payload)
        with self.assertRaisesRegex(ValueError, "tolerance_exceeded"):
            engineer.check_journal([call, result])

    def test_missing_mcp_payload_fails_with_a_reason(self):
        call, result = journal()
        for raw, error in [
            ("null", TypeError),
            ("[]", TypeError),
            ("{}", ValueError),
            ("truncated…", ValueError),
        ]:
            with self.subTest(raw=raw), self.assertRaises(error):
                engineer.check_journal(
                    [call, {**result, "data": {**result["data"], "result": raw}}]
                )

    def test_missing_call_metadata_has_a_diagnostic(self):
        call, result = journal()
        with self.assertRaisesRegex(TypeError, "journal metadata"):
            engineer.check_journal([{**call, "data": None}, result])
