import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from config import LLMProvider, PipelineConfig
from utils.llm import LLMClient


class OpenAIResponsesAPITest(unittest.TestCase):
    def _client(self, model: str = "gpt-5") -> tuple[LLMClient, Mock]:
        cfg = PipelineConfig(
            provider=LLMProvider.OPENAI,
            openai_api_key="sk-test-openai",
            openai_model=model,
            max_output_tokens=1234,
        )
        client = LLMClient(cfg)
        openai_client = Mock()
        client._get_openai_client = Mock(return_value=openai_client)  # type: ignore[method-assign]
        return client, openai_client

    def test_invoke_uses_responses_api(self):
        client, openai_client = self._client("gpt-5")
        openai_client.responses.create.return_value = SimpleNamespace(
            model="gpt-5",
            output_text='{"ok":true}',
            output=[],
            usage=SimpleNamespace(input_tokens=11, output_tokens=7),
        )

        response = client.invoke("system prompt", "user prompt")

        self.assertEqual(response.content, '{"ok":true}')
        self.assertEqual(response.input_tokens, 11)
        self.assertEqual(response.output_tokens, 7)
        kwargs = openai_client.responses.create.call_args.kwargs
        self.assertEqual(kwargs.get("instructions"), "system prompt")
        self.assertEqual(kwargs.get("input"), "user prompt")
        self.assertEqual(kwargs.get("model"), "gpt-5")
        self.assertEqual(kwargs.get("max_output_tokens"), 1234)
        self.assertEqual(kwargs.get("reasoning", {}).get("effort"), "minimal")
        self.assertEqual(kwargs.get("text", {}).get("verbosity"), "medium")

    def test_invoke_with_tools_parses_function_calls_from_responses_output(self):
        client, openai_client = self._client("gpt-4o")
        openai_client.responses.create.return_value = SimpleNamespace(
            model="gpt-4o",
            output_text="",
            output=[
                SimpleNamespace(
                    type="function_call",
                    id="fc_123",
                    call_id="call_123",
                    name="emit_component_artifact",
                    arguments='{"component_name":"AuthenticationService"}',
                )
            ],
            usage=SimpleNamespace(input_tokens=5, output_tokens=3),
        )

        response = client.invoke_with_tools(
            "system",
            "user",
            [
                {
                    "type": "function",
                    "function": {
                        "name": "emit_component_artifact",
                        "description": "Emit the artifact",
                        "parameters": {
                            "type": "object",
                            "properties": {"component_name": {"type": "string"}},
                            "required": ["component_name"],
                        },
                    },
                }
            ],
            tool_choice="required",
        )

        self.assertEqual(len(response.tool_calls), 1)
        self.assertEqual(response.tool_calls[0]["name"], "emit_component_artifact")
        self.assertEqual(response.tool_calls[0]["arguments"]["component_name"], "AuthenticationService")
        kwargs = openai_client.responses.create.call_args.kwargs
        self.assertEqual(kwargs.get("tool_choice"), "required")
        self.assertEqual(kwargs.get("parallel_tool_calls"), False)
        self.assertEqual(kwargs.get("tools")[0]["type"], "function")
        self.assertTrue(kwargs.get("tools")[0]["strict"])
        self.assertNotIn("function", kwargs.get("tools")[0])

    def test_invoke_with_json_schema_uses_strict_schema_format(self):
        client, openai_client = self._client("gpt-4o")
        openai_client.responses.create.return_value = SimpleNamespace(
            model="gpt-4o",
            output_text='{"component_name":"AuthenticationService","files":[]}',
            output=[],
            usage=SimpleNamespace(input_tokens=9, output_tokens=4),
        )

        response = client.invoke_with_json_schema(
            "system",
            "user",
            schema_name="developer_component_artifact",
            schema={"type": "object", "properties": {"component_name": {"type": "string"}}},
            schema_description="Developer component artifact payload",
        )

        self.assertIn("AuthenticationService", response.content)
        kwargs = openai_client.responses.create.call_args.kwargs
        self.assertEqual(kwargs.get("text", {}).get("format", {}).get("type"), "json_schema")
        self.assertTrue(kwargs.get("text", {}).get("format", {}).get("strict"))
        self.assertEqual(kwargs.get("text", {}).get("format", {}).get("name"), "developer_component_artifact")


if __name__ == "__main__":
    unittest.main()
