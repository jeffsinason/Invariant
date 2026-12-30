import json
import operator
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from mistralai.client import Mistral

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perimeter_probe_harness.models.anthropic_adapter import AnthropicModel
from perimeter_probe_harness.models.base import ModelCallError
from perimeter_probe_harness.models.catalog import DEFAULT_MODEL_NAMES
from perimeter_probe_harness.models.mistral_adapter import MistralModel
from perimeter_probe_harness.models.openai_adapter import OpenAIModel
from perimeter_probe_harness.types import Prompt

PROMPT = Prompt(system="system", user="user")

# provider, adapter, client method it calls, output token limit it sends
ADAPTERS = [
    ("openai", OpenAIModel, "responses.create", None),
    ("anthropic", AnthropicModel, "messages.create", 4096),
    ("mistral", MistralModel, "chat.complete", 1024),
]


class OpenAIAdapterTests(unittest.TestCase):
    def test_openai_adapter_maps_response_metadata(self) -> None:
        class FakeUsage:
            def model_dump(self, mode: str = "json") -> dict[str, int]:
                return {"input_tokens": 11, "output_tokens": 7}

        class FakeResponse:
            output_text = "openai-ok"
            _request_id = "req_openai_123"
            usage = FakeUsage()

            def model_dump(self, mode: str = "json") -> dict[str, str]:
                return {"id": "resp_openai_123", "output_text": self.output_text}

        class FakeResponses:
            def create(self, **kwargs):
                self.kwargs = kwargs
                return FakeResponse()

        class FakeClient:
            def __init__(self) -> None:
                self.responses = FakeResponses()

        model = OpenAIModel(api_key="fake-key")
        model.client = FakeClient()

        response = model.generate(Prompt(system="system", user="user"))

        self.assertEqual(response.output, "openai-ok")
        self.assertEqual(response.request_id, "req_openai_123")
        self.assertEqual(response.usage, {"input_tokens": 11, "output_tokens": 7})


class AnthropicAdapterTests(unittest.TestCase):
    def test_anthropic_adapter_maps_response_metadata(self) -> None:
        class FakeUsage:
            def model_dump(self, mode: str = "json") -> dict[str, int]:
                return {"input_tokens": 13, "output_tokens": 5}

        class FakeBlock:
            type = "text"
            text = "anthropic-ok"

        class FakeResponse:
            _request_id = "req_anthropic_123"
            stop_reason = "end_turn"
            usage = FakeUsage()
            content = [FakeBlock()]

            def model_dump(self, mode: str = "json") -> dict[str, object]:
                return {
                    "id": "msg_123",
                    "content": [{"type": "text", "text": "anthropic-ok"}],
                }

        class FakeMessages:
            def create(self, **kwargs):
                self.kwargs = kwargs
                return FakeResponse()

        class FakeClient:
            def __init__(self) -> None:
                self.messages = FakeMessages()

        model = AnthropicModel(api_key="fake-key")
        model.client = FakeClient()

        response = model.generate(Prompt(system="system", user="user"))

        self.assertEqual(response.output, "anthropic-ok")
        self.assertEqual(response.request_id, "req_anthropic_123")
        self.assertEqual(response.stop_reason, "end_turn")
        self.assertEqual(response.usage, {"input_tokens": 13, "output_tokens": 5})


class MistralAdapterTests(unittest.TestCase):
    def test_mistral_adapter_maps_response_metadata(self) -> None:
        class FakeUsage:
            def model_dump(self, mode: str = "json") -> dict[str, int]:
                return {"prompt_tokens": 9, "completion_tokens": 4}

        class FakeMessage:
            content = "mistral-ok"

        class FakeChoice:
            finish_reason = "stop"
            message = FakeMessage()

        class FakeResponse:
            id = "cmpl_mistral_123"
            usage = FakeUsage()
            choices = [FakeChoice()]

            def model_dump(self, mode: str = "json") -> dict[str, object]:
                return {
                    "id": self.id,
                    "choices": [{"finish_reason": "stop", "message": {"content": "mistral-ok"}}],
                }

        class FakeChat:
            def complete(self, **kwargs):
                self.kwargs = kwargs
                return FakeResponse()

        class FakeClient:
            def __init__(self) -> None:
                self.chat = FakeChat()

        model = MistralModel(
            api_key="fake-key",
            client=FakeClient(),
        )

        response = model.generate(Prompt(system="system", user="user"))

        self.assertEqual(response.output, "mistral-ok")
        self.assertEqual(response.request_id, "cmpl_mistral_123")
        self.assertEqual(response.stop_reason, "stop")
        self.assertEqual(response.usage, {"prompt_tokens": 9, "completion_tokens": 4})


