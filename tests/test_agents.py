from app.agents import Copilot

SOURCE = {
    "id": "et-38:0",
    "law": "BOE-A-2015-11430",
    "law_name": "Estatuto de los Trabajadores",
    "article": "a38",
    "label": "Artículo 38",
    "title": "Artículo 38. Vacaciones anuales.",
    "text": "En ningún caso la duración será inferior a treinta días naturales.",
    "url": "https://www.boe.es/buscar/act.php?id=BOE-A-2015-11430#a38",
    "effective": "20200101",
    "fetched": "2026-11-15",
}
GOOD = {
    "claims": [{"source_id": "et-38:0", "quote": SOURCE["text"]}],
    "insufficient": False,
}
EMPTY = {"claims": [], "insufficient": True}


class FakeModel:
    """Devuelve primero el plan y después, en orden, las selecciones dadas."""

    def __init__(self, law=None, drafts=()):
        self.answers = [{"query": "vacaciones", "law": law, "tool": None}, *drafts]
        self.calls = 0

    async def json(self, system, user, schema=None):
        self.calls += 1
        return self.answers.pop(0), {"input_tokens": 1, "output_tokens": 1}


class FakeRetriever:
    def __init__(self, found):
        self.found = found
        self.laws = []

    async def search(self, query, rerank=True, law=None, mode="hybrid"):
        self.laws.append(law)
        return self.found(law)

    async def log(self, *args):
        pass


async def run(copilot):
    events = [e async for e in copilot.events("¿Cuántos días de vacaciones tengo?")]
    return [e["step"] for e in events if e["type"] == "step"], events[-1]


async def test_grounded_answer_follows_the_whole_graph():
    copilot = Copilot(FakeRetriever(lambda law: [SOURCE]), FakeModel(drafts=[GOOD]))
    steps, answer = await run(copilot)
    assert steps == ["planificar", "herramientas", "buscar", "seleccionar", "verificar"]
    assert answer["status"] == "grounded"
    assert answer["claims"][0]["label"] == "Artículo 38"
    assert len(answer["usage"]) == 2


async def test_without_passages_the_model_is_not_asked_to_select():
    model = FakeModel()
    copilot = Copilot(FakeRetriever(lambda law: []), model)
    steps, answer = await run(copilot)
    assert "seleccionar" not in steps
    assert answer["status"] == "insufficient"
    assert model.calls == 1


async def test_a_wrong_law_filter_is_retried_once_without_it():
    retriever = FakeRetriever(lambda law: [] if law else [SOURCE])
    copilot = Copilot(retriever, FakeModel(law="BOE-A-1995-24292", drafts=[GOOD]))
    steps, answer = await run(copilot)
    assert retriever.laws == ["BOE-A-1995-24292", None]
    assert steps.count("buscar") == 2 and "ampliar" in steps
    assert answer["status"] == "grounded"


async def test_the_search_is_widened_only_once():
    retriever = FakeRetriever(lambda law: [SOURCE])
    model = FakeModel(law="BOE-A-2015-11430", drafts=[EMPTY, EMPTY])
    steps, answer = await run(Copilot(retriever, model))
    assert retriever.laws == ["BOE-A-2015-11430", None]
    assert answer["status"] == "insufficient"
