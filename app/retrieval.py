from dataclasses import asdict
import json
import re
import unicodedata
from pgvector.psycopg import register_vector_async as register_vector
from psycopg_pool import AsyncConnectionPool
from rapidfuzz.fuzz import token_set_ratio
from .config import settings
from .corpus import Passage
from .models import Embeddings


STOPWORDS = {
    "que",
    "los",
    "las",
    "del",
    "una",
    "por",
    "para",
    "con",
    "como",
    "puede",
    "cuanto",
    "cual",
    "tiene",
    "son",
    "hay",
    "trabajadores",
    "trabajador",
    "estatuto",
    "reconoce",
    "cuantos",
    "cuantas",
    "segun",
    "ley",
    "normativa",
}


def fold(word: str) -> str:
    """Minúsculas sin tildes ni diéresis; la ñ se conserva («años» ≠ «anos»)."""
    decomposed = unicodedata.normalize("NFD", word.lower())
    kept = "".join(c for c in decomposed if c not in "\u0301\u0308")
    return unicodedata.normalize("NFC", kept)


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def tokens(text: str) -> set[str]:
    """Términos normalizados para comparar pregunta y pasaje en Python."""
    folded = (fold(w) for w in words(text))
    return {t for t in folded if len(t) > 2 and t not in STOPWORDS}


def lexical_terms(text: str) -> list[str]:
    """Términos para el texto completo de PostgreSQL, tal como se escribieron.

    El contenido se indexa con to_tsvector('spanish', ...) sobre el texto
    original, así que la consulta tiene que llegar igual. El lematizador quita
    él mismo las tildes, pero no la diéresis ni la ñ, y algunos sufijos solo los
    reconoce con tilde: «jubilación» se reduce a «jubil» y «jubilacion», no.
    """
    return sorted({w for w in words(text) if len(w) > 2 and fold(w) not in STOPWORDS})


def supports_iterative_scan(version: str) -> bool:
    """pgvector añadió hnsw.iterative_scan en la 0.8.0."""
    major, minor = (int(part) for part in version.split(".")[:2])
    return (major, minor) >= (0, 8)


