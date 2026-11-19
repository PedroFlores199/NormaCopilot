from dataclasses import replace
import json
from fastapi.testclient import TestClient
import pytest
import app.main
from app.agents import Copilot
from app.corpus import LAWS, Passage, save_snapshot
from tests.test_agents import GOOD, SOURCE, FakeModel, FakeRetriever

# Sin «with», TestClient no ejecuta el arranque, que necesita PostgreSQL.
client = TestClient(app.main.app)


def events(response):
    return [
        json.loads(line[6:])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


@pytest.fixture
def fake_copilot(monkeypatch):
    copilot = Copilot(FakeRetriever(lambda law: [SOURCE]), FakeModel(drafts=[GOOD]))
    monkeypatch.setattr(app.main, "copilot", copilot)


def test_personal_data_is_rejected_before_reaching_the_model():
    response = client.post("/api/ask", json={"question": "Mi DNI es 12345678Z, ¿y?"})
    assert response.status_code == 422
    assert "DNI" in response.json()["detail"]


def test_too_long_questions_are_rejected():
    limit = app.main.settings.max_question_length
    response = client.post("/api/ask", json={"question": "x" * (limit + 1)})
    assert response.status_code == 422


def test_answer_is_streamed_step_by_step(fake_copilot):
    question = "¿Qué pasa si el trabajador ignora las instrucciones de seguridad?"
    response = client.post("/api/ask", json={"question": question})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    received = events(response)
    assert [e["step"] for e in received if e["type"] == "step"][-1] == "verificar"
    assert received[-1]["type"] == "answer"
    assert received[-1]["claims"][0]["article"] == "a38"


def test_model_failures_reach_the_user_as_a_generic_error(monkeypatch):
    class BrokenModel:
        async def json(self, *args, **kwargs):
            raise RuntimeError("Ollama no responde")

    broken = Copilot(FakeRetriever(lambda law: [SOURCE]), BrokenModel())
    monkeypatch.setattr(app.main, "copilot", broken)
    response = client.post(
        "/api/ask", json={"question": "¿Cuántos días de vacaciones?"}
    )
    assert events(response) == [
        {
            "type": "error",
            "message": "No se ha podido consultar el modelo. Comprueba su disponibilidad y vuelve a intentarlo.",
        }
    ]


def test_deadline_tool():
    body = {
        "start": "2026-11-13",
        "days": 2,
        "business": True,
        "holidays": ["2026-11-16"],
    }
    assert client.post("/api/tools/deadline", json=body).json()["date"] == "2026-11-18"


async def test_weekly_update_only_reembeds_laws_whose_text_changed(
    tmp_path, monkeypatch
):
    def passages(law, text):
        return [
            Passage(f"{law}:a1:0:0", law, law, "a1", "T", "2025", "x", text, "u", text)
        ]

    save_snapshot(tmp_path, [p for law in LAWS for p in passages(law, "texto")])
    changed = next(iter(LAWS))

    async def download(law, folder):
        fresh = passages(law, "nuevo" if law == changed else "texto")
        return [replace(p, fetched="hoy") for p in fresh]

    class Recorder:
        laws = []

        async def replace_law(self, items):
            self.laws.append(items[0].law)

    monkeypatch.setattr(app.main.settings, "data_dir", tmp_path)
    monkeypatch.setattr(app.main, "download_law", download)
    monkeypatch.setattr(app.main, "retriever", Recorder())
    assert await app.main.update_corpus() == len(LAWS)
    assert app.main.retriever.laws == [changed]
