import json

import numpy as np
import pytest

from bookpal.books import get_book
from bookpal.ingest import split

HOUND = get_book("hound")
needs_hound = pytest.mark.skipif(not HOUND.passages_path.exists(), reason="run `bookpal ingest hound` first")


def test_sentence_split_keeps_abbreviations_and_initials():
    text = "Dr. Mortimer looked at Mr. Holmes. He read the letter from J. H. Stapleton, M.R.C.S. “It is late,” he said. Then he left."
    assert split.split_sentences(text) == [
        "Dr. Mortimer looked at Mr. Holmes.",
        "He read the letter from J. H. Stapleton, M.R.C.S. “It is late,” he said.",
        "Then he left.",
    ]


def test_join_lines_unwraps_and_keeps_em_dashes_tight():
    assert split.join_lines("  carry—\n  dignified, solid") == "carry—dignified, solid"
    assert split.join_lines("  the old\n  man") == "the old man"


def _units(*sizes):
    return [split._Unit(i, " ".join(["w"] * n), n) for i, n in enumerate(sizes, 1)]


def test_pack_respects_limits_and_merges_small_tail():
    groups = split.pack(_units(100, 100, 100, 30))
    sizes = [sum(u.words for u in g) for g in groups]
    assert sizes == [200, 130]          # 100+100 reaches the target; the 30-word tail merges into 100
    assert all(s <= split.MAX_WORDS for s in sizes)


def test_long_paragraph_is_cut_at_sentence_ends():
    sentence = "This is one sentence of ten words in it here."
    para = split.Paragraph(1, 1, " ".join([sentence] * 60), 600)
    units = split.units_for(para)
    assert len(units) > 1
    assert all(u.text.endswith(".") for u in units)
    assert " ".join(u.text for u in units) == para.text


@needs_hound
def test_hound_passages_are_well_formed():
    data = json.loads(HOUND.passages_path.read_text())
    chapters, passages = data["chapters"], data["passages"]
    assert [c["n"] for c in chapters] == list(range(1, 16))
    assert [p["order"] for p in passages] == list(range(1, len(passages) + 1))
    for c in chapters:
        inside = [p for p in passages if c["first_passage"] <= p["order"] <= c["last_passage"]]
        assert inside and all(p["chapter"] == c["n"] for p in inside)
    assert max(p["words"] for p in passages) <= split.MERGE_LIMIT


@needs_hound
def test_hound_split_is_reproducible():
    """Re-splitting source.txt gives exactly the committed passages (no hidden manual edits)."""
    _, _, passages, _ = split.build(HOUND.source_path.read_text(encoding="utf-8"))
    committed = json.loads(HOUND.passages_path.read_text())["passages"]
    assert [p.text for p in passages] == [p["text"] for p in committed]


@needs_hound
def test_hound_embeddings_match_passages():
    from bookpal.ingest import embed

    embed.check(HOUND)
    vectors = np.load(HOUND.embeddings_path)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-4)
