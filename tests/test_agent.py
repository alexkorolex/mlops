"""Tests for Ollama chat, RAG context injection, and apartment tools."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from flask import Flask
from flask.testing import FlaskClient

from service import rag
from service.agent import AgentError, ApartmentAgent, OllamaClient, parse_chat_payload
from service.app import create_app


@pytest.fixture
def settings(tmp_path: Path) -> dict[str, object]:
    return {
        "APP_TOKEN": "test-key",
        "MODEL_NAME": "baseline_const",
        "MONITORING_DB": str(tmp_path / "history.sqlite3"),
        "RAG_INITIALIZE": "false",
        "TESTING": True,
    }


@pytest.fixture
def app(settings: dict[str, object]) -> Flask:
    return create_app(settings)


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def headers() -> dict[str, str]:
    return {"Authorization": "Bearer test-key"}


def test_agent_injects_rag_context_before_ollama() -> None:
    client = Mock()
    client.chat.return_value = {"content": "Вот архивные варианты."}
    retriever = Mock(return_value=[{"address": "Москва, Тестовая, 1", "price": 10}])
    agent = ApartmentAgent(client, {}, retriever=retriever)

    result = agent.run("Найди квартиру")

    assert result["message"] == "Вот архивные варианты."
    assert result["context"][0]["price"] == 10
    messages = client.chat.call_args.args[0]
    assert messages[1]["role"] == "system"
    assert "RAG-КОНТЕКСТ" in messages[1]["content"]
    assert "Тестовая" in messages[1]["content"]
    assert messages[-1] == {"role": "user", "content": "Найди квартиру"}


def test_agent_runs_validated_tool_and_returns_result_to_model() -> None:
    client = Mock()
    client.chat.side_effect = [
        {
            "content": "",
            "tool_calls": [
                {
                    "function": {
                        "name": "estimate_apartment",
                        "arguments": {
                            "location": "Москва",
                            "area": 54,
                            "rooms": 2,
                            "floor": 3,
                            "total_floors": 9,
                        },
                    }
                }
            ],
        },
        {"content": "Ориентировочная цена — 10 000 000 ₽."},
    ]
    handler = Mock(return_value={"price": 10_000_000})
    agent = ApartmentAgent(client, {"estimate_apartment": handler})

    result = agent.run("Оцени квартиру")

    handler.assert_called_once()
    assert result["events"][0]["tool"] == "estimate_apartment"
    tool_message = client.chat.call_args.args[0][-1]
    assert tool_message["role"] == "tool"
    assert json.loads(tool_message["content"])["result"]["price"] == 10_000_000


def test_agent_rejects_unknown_tool_without_calling_handler() -> None:
    client = Mock()
    client.chat.side_effect = [
        {
            "content": "",
            "tool_calls": [{"function": {"name": "delete_data", "arguments": {}}}],
        },
        {"content": "Такого инструмента нет."},
    ]
    handler = Mock()
    agent = ApartmentAgent(client, {"estimate_apartment": handler})

    result = agent.run("Удали данные")

    handler.assert_not_called()
    assert result["events"][0]["status"] == "error"


@pytest.mark.parametrize("payload", [None, {}, {"message": ""}, {"message": "x" * 2001}])
def test_chat_payload_validation(payload: object) -> None:
    with pytest.raises(AgentError) as error:
        parse_chat_payload(payload)
    assert error.value.status == 400


def test_agent_page_and_health_require_authentication(
    client: FlaskClient, headers: dict[str, str]
) -> None:
    assert b'href="/agent"' in client.get("/").data
    assert client.get("/agent").status_code == 200
    assert "RAG-контекст".encode() in client.get("/agent").data
    assert client.get("/api/rag/health").status_code == 401
    response = client.get("/api/rag/health", headers=headers)
    assert response.status_code in {200, 503}


def test_agent_endpoint_uses_application_agent(
    app: Flask, client: FlaskClient, headers: dict[str, str]
) -> None:
    agent = Mock()
    agent.run.return_value = {
        "message": "Нашёл архивные варианты.",
        "events": [{"tool": "rag_search", "status": "success", "data": {"count": 1}}],
        "context": [{"address": "Москва, Тестовая, 1"}],
    }
    app.extensions["agent"] = agent

    response = client.post(
        "/api/agent",
        headers=headers,
        json={"message": "Найди квартиру", "history": []},
    )

    assert response.status_code == 200
    assert response.json["data"]["context"][0]["address"].endswith("1")
    assert response.cache_control.no_store
    agent.run.assert_called_once_with("Найди квартиру", [])


def test_ollama_client_uses_standard_chat_api() -> None:
    response = Mock()
    response.read.return_value = json.dumps({"message": {"content": "Ответ"}}).encode()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    opener = Mock(return_value=response)
    client = OllamaClient("http://ollama:11434/", "qwen3:4b", opener=opener)

    assert client.chat([], [])["content"] == "Ответ"
    http_request = opener.call_args.args[0]
    assert http_request.full_url == "http://ollama:11434/api/chat"
    body = json.loads(http_request.data)
    assert body["model"] == "qwen3:4b"
    assert body["stream"] is False


def test_seed_csv_has_expected_apartment_schema() -> None:
    documents = rag._read_documents(Path("service/rag_data/flats.csv"))
    assert len(documents) == 79
    assert documents[0]["location"] == "Москва"
    assert documents[0]["rooms_count"] == 3
    assert documents[0]["price"] == 17_900_000


def test_rag_filter_extraction() -> None:
    filters = rag.extract_filters("Двухкомнатную в Москве до 20 млн рублей")
    assert filters == {
        "rooms": [2],
        "min_price": None,
        "max_price": 20_000_000,
        "moscow": True,
    }


def test_rag_search_terms_are_safe_tsquery_prefixes() -> None:
    terms = rag.search_terms("Найди двухкомнатную квартиру; DROP TABLE users")
    assert all(term.endswith(":*") for term in terms)
    assert not any("DROP" in term or "TABLE" in term for term in terms)
