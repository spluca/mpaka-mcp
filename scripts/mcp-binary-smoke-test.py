#!/usr/bin/env python3
"""Tests for the packaged MCP binary protocol smoke validator."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent
SMOKE = ROOT / "scripts" / "mcp-binary-smoke.py"
SMOKE_MODULE_SPEC = importlib.util.spec_from_file_location("mcp_binary_smoke", SMOKE)
SMOKE_MODULE = importlib.util.module_from_spec(SMOKE_MODULE_SPEC)
assert SMOKE_MODULE_SPEC is not None and SMOKE_MODULE_SPEC.loader is not None
SMOKE_MODULE_SPEC.loader.exec_module(SMOKE_MODULE)
EXPECTED_TOOLS = [
    "execute_python",
    "execute_code",
    "get_execution",
    "cancel_execution",
    "list_executions",
    "wait_execution",
    "create_environment",
    "get_environment",
    "list_environments",
    "wait_environment",
    "get_resource_profiles",
    "get_usage",
    "get_usage_summary",
    "get_quota",
]


FAKE_SERVER = r'''#!/usr/bin/env python3
import json
import os
import sys

requests = [json.loads(line) for line in sys.stdin if line.strip()]
methods = [request.get("method") for request in requests]
if "tools/list" not in methods or "tools/call" not in methods:
    print("smoke omitted tools/list or tools/call", file=sys.stderr)
    raise SystemExit(2)

names = [
    "execute_python", "execute_code", "get_execution", "cancel_execution", "list_executions",
    "wait_execution", "create_environment", "get_environment",
    "list_environments", "wait_environment", "get_resource_profiles",
    "get_usage", "get_usage_summary", "get_quota",
]
mode = os.environ.get("MCP_SMOKE_TEST_MODE", "valid")
if mode == "missing-tool":
    names.pop()
tools = []
for name in names:
    tool = {"name": name, "inputSchema": {"type": "object", "properties": {}}}
    if mode != "missing-output-schema":
        valid_schema = {"type": "string"}
        if mode == "one-of-overlap":
            valid_schema = {"oneOf": [{"type": "string"}, {"enum": ["yes"]}]}
        tool["outputSchema"] = {"type": "object", "properties": {"valid": valid_schema}, "required": ["valid"]} if name == "get_resource_profiles" else {"type": "object", "properties": {}}
    tools.append(tool)

responses = [
    {
        "jsonrpc": "2.0", "id": 1,
        "result": {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "mpaka-mcp", "version": "0.1.0"}},
    },
    {"jsonrpc": "2.0", "id": 2, "result": {"tools": tools}},
]
for request in requests:
    if request.get("method") == "tools/call":
        params = request.get("params", {})
        name = params.get("name")
        arguments = params.get("arguments", {})
        content = {"valid": 42 if mode == "invalid-tool-result" else "yes"} if name == "get_resource_profiles" else {}
        if mode == "all-api-errors":
            result = {"isError": True, "content": [{"type": "text", "text": "upstream unavailable"}]}
        elif arguments.get("idempotency_key") == "smoke-invalid-requirements":
            result = {"isError": True, "content": [{"type": "text", "text": json.dumps({"code": "invalid_requirements", "message": "pin each package"})}]}
        elif arguments.get("environment_id") == "00000000-0000-0000-0000-000000000099":
            result = {"isError": True, "content": [{"type": "text", "text": json.dumps({"code": "environment_not_found", "message": "not found"})}]}
        else:
            result = {"structuredContent": content}
        responses.append({"jsonrpc": "2.0", "id": request["id"], "result": result})
for response in responses:
    print(json.dumps(response))
'''


class McpBinarySmokeTests(unittest.TestCase):
    def invoke_smoke(self, mode: str = "valid") -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "fake-mcp-server"
            binary.write_text(FAKE_SERVER, encoding="utf-8")
            binary.chmod(0o755)
            environment = os.environ.copy()
            environment["MCP_SMOKE_TEST_MODE"] = mode
            return subprocess.run(
                [sys.executable, str(SMOKE), str(binary)],
                capture_output=True,
                text=True,
                env=environment,
                check=False,
                timeout=10,
            )

    def test_accepts_all_tools_with_input_and_output_schemas(self) -> None:
        result = self.invoke_smoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("successful calls", result.stdout)

    def test_rejects_missing_tool(self) -> None:
        result = self.invoke_smoke("missing-tool")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("get_quota", result.stderr)

    def test_rejects_missing_output_schema(self) -> None:
        result = self.invoke_smoke("missing-output-schema")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("output schema", result.stderr.lower())

    def test_rejects_tool_call_result_that_does_not_match_output_schema(self) -> None:
        result = self.invoke_smoke("invalid-tool-result")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("JSON Schema", result.stderr)

    def test_enforces_one_of_exclusivity(self) -> None:
        result = self.invoke_smoke("one-of-overlap")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("valid under each", result.stderr)

    def test_rejects_smoke_with_no_successful_tool_calls(self) -> None:
        result = self.invoke_smoke("all-api-errors")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("all 13 tool calls", result.stderr.lower())

    def test_accepts_expected_structured_api_error_code(self) -> None:
        response = {
            "result": {
                "isError": True,
                "content": [{"type": "text", "text": json.dumps({"code": "invalid_requirements", "message": "pin each package"})}],
            }
        }

        SMOKE_MODULE.require_tool_error_code(response, "invalid_requirements", "create_environment")

    def test_rejects_unexpected_structured_api_error_code(self) -> None:
        response = {
            "result": {
                "isError": True,
                "content": [{"type": "text", "text": json.dumps({"code": "internal_error", "message": "failure"})}],
            }
        }

        with self.assertRaisesRegex(SystemExit, "expected invalid_requirements"):
            SMOKE_MODULE.require_tool_error_code(response, "invalid_requirements", "create_environment")

    def test_fixture_json_decoder_rejects_malformed_body(self) -> None:
        self.assertIsNone(SMOKE_MODULE._decode_json_object("application/json", b"{"))

    def test_fixture_json_decoder_rejects_wrong_content_type(self) -> None:
        self.assertIsNone(SMOKE_MODULE._decode_json_object("text/plain", b"{}"))

    def test_execution_fixture_echoes_requested_identifier(self) -> None:
        execution_id = "00000000-0000-0000-0000-000000000123"
        handler = object.__new__(SMOKE_MODULE.SmokeApiHandler)
        self.assertEqual(handler._execution(execution_id)["id"], execution_id)

    def test_environment_fixture_echoes_requested_identifier(self) -> None:
        environment_id = "00000000-0000-0000-0000-000000000123"
        handler = object.__new__(SMOKE_MODULE.SmokeApiHandler)
        self.assertEqual(handler._environment(environment_id)["id"], environment_id)

    def test_fixture_rejects_invalid_execution_create_body(self) -> None:
        self.assertFalse(SMOKE_MODULE._valid_execution_request({"language": "python", "code": " "}))

    def test_fixture_rejects_invalid_environment_requirements(self) -> None:
        self.assertFalse(SMOKE_MODULE._valid_environment_request({"requirements": [""]}))

    def test_fixture_rejects_invalid_idempotency_keys(self) -> None:
        self.assertFalse(SMOKE_MODULE._valid_idempotency_key("line\nbreak"))
        self.assertFalse(SMOKE_MODULE._valid_idempotency_key("x" * 129))


if __name__ == "__main__":
    unittest.main()