class Retriever:
    def __init__(self):
        self.pool = AsyncConnectionPool(
            settings.database_url, open=False, min_size=1, max_size=4
        )
        self.embeddings = Embeddings()
        self.iterative_scan = False

    async def open(self):
        await self.pool.open()
        async with self.pool.connection() as connection:
            await connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
            row = await (
                await connection.execute(
                    "SELECT extversion FROM pg_extension WHERE extname='vector'"
                )
            ).fetchone()
            self.iterative_scan = supports_iterative_scan(row[0])
            await register_vector(connection)
            await connection.execute(
                "CREATE TABLE IF NOT EXISTS passages (id text PRIMARY KEY, law text NOT NULL, article text NOT NULL, payload jsonb NOT NULL, content text NOT NULL, "
                f"embedding vector({settings.embedding_dimensions}), "
                "terms tsvector GENERATED ALWAYS AS (to_tsvector('spanish',content)) STORED)"
            )
            await connection.execute(
                "CREATE INDEX IF NOT EXISTS passages_terms ON passages USING gin(terms)"
            )
            await connection.execute(
                "CREATE INDEX IF NOT EXISTS passages_vectors ON passages USING hnsw(embedding vector_cosine_ops)"
            )
            await connection.execute(
                "CREATE TABLE IF NOT EXISTS query_runs (id text PRIMARY KEY, at timestamptz DEFAULT now(), question_hash text, latency_ms double precision, payload jsonb)"
            )

    async def replace_law(self, passages: list[Passage]):
        print(f"Embedding {passages[0].law}: {len(passages)} passages", flush=True)
        prefix = settings.embedding_document_prefix
        vectors = await self.embeddings.embed(
            [prefix + p.title + " " + p.text for p in passages]
        )
        async with self.pool.connection() as connection:
            await register_vector(connection)
            async with connection.transaction():
                await connection.execute(
                    "DELETE FROM passages WHERE law=%s", (passages[0].law,)
                )
                async with connection.cursor() as cursor:
                    await cursor.executemany(
                        "INSERT INTO passages(id,law,article,payload,content,embedding) VALUES (%s,%s,%s,%s::jsonb,%s,%s)",
                        [
                            (
                                p.id,
                                p.law,
                                p.article,
                                json.dumps(asdict(p)),
                                p.title + " " + p.text,
                                v,
                            )
                            for p, v in zip(passages, vectors, strict=True)
                        ],
                    )

    async def count(self):
        async with self.pool.connection() as c:
            row = await (await c.execute("SELECT count(*) FROM passages")).fetchone()
            return row[0]

    async def search(
        self,
        question: str,
        rerank: bool = True,
        law: str | None = None,
        mode: str = "hybrid",
    ):
        """Pasajes para la pregunta. mode="vector" o "lexical" usa una sola vía
        (líneas base de la evaluación); "hybrid" fusiona las dos con RRF."""
        if mode not in ("hybrid", "vector", "lexical"):
            raise ValueError("Modo de búsqueda desconocido")
        semantic, lexical = [], []
        async with self.pool.connection() as connection:
            if mode != "lexical":
                query = settings.embedding_query_prefix + question
                vector = (await self.embeddings.embed([query]))[0]
                await register_vector(connection)
                if law and self.iterative_scan:
                    # HNSW filtra después de recorrer el índice: con WHERE law
                    # puede devolver menos de 30 filas. Con el recorrido
                    # iterativo sigue buscando hasta completarlas, en orden.
                    await connection.execute(
                        "SET LOCAL hnsw.iterative_scan = strict_order"
                    )
                condition = " WHERE law=%s" if law else ""
                params = (vector, law) if law else (vector,)
                semantic = await (
                    await connection.execute(
                        "SELECT payload,1-(embedding <=> %s) AS score FROM passages"
                        + condition
                        + " ORDER BY embedding <=> %s LIMIT 30",
                        params + (vector,),
                    )
                ).fetchall()
            if mode != "vector":
                keywords = " OR ".join(lexical_terms(question)) or question
                clause = " AND law=%s" if law else ""
                lexical = await (
                    await connection.execute(
                        "SELECT payload,ts_rank_cd(terms,websearch_to_tsquery('spanish',%s)) AS score FROM passages WHERE terms @@ websearch_to_tsquery('spanish',%s)"
                        + clause
                        + " ORDER BY score DESC LIMIT 30",
                        (keywords, keywords) + ((law,) if law else ()),
                    )
                ).fetchall()
        scores, passages = {}, {}
        for result, weight in [(semantic, 1.0), (lexical, 1.3)]:
            for rank, (p, _) in enumerate(result):
                passages[p["id"]] = p
                scores[p["id"]] = scores.get(p["id"], 0) + weight / (60 + rank + 1)
        ranked = sorted(scores, key=scores.get, reverse=True)[:24]
        if rerank:
            query_tokens = tokens(question)
            ranked.sort(
                key=lambda key: (
                    0.45 * scores[key] * 30
                    + 0.35
                    * len(query_tokens & tokens(passages[key]["text"]))
                    / max(len(query_tokens), 1)
                    + 0.2 * token_set_ratio(question, passages[key]["title"]) / 100
                ),
                reverse=True,
            )
        return [dict(passages[key], score=round(scores[key], 6)) for key in ranked[:6]]

    async def log(self, identifier, question_hash, latency, payload):
        async with self.pool.connection() as c:
            await c.execute(
                "INSERT INTO query_runs(id,question_hash,latency_ms,payload) VALUES (%s,%s,%s,%s::jsonb)",
                (identifier, question_hash, latency, json.dumps(payload)),
            )
