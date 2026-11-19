from datetime import datetime, timezone
import os
from uuid import uuid4
import numpy as np
import pytest
from app.corpus import Passage
from app.retrieval import Retriever, lexical_terms

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1", reason="Requires PostgreSQL with pgvector"
)


class FixedEmbeddings:
    def __init__(self):
        self.texts = []

    async def embed(self, texts):
        self.texts.extend(texts)
        vector = np.zeros(768, dtype=np.float32)
        vector[0] = 1
        return np.stack([vector for _ in texts])


@pytest.mark.asyncio
async def test_real_postgres_hybrid_search_isolates_law_and_prioritizes_terms():
    retriever = Retriever()
    retriever.embeddings = FixedEmbeddings()
    await retriever.open()
    law = "test-" + uuid4().hex

    def passage(article, text):
        return Passage(
            law + ":" + article,
            law,
            "Prueba",
            article,
            article,
            "20260101",
            datetime.now(timezone.utc).isoformat(),
            text,
            "https://www.boe.es/",
            "test",
        )

    try:
        await retriever.replace_law(
            [
                passage(
                    "vacaciones",
                    "Las vacaciones anuales comprenden treinta días naturales y son retribuidas.",
                ),
                passage(
                    "jornada",
                    "La jornada ordinaria tiene una duración máxima de cuarenta horas semanales.",
                ),
            ]
        )
        hits = await retriever.search("vacaciones anuales retribuidas", True, law)
        assert hits[0]["article"] == "vacaciones"
        # nomic-embed-text: prefijo de documento al indexar y de consulta al buscar.
        assert retriever.embeddings.texts[0].startswith("search_document: ")
        assert retriever.embeddings.texts[-1] == (
            "search_query: vacaciones anuales retribuidas"
        )
        assert all(h["law"] == law for h in hits)
        await retriever.replace_law(
            [
                passage(
                    "nueva",
                    "Este nuevo artículo sustituye todos los pasajes anteriores de esta norma de prueba.",
                )
            ]
        )
        hits = await retriever.search("nuevo artículo", True, law)
        assert {h["article"] for h in hits} == {"nueva"}
    finally:
        async with retriever.pool.connection() as connection:
            await connection.execute("DELETE FROM passages WHERE law=%s", (law,))
        await retriever.pool.close()


class TopicEmbeddings:
    """Un eje por tema: «descanso» y «vacaciones» caen en el mismo."""

    async def embed(self, texts):
        vectors = np.zeros((len(texts), 768), dtype=np.float32)
        for row, text in enumerate(texts):
            rest = any(w in text.lower() for w in ("vacaciones", "descanso"))
            vectors[row, 0 if rest else 1] = 1
        return vectors


@pytest.mark.asyncio
async def test_each_search_mode_uses_only_its_own_retrieval():
    retriever = Retriever()
    retriever.embeddings = TopicEmbeddings()
    await retriever.open()
    law = "test-" + uuid4().hex
    now = datetime.now(timezone.utc).isoformat()
    texts = {
        "vacaciones": "Las vacaciones anuales comprenden treinta días naturales.",
        "jornada": "La jornada ordinaria tiene una duración máxima de cuarenta horas.",
    }
    passages = [
        Passage(f"{law}:{k}", law, "Prueba", k, k, "20260101", now, v, "https://x", "t")
        for k, v in texts.items()
    ]
    try:
        await retriever.replace_law(passages)
        # Sin palabras en común: solo la vía vectorial lo encuentra.
        question = "¿Cuánto descanso pagado me corresponde?"
        vector = await retriever.search(question, False, law, "vector")
        assert vector[0]["article"] == "vacaciones"
        assert await retriever.search(question, False, law, "lexical") == []
        lexical = await retriever.search("jornada ordinaria", False, law, "lexical")
        assert [h["article"] for h in lexical] == ["jornada"]
        with pytest.raises(ValueError):
            await retriever.search(question, False, law, "bm25")
    finally:
        async with retriever.pool.connection() as connection:
            await connection.execute("DELETE FROM passages WHERE law=%s", (law,))
        await retriever.pool.close()


@pytest.mark.asyncio
async def test_lexical_terms_match_the_spanish_index_of_the_content():
    retriever = Retriever()
    await retriever.open()
    content = "Tres años de antigüedad dan derecho a indemnización y a jubilación."
    try:
        async with retriever.pool.connection() as connection:
            for term in lexical_terms("Años de antigüedad, indemnización, jubilación"):
                row = await (
                    await connection.execute(
                        "SELECT to_tsvector('spanish',%s) @@ websearch_to_tsquery('spanish',%s)",
                        (content, term),
                    )
                ).fetchone()
                assert row[0], term
    finally:
        await retriever.pool.close()
