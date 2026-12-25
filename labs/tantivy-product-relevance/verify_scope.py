"""Distinguish ranking, field selection and reader freshness on the same index."""
from pathlib import Path
from tempfile import TemporaryDirectory

import tantivy
from verify import create_index, ranked_documents, title_term


def expect(searcher, query, *expected):
    actual = [doc.get_first("sku") for doc in ranked_documents(searcher, query)]
    if actual != list(expected):
        raise AssertionError((actual, expected))


def replace_title(index):
    writer = index.writer()
    writer.delete_documents_by_term("sku", "bottle-01")
    writer.add_document(tantivy.Document(
        sku="bottle-01", title="Travel bottle", description="Steel exterior."
    ))
    writer.commit()
    writer.wait_merging_threads()
    index.reload()


def verify_scope(path):
    index, schema = create_index(path)
    old = index.searcher()
    boosted = index.parse_query("steel", ["title", "description"], field_boosts={"title": 6.0})
    expect(old, boosted, "bottle-01", "carrier-02")
    expect(old, index.parse_query("description:steel", ["title"]), "carrier-02")
    strict = title_term(schema, "StEeL")
    expect(old, strict, "bottle-01")
    for invalid in ("description:steel", "steel OR rack", "ste*", "", "a" * 33):
        try:
            title_term(schema, invalid)
        except ValueError:
            continue
        raise AssertionError(invalid)
    print("boosted=2 explicit-description=carrier-02 title-only=bottle-01")

    for _ in range(2):
        replace_title(index)
        current = index.searcher()
        expect(old, strict, "bottle-01")
        expect(current, strict)
        expect(current, title_term(schema, "travel"), "bottle-01")
        expect(current, title_term(schema, "rack"), "rack-03")
        docs = ranked_documents(current, boosted)
        if sorted(doc.get_first("sku") for doc in docs) != ["bottle-01", "carrier-02"]:
            raise AssertionError("lost or duplicated description match")
    print("rename and replay: old-reader steel=1 fresh-title steel=0 travel=1 both-fields steel=2")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        verify_scope(Path(folder))
