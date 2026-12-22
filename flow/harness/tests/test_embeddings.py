import json
from unittest.mock import patch

import httpx
import pytest

from flow_harness.model.embeddings import embed
from flow_harness.model.errors import ProviderError


@pytest.fixture(autouse=True)
def _waits(monkeypatch):
	"""The waits between tries, not slept."""
	waits = []
	monkeypatch.setattr("flow_harness.model.embeddings.time.sleep", waits.append)
	return waits


def _served(answer):
	"""httpx's client answered by `answer(request)`; the requests sent are kept."""
	sent = []

	def handler(request):
		sent.append(request)
		return answer(request)

	client = httpx.Client
	return sent, patch.object(
		httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(handler))
	)


def _vectors(request):
	texts = json.loads(request.content)["input"]
	# out of order, as a provider may send them
	data = [{"index": i, "embedding": [float(i)]} for i in reversed(range(len(texts)))]
	return httpx.Response(200, json={"data": data})


def test_each_provider_embeds_at_its_address_and_the_vectors_come_back_in_order():
	sent, served = _served(_vectors)
	with served:
		for name, kwargs in (
			("openai/text-embedding-3-small", {}),
			("mistral/mistral-embed", {}),
			("ollama/nomic-embed-text", {"api_base": "http://box.test:11434/api"}),
			("grove/openai/text-embedding-3-small", {"api_base": "https://ai.example.com/"}),
			("acme/e5", {"api": "chat_completions", "api_base": "https://gw.test/v1/embeddings"}),
			("acme/e5", {"api": "responses", "api_base": "https://gw.test/v1"}),
			# the chat's whole address as the base, as chats take it
			("acme/e5", {"api": "chat_completions", "api_base": "https://gw.test/v1/chat/completions"}),
			("acme/e5", {"api": "responses", "api_base": "https://gw.test/v1/responses/"}),
			# Ollama under the name Frappe saves it by
			("ollama_chat/nomic-embed-text", {"api_base": "http://box.test:11434"}),
		):
			assert embed(name, ["a", "b"], api_key=" key\n", **kwargs) == [[0.0], [1.0]], name
	assert [str(request.url) for request in sent] == [
		"https://api.openai.com/v1/embeddings",
		"https://api.mistral.ai/v1/embeddings",
		"http://box.test:11434/v1/embeddings",
		"https://ai.example.com/openai/v1/embeddings",
		"https://gw.test/v1/embeddings",
		"https://gw.test/v1/embeddings",
		"https://gw.test/v1/embeddings",
		"https://gw.test/v1/embeddings",
		"http://box.test:11434/v1/embeddings",
	]
	assert {request.headers["authorization"] for request in sent} == {"Bearer key"}
	assert json.loads(sent[3].content) == {"model": "openai/text-embedding-3-small", "input": ["a", "b"]}


def test_azure_embeds_at_the_resources_address_with_its_own_key_header():
	sent, served = _served(_vectors)
	with served:
		for api_base in ("https://acme.openai.azure.com/", "https://gw.test/v1"):
			assert embed("azure/embed-x", ["a", "b"], api_key=" key\n", api_base=api_base) == [[0.0], [1.0]]
		with pytest.raises(ValueError, match="resource's URL"):
			embed("azure/embed-x", ["a"], api_key="key")
	assert [str(request.url) for request in sent] == [
		"https://acme.openai.azure.com/openai/v1/embeddings",
		"https://gw.test/v1/embeddings",
	]
	assert [request.headers["api-key"] for request in sent] == ["key", "key"]
	assert not any("authorization" in request.headers for request in sent)
	assert json.loads(sent[0].content) == {"model": "embed-x", "input": ["a", "b"]}


def test_azure_embeds_with_the_deployment_named_in_the_params():
	sent, served = _served(_vectors)
	with served:
		params = {"deployment": "prod", "dimensions": 256}
		embed("azure/embed-x", ["a"], api_key="key", api_base="https://acme.openai.azure.com", params=params)
	assert json.loads(sent[0].content) == {"model": "prod", "input": ["a"], "dimensions": 256}


