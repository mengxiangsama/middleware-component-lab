"""Verify embedded product ranking and description snippets with Tantivy."""

from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import re

import tantivy


def create_index(index_path):
    builder = tantivy.SchemaBuilder()
    builder.add_text_field("sku", stored=True, tokenizer_name="raw")
    builder.add_text_field("title", stored=True)
    builder.add_text_field("description", stored=True)
    schema = builder.build()

    index = tantivy.Index(schema, path=str(index_path))
    writer = index.writer()
    writer.add_document(tantivy.Document(
        sku="bottle-01", title="Steel bottle", description="Insulated container for local deliveries."
    ))
    writer.add_document(tantivy.Document(
        sku="carrier-02", title="Thermal carrier", description="Steel shell for cold storage."
    ))
    writer.add_document(tantivy.Document(
        sku="rack-03", title="Plastic rack", description="Organizer for small parcels."
    ))
    writer.commit()
    writer.wait_merging_threads()
    index.reload()
    return index, schema


def title_term(schema, keyword):
    """One English catalog term, never a query-language expression."""
    if not isinstance(keyword, str) or not re.fullmatch(r"[A-Za-z0-9]{1,32}", keyword):
        raise ValueError("expected one ASCII alphanumeric term")
    return tantivy.Query.term_query(schema, "title", keyword.lower())


def ranked_documents(searcher, query):
    return [searcher.doc(address) for _, address in searcher.search(query, limit=10).hits]


def verify(index_path):
    index, schema = create_index(index_path)
    searcher = index.searcher()
    fields = ["title", "description"]
    by_title = index.parse_query("steel", fields, field_boosts={"title": 6.0, "description": 1.0})
    by_description = index.parse_query("steel", fields, field_boosts={"title": 1.0, "description": 6.0})

    title_results = [document.get_first("sku") for document in ranked_documents(searcher, by_title)]
    description_docs = ranked_documents(searcher, by_description)
    description_results = [document.get_first("sku") for document in description_docs]
    if title_results != ["bottle-01", "carrier-02"] or description_results != ["carrier-02", "bottle-01"]:
        raise AssertionError(f"Unexpected orders: title={title_results}; description={description_results}")

    generator = tantivy.SnippetGenerator.create(searcher, by_description, schema, "description")
    snippet = generator.snippet_from_doc(description_docs[0]).to_html()
    expected = "<b>Steel</b> shell for cold storage"
    if snippet != expected:
        raise AssertionError(f"Unexpected description snippet: {snippet!r}")

    print(f"Tantivy Python {version('tantivy')}")
    print("Title boost:", ", ".join(title_results))
    print("Description boost:", ", ".join(description_results))
    print("Description snippet:", snippet)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="tantivy-product-relevance-") as directory:
        verify(Path(directory))
