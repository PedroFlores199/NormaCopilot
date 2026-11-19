"""Evalúa la recuperación y las citas con el conjunto de preguntas de referencia.

    PYTHONPATH=. python evaluation/run.py [--output evaluation/results.json]

Necesita PostgreSQL con el corpus indexado y el modelo de Ollama. El fichero de
salida sirve de punto de control: si se corta, se reanuda donde se quedó.
"""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import time
from app.agents import Copilot
from app.config import settings
from app.guardrails import verify_claims
from app.retrieval import Retriever

SCHEMA = 3
# Líneas base de una sola vía, la híbrida y la híbrida con reordenación.
CONFIGURATIONS = {
    "vector": {"mode": "vector", "rerank": False},
    "lexical": {"mode": "lexical", "rerank": False},
    "hybrid": {"mode": "hybrid", "rerank": False},
    "rerank": {"mode": "hybrid", "rerank": True},
}


def matches(item: dict, citation: dict) -> bool:
    """La cita o el pasaje son del artículo esperado y también de la norma."""
    return (
        citation.get("law") == item["expected_law"]
        and citation.get("article") == item["expected_article"]
    )


def score(item: dict, configuration: str, variant: dict, seconds: float) -> dict:
    claims = variant["draft"].get("claims", [])
    valid, rejected = verify_claims(claims, variant["sources"])
    model_abstained = bool(variant["draft"].get("insufficient")) or not claims
    # Las preguntas fuera del corpus no tienen artículo esperado: en ellas lo
    # correcto es abstenerse.
    in_corpus = item["expected_article"] is not None
    return {
        "question_id": item["id"],
        "split": item.get("split", "ajuste"),
        "in_corpus": in_corpus,
        "configuration": configuration,
        "retrieval_recall_at_6": int(any(matches(item, p) for p in variant["sources"]))
        if in_corpus
        else None,
        "raw_claims": len(claims),
        "valid_citations": len(valid),
        "invalid_citations": len(rejected),
        # Lo que ve el usuario: solo cuentan las citas que pasan el verificador.
        "answer_hits_reference": int(any(matches(item, c) for c in valid))
        if in_corpus
        else None,
        "model_abstained": model_abstained,
        "abstained": model_abstained or not valid,
        "seconds": round(seconds, 3),
        "citations": [
            {key: c[key] for key in ("law", "article", "source_id", "text")}
            for c in valid
        ],
        "rejected": rejected,
    }


def rate(group: list[dict], key: str) -> float | None:
    values = [r[key] for r in group if r[key] is not None]
    return round(sum(values) / len(values), 4) if values else None


def summarize_group(rows: list[dict]) -> list[dict]:
    output = []
    for name in CONFIGURATIONS:
        group = [r for r in rows if r["configuration"] == name]
        if not group:
            continue
        claims = sum(r["raw_claims"] for r in group)
        output.append(
            {
                "configuration": name,
                "questions": len(group),
                "retrieval_recall_at_6": rate(group, "retrieval_recall_at_6"),
                # Precisión literal de lo que propone el modelo, antes de verificar.
                "exact_citation_precision": round(
                    sum(r["valid_citations"] for r in group) / claims, 4
                )
                if claims
                else None,
                "reference_article_hit_rate": rate(group, "answer_hits_reference"),
                "abstention_rate": rate(group, "abstained"),
                # Efecto del verificador: citas que descarta y abstenciones que
                # provoca. Tras verificar, la precisión literal es 1 por definición.
                "verifier_discarded_citations": sum(
                    r["invalid_citations"] for r in group
                ),
                "verifier_caused_abstentions": sum(
                    r["abstained"] and not r["model_abstained"] for r in group
                ),
                "median_seconds": statistics.median(r["seconds"] for r in group),
            }
        )
    return output


def summarize(rows: list[dict]) -> dict:
    """Por separado: las preguntas con las que se ajustaron los pesos, las que
    se escribieron después y no se han usado para ajustar, y las de fuera del
    corpus, en las que el acierto es abstenerse."""
    groups = {
        "ajuste": lambda r: r["in_corpus"] and r["split"] == "ajuste",
        "prueba": lambda r: r["in_corpus"] and r["split"] == "prueba",
        "fuera_del_corpus": lambda r: not r["in_corpus"],
    }
    return {
        name: summarize_group([r for r in rows if keep(r)])
        for name, keep in groups.items()
    }


async def run(output_path: Path, questions_path: Path):
    questions = json.loads(questions_path.read_text())
    rows = []
    if output_path.exists():
        previous = json.loads(output_path.read_text())
        if previous.get("schema") != SCHEMA:
            raise SystemExit(
                f"{output_path} es de otra versión de la evaluación; "
                "usa otro --output para una medición nueva."
            )
        rows = previous["rows"]
    done = {r["question_id"] for r in rows}
    retriever = Retriever()
    await retriever.open()
    copilot = Copilot(retriever)
    try:
        for item in questions:
            if item["id"] in done:
                continue
            started = time.perf_counter()
            state = {"question": item["question"]}
            state.update(await copilot.plan(state))
            plan_seconds = time.perf_counter() - started
            for name, options in CONFIGURATIONS.items():
                started = time.perf_counter()
                variant = {**state, **options}
                variant.update(await copilot.retrieve(variant))
                variant.update(await copilot.write(variant))
                row = score(item, name, variant, time.perf_counter() - started)
                rows.append({**row, "plan_seconds": round(plan_seconds, 3)})
            output = {
                "schema": SCHEMA,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "model": settings.model,
                "embedding_model": settings.embedding_model,
                "corpus": "BOE consolidated snapshot; see data manifests",
                "method": "authored questions with article references; deterministic "
                "exact-quote and sentence-boundary checks, not expert legal "
                "assessment or RAGAS semantic scoring",
                "rows": rows,
                "summary": summarize(rows),
            }
            output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2))
            print("Evaluated", item["id"], "/", len(questions), flush=True)
    finally:
        await retriever.pool.close()


if __name__ == "__main__":
    folder = Path(__file__).parent
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=folder / "results.json")
    parser.add_argument("--questions", type=Path, default=folder / "questions.json")
    args = parser.parse_args()
    asyncio.run(run(args.output, args.questions))
