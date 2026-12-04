from bookpal.extract import extract

ORDER = {f"P{i:04d}": i for i in range(1, 50)}


def chapter_out(**kw):
    base = {k: [] for k in ["new_entities", "new_aliases", "same_as", "mentions", "relationships", "facts", "supersedes"]}
    return {**base, **kw}


def ent(id, passage, aliases=()):
    return {"id": id, "type": "character", "name": id.title(), "aliases": list(aliases), "passage": passage}


def test_schema_only_allows_this_chapters_passages():
    schema = extract.chapter_schema(["P0005", "P0006"])
    fact_passages = schema["properties"]["facts"]["items"]["properties"]["passages"]
    assert fact_passages["items"]["enum"] == ["P0005", "P0006"]
    assert schema["additionalProperties"] is False


def test_merge_assigns_ids_and_revealed_at_from_earliest_cited_passage():
    reg = extract.merge(extract.empty_registry(), chapter_out(
        new_entities=[ent("stapleton", "P0010"), ent("beryl", "P0012")],
        relationships=[{"from": "stapleton", "to": "beryl", "type": "brother of", "passage": "P0012"}],
        facts=[{"kind": "claim", "text": "Beryl is his sister.", "about": ["beryl"], "passages": ["P0014", "P0011"],
                "claimed_by": "stapleton"}],
    ), chapter=1, order=ORDER)
    assert reg["entities"]["stapleton"]["revealed_at"] == 10
    assert reg["relationships"][0]["id"] == "R0001" and reg["relationships"][0]["revealed_at"] == 12
    assert reg["facts"][0]["id"] == "F0001" and reg["facts"][0]["revealed_at"] == 11
    assert reg["problems"] == []


def test_supersede_must_come_after_the_reveal():
    reg = extract.merge(extract.empty_registry(), chapter_out(
        new_entities=[ent("stapleton", "P0010"), ent("beryl", "P0012")],
        relationships=[{"from": "stapleton", "to": "beryl", "type": "brother of", "passage": "P0012"}],
    ), chapter=1, order=ORDER)
    later = extract.merge(reg, chapter_out(
        relationships=[{"from": "stapleton", "to": "beryl", "type": "husband of", "passage": "P0040"}],
        supersedes=[{"target": "R0001", "passage": "P0040", "reason": "she is his wife"}],
    ), chapter=2, order=ORDER)
    assert later["relationships"][0]["superseded_at"] == 40
    assert reg["relationships"][0]["superseded_at"] is None, "merge must not mutate the previous registry"
    bad = extract.merge(reg, chapter_out(
        supersedes=[{"target": "R0001", "passage": "P0011", "reason": "too early"}]), chapter=2, order=ORDER)
    assert bad["relationships"][0]["superseded_at"] is None
    assert any("superseded at or before" in p["problem"] for p in bad["problems"])


def test_unknown_entities_are_dropped_and_logged():
    reg = extract.merge(extract.empty_registry(), chapter_out(
        new_entities=[ent("holmes", "P0001")],
        relationships=[{"from": "holmes", "to": "moriarty", "type": "enemy of", "passage": "P0002"}],
    ), chapter=1, order=ORDER)
    assert reg["relationships"] == []
    assert any("moriarty" in p["problem"] for p in reg["problems"])


def test_registry_text_hides_superseded_items():
    reg = extract.merge(extract.empty_registry(), chapter_out(
        new_entities=[ent("stapleton", "P0010"), ent("beryl", "P0012")],
        relationships=[{"from": "stapleton", "to": "beryl", "type": "brother of", "passage": "P0012"},
                       {"from": "stapleton", "to": "beryl", "type": "husband of", "passage": "P0030"}],
        supersedes=[{"target": "R0001", "passage": "P0030", "reason": "wife"}],
    ), chapter=1, order=ORDER)
    text = extract.registry_text(reg)
    assert "husband of" in text and "brother of" not in text