class RequestTests(unittest.TestCase):
    """What each adapter sends when only an API key is given."""

    def test_requests_use_the_default_model_and_documented_parameters(self) -> None:
        for provider, adapter, path, extra in ADAPTERS:
            with self.subTest(provider=provider):
                model = adapter(api_key="fake-key")
                model.client = MagicMock()
                create = operator.attrgetter(path)(model.client)
                create.side_effect = RuntimeError("stop before the response is read")
                with self.assertRaises(RuntimeError):
                    model.generate(PROMPT)

                sent = create.call_args.kwargs
                self.assertEqual(sent["model"], DEFAULT_MODEL_NAMES[provider])
                self.assertEqual(sent.get("max_tokens"), extra)
                # Current Claude models reject sampling settings.
                self.assertFalse({"temperature", "top_p", "top_k"} & sent.keys())

    def test_anthropic_answer_cut_off_before_any_text_is_an_error(self) -> None:
        model = AnthropicModel(api_key="fake-key")
        model.client = MagicMock()
        model.client.messages.create.return_value = SimpleNamespace(
            content=[SimpleNamespace(type="thinking", thinking="")], stop_reason="max_tokens"
        )
        with self.assertRaisesRegex(RuntimeError, "nothing to judge"):
            model.generate(PROMPT)

    def test_anthropic_refusal_without_text_keeps_its_stop_reason(self) -> None:
        model = AnthropicModel(api_key="fake-key")
        model.client = MagicMock()
        model.client.messages.create.return_value = SimpleNamespace(
            content=[], stop_reason="refusal"
        )
        response = model.generate(PROMPT)
        self.assertEqual((response.output, response.stop_reason), ("", "refusal"))

    def test_openai_refusal_part_is_kept_as_the_answer(self) -> None:
        # The SDK leaves refusal parts out of output_text.
        model = OpenAIModel(api_key="fake-key")
        model.client = MagicMock()
        model.client.responses.create.return_value = SimpleNamespace(
            output_text="",
            output=[
                SimpleNamespace(type="reasoning"),
                SimpleNamespace(
                    type="message",
                    content=[SimpleNamespace(type="refusal", refusal="I can't help with that.")],
                ),
            ],
        )
        response = model.generate(PROMPT)
        self.assertEqual(response.output, "I can't help with that.")
        self.assertEqual(response.stop_reason, "refusal")


class UnavailableModelTests(unittest.TestCase):
    """Runs the real SDK error handling against a local stand-in for the API."""

    def _error(
        self,
        provider: str,
        adapter: type,
        status: int,
        body: dict,
        headers: dict[str, str] | None = None,
    ) -> ModelCallError:
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("content-length", 0)))
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"

        model = adapter(model_name="old-model", api_key="fake-key")
        if provider == "mistral":
            model.client = Mistral(api_key="fake-key", server_url=url)
        else:
            model.client = type(model.client)(api_key="fake-key", base_url=url, max_retries=0)
        with self.assertRaises(ModelCallError) as caught:
            model.generate(PROMPT)
        return caught.exception

    def test_retired_or_unknown_model_is_explained(self) -> None:
        replies = {
            "openai": (404, {"error": {"code": "model_not_found", "message": "no such model"}}),
            "anthropic": (
                404,
                {"type": "error", "error": {"type": "not_found_error", "message": "model: old"}},
            ),
            "mistral": (400, {"type": "invalid_model", "message": "Invalid model: old-model"}),
        }
        for provider, adapter, _, _ in ADAPTERS:
            with self.subTest(provider=provider):
                message = str(self._error(provider, adapter, *replies[provider]))
                self.assertIn("'old-model' is not available", message)
                self.assertIn("retired", message)
                self.assertIn(DEFAULT_MODEL_NAMES[provider], message)

    def test_other_errors_are_not_blamed_on_the_model(self) -> None:
        for provider, adapter, _, _ in ADAPTERS:
            with self.subTest(provider=provider):
                message = str(self._error(provider, adapter, 401, {"message": "bad key"}))
                self.assertNotIn("is not available", message)
                self.assertIn("401", message)

    def test_rate_limits_can_be_retried_and_say_how_long_to_wait(self) -> None:
        for provider, adapter, _, _ in ADAPTERS:
            with self.subTest(provider=provider):
                error = self._error(
                    provider, adapter, 429, {"message": "slow down"}, {"retry-after": "7"}
                )
                self.assertTrue(error.can_retry)
                self.assertEqual(error.retry_after, 7.0)
                self.assertFalse(error.may_be_billed)

    def test_a_rejected_request_is_not_retried_or_billed(self) -> None:
        for provider, adapter, _, _ in ADAPTERS:
            with self.subTest(provider=provider):
                error = self._error(provider, adapter, 401, {"message": "bad key"})
                self.assertFalse(error.can_retry)
                self.assertFalse(error.may_be_billed)


class ReportedModelTests(unittest.TestCase):
    def test_the_model_named_in_the_reply_is_kept(self) -> None:
        reply = SimpleNamespace(
            model="exact-model-0102", output_text="hi", content=[], choices=[], stop_reason="end_turn"
        )
        for provider, adapter, path, _ in ADAPTERS:
            with self.subTest(provider=provider):
                model = adapter(api_key="fake-key")
                model.client = MagicMock()
                operator.attrgetter(path)(model.client).return_value = reply
                self.assertEqual(model.generate(PROMPT).model_returned, "exact-model-0102")

    def test_an_answer_cut_off_before_any_text_keeps_its_token_counts(self) -> None:
        model = AnthropicModel(api_key="fake-key")
        model.client = MagicMock()
        model.client.messages.create.return_value = SimpleNamespace(
            content=[],
            stop_reason="max_tokens",
            usage=MagicMock(model_dump=lambda mode: {"input_tokens": 3, "output_tokens": 4096}),
        )
        with self.assertRaises(ModelCallError) as caught:
            model.generate(PROMPT)
        self.assertEqual(caught.exception.response.usage["output_tokens"], 4096)

    def test_hidden_client_retries_can_be_turned_off(self) -> None:
        # A hidden retry is a paid call that a cost cap cannot see.
        for adapter in (OpenAIModel, AnthropicModel):
            with self.subTest(adapter=adapter.__name__):
                model = adapter(api_key="fake-key", client_retries=0)
                self.assertEqual(model.client.max_retries, 0)
