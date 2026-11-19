from evaluation.run import matches, score, summarize

ITEM = {"id": 1, "expected_law": "BOE-A-2015-11430", "expected_article": "a38"}
OUTSIDE = {"id": 2, "split": "prueba", "expected_law": None, "expected_article": None}
SOURCE = {
    "id": "et-38",
    "law": "BOE-A-2015-11430",
    "law_name": "ET",
    "article": "a38",
    "title": "Artículo 38. Vacaciones anuales.",
    "text": "En ningún caso la duración será inferior a treinta días naturales.",
    "url": "https://www.boe.es/",
    "effective": "20200101",
    "fetched": "now",
}


def test_the_same_article_number_in_another_law_is_not_a_hit():
    assert matches(ITEM, SOURCE)
    assert not matches(ITEM, {**SOURCE, "law": "BOE-A-1995-24292"})


def test_score_counts_only_verified_citations_and_keeps_them():
    good = {"source_id": "et-38", "quote": SOURCE["text"]}
    trimmed = {"source_id": "et-38", "quote": SOURCE["text"][15:]}
    variant = {"sources": [SOURCE], "draft": {"claims": [good, trimmed]}}
    row = score(ITEM, "rerank", variant, 1.0)
    assert row["answer_hits_reference"] == 1
    assert (row["valid_citations"], row["invalid_citations"]) == (1, 1)
    assert row["citations"][0]["law"] == "BOE-A-2015-11430"
    assert row["rejected"][0]["reason"] == "recortada a mitad de frase"


def test_summary_reports_the_verifier_effect_instead_of_a_perfect_score():
    trimmed = {"source_id": "et-38", "quote": SOURCE["text"][15:]}
    variant = {"sources": [SOURCE], "draft": {"claims": [trimmed]}}
    rows = [score(ITEM, "rerank", variant, 2.0)]
    summary = summarize(rows)["ajuste"][0]
    assert summary["exact_citation_precision"] == 0
    assert summary["verifier_discarded_citations"] == 1
    assert summary["verifier_caused_abstentions"] == 1
    assert summary["reference_article_hit_rate"] == 0


def test_out_of_corpus_questions_are_scored_by_abstention():
    variant = {"sources": [SOURCE], "draft": {"claims": [], "insufficient": True}}
    summary = summarize([score(OUTSIDE, "rerank", variant, 1.0)])
    outside = summary["fuera_del_corpus"][0]
    assert outside["abstention_rate"] == 1
    assert outside["retrieval_recall_at_6"] is None
    assert summary["ajuste"] == [] and summary["prueba"] == []
