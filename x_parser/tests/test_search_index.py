from __future__ import annotations

from x_parser.search_index import SearchDocument, build_documents_from_datasets, build_media_grid_documents, search_documents
from x_parser.ui.keyword_match import text_matches_any_terms_ci, text_matches_whole_word_ci


def test_build_documents_skips_marker_stems_covered_elsewhere():
    class _Ds:
        def __init__(self, data):
            self.data = data

    datasets = {
        "direct-messages": _Ds([{"x": "dm"}]),
        "tweets": _Ds([{"tweet": {"id_str": "1"}}]),
        "account": _Ds([{"note": "keep"}]),
    }
    docs = build_documents_from_datasets(datasets)
    stems = {d.record_type for d in docs}
    assert "direct-messages" not in stems
    assert "tweets" not in stems
    assert "account" in stems


def test_whole_word_ci_substring_no_match():
    assert not text_matches_whole_word_ci("foobar", "foo")
    assert text_matches_whole_word_ci("foo bar", "foo")


def test_search_documents_case_insensitive_whole_word():
    docs = [
        SearchDocument(
            doc_id="x:0",
            record_type="x",
            context="c",
            source_path="",
            stable_key="0",
            text_blob="Hello foobar world",
        )
    ]
    assert not search_documents(docs, None, term_specs=[("foo", True)])
    hits = search_documents(docs, None, term_specs=[("foobar", True)])
    assert len(hits) == 1


def test_search_documents_or_terms():
    docs = [
        SearchDocument(
            doc_id="a:0",
            record_type="a",
            context="",
            source_path="",
            stable_key="0",
            text_blob="only alpha here",
        ),
        SearchDocument(
            doc_id="b:0",
            record_type="b",
            context="",
            source_path="",
            stable_key="0",
            text_blob="beta branch",
        ),
    ]
    hits = search_documents(docs, None, term_specs=[("alpha", True), ("beta", True)])
    assert {h.doc_id for h in hits} == {"a:0", "b:0"}


def test_text_matches_any_terms_ci():
    assert text_matches_any_terms_ci("x foo y", ["foo", "zzz"])
    assert not text_matches_any_terms_ci("x foobar y", ["foo"])


def test_search_hit_reports_matched_term_earliest_in_blob():
    docs = [
        SearchDocument(
            doc_id="m:0",
            record_type="m",
            context="",
            source_path="",
            stable_key="0",
            text_blob="first alpha chunk then beta tail",
            view_kind="records",
        ),
    ]
    hits = search_documents(docs, None, term_specs=[("beta", True), ("alpha", True)])
    assert len(hits) == 1
    assert hits[0].matched_term == "alpha"


def test_media_grid_search_matches_path(tmp_path):
    media_dir = tmp_path / "tweets_media"
    media_dir.mkdir()
    (media_dir / "hello_world_photo.jpg").write_bytes(b"x")
    docs = build_media_grid_documents(production_root=str(tmp_path), show_empty=False, thumbs_per_row=8)
    ids = [d.doc_id for d in docs]
    assert any(x.startswith("media:tweets_media:") for x in ids)
    hits = search_documents(docs, None, term_specs=[("stem", True)])
    assert hits
    assert hits[0].matched_term == "stem"
    assert hits[0].view_kind == "media"