def test_params_go_in_the_body_but_headers_and_timeout():
	sent, served = _served(_vectors)
	with served:
		params = {"dimensions": 256, "headers": {"X-Trace": "1"}, "timeout": 5}
		embed("openai/text-embedding-3-small", ["a"], api_key="key", params=params)
	assert json.loads(sent[0].content) == {
		"model": "text-embedding-3-small",
		"input": ["a"],
		"dimensions": 256,
	}
	assert sent[0].headers["x-trace"] == "1"


def test_gemini_embeds_on_its_own_api():
	def answer(request):
		count = len(json.loads(request.content)["requests"])
		return httpx.Response(200, json={"embeddings": [{"values": [float(i)]} for i in range(count)]})

	sent, served = _served(answer)
	with served:
		vectors = embed(
			"gemini/gemini-embedding-001", ["a", "b"], api_key="key", params={"outputDimensionality": 8}
		)
	assert vectors == [[0.0], [1.0]]
	assert str(sent[0].url) == (
		"https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:batchEmbedContents"
	)
	assert sent[0].headers["x-goog-api-key"] == "key"
	assert "authorization" not in sent[0].headers
	assert json.loads(sent[0].content)["requests"][1] == {
		"model": "models/gemini-embedding-001",
		"content": {"parts": [{"text": "b"}]},
		"outputDimensionality": 8,
	}


def test_a_refusal_is_a_provider_error_and_some_models_cannot_embed():
	_sent, served = _served(lambda request: httpx.Response(401, json={"error": {"message": "bad key"}}))
	with served, pytest.raises(ProviderError) as refused:
		embed("openai/text-embedding-3-small", ["a"], api_key="key")
	assert (refused.value.kind, refused.value.status_code, refused.value.detail) == ("auth", 401, "bad key")

	_sent, served = _served(lambda request: httpx.Response(200, json={"object": "list"}))
	with served, pytest.raises(ProviderError, match="no embeddings"):
		embed("openai/text-embedding-3-small", ["a"], api_key="key")

	def down(request):
		raise httpx.ConnectError("down")

	_sent, served = _served(down)
	with served, pytest.raises(ProviderError) as unreachable:
		embed("openai/text-embedding-3-small", ["a"], api_key="key")
	assert unreachable.value.kind == "transport"

	# the key never shows in the error
	with pytest.raises(ProviderError) as bad_key:
		embed("openai/text-embedding-3-small", ["a"], api_key="sk-ésecret")
	assert "secret" not in str(bad_key.value)

	for name, kwargs in (
		("anthropic/claude-x", {}),
		("my-server/m", {"api": "anthropic_messages", "api_base": "https://gw.test"}),
		("grove/openai/text-embedding-3-small", {}),
	):
		with pytest.raises(ValueError):
			embed(name, ["a"], api_key="key", **kwargs)


def test_a_passing_fault_is_tried_again_as_a_chats_is(_waits):
	answers = iter([httpx.Response(503), httpx.Response(429, headers={"retry-after": "3"})])
	sent, served = _served(lambda request: next(answers, None) or _vectors(request))
	with served:
		assert embed("openai/text-embedding-3-small", ["a"], api_key="key") == [[0.0]]
	assert len(sent) == 3 and _waits[1] == 3

	# a refusal is not, and a fault that stays ends after two more tries
	for status, tries in ((400, 1), (401, 1), (503, 3)):
		sent, served = _served(lambda request, status=status: httpx.Response(status))
		with served, pytest.raises(ProviderError):
			embed("openai/text-embedding-3-small", ["a"], api_key="key")
		assert len(sent) == tries, status

	# nor one that asks for a long wait, nor any when the caller asks for one try
	for headers, retries in (({"retry-after": "60"}, 2), ({}, 0)):
		sent, served = _served(lambda request, headers=headers: httpx.Response(429, headers=headers))
		with served, pytest.raises(ProviderError):
			embed("openai/text-embedding-3-small", ["a"], api_key="key", retries=retries)
		assert len(sent) == 1, headers


def test_a_provider_flow_doesnt_know_must_name_its_api():
	with pytest.raises(ValueError, match="doesn't know the provider 'bedrock'"):
		embed("bedrock/cohere.embed-v4", ["a"], api_key="key")
