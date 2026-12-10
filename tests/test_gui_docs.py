"""Tests for the GUI documentation helpers and request models."""

from pathlib import Path

from blinker_redact.gui import (
    ENTITY_EXAMPLES,
    ENTITY_INFO,
    BatchConfigModel,
    _add_heading_ids,
    _doc_description,
    _doc_summary,
    _docs_catalog,
    _rewrite_doc_images,
    _rewrite_doc_links,
)


def test_entity_examples_cover_all_entities() -> None:
    assert set(ENTITY_EXAMPLES) == set(ENTITY_INFO)
    assert all(ENTITY_EXAMPLES.values())


def test_doc_description_skips_headings_and_lists() -> None:
    text = (
        "# Title\n\n"
        "## Requirements\n\n"
        "- Python 3.12 (managed by uv; do not install\n"
        "  packages globally).\n\n"
        "This is the introduction paragraph.\n"
    )
    assert _doc_description(text) == "This is the introduction paragraph."


def test_add_heading_ids_are_unique() -> None:
    html = _add_heading_ids("<h2>Same title</h2><h2>Same title</h2>")
    assert 'id="same-title"' in html
    assert 'id="same-title-2"' in html


def test_rewrite_doc_links_maps_relative_markdown() -> None:
    catalog = {
        "profiles": Path("profiles.md"),
        "adr/ADR-001-python-core": Path("adr/ADR-001-python-core.md"),
    }
    html = (
        '<a href="profiles.md#thresholds">Profiles</a>'
        '<a href="adr/ADR-001-python-core.md">ADR</a>'
        '<a href="https://example.com/doc.md">External</a>'
    )
    rewritten = _rewrite_doc_links(html, "getting-started", catalog)
    assert 'data-doc="profiles"' in rewritten
    assert 'data-fragment="thresholds"' in rewritten
    assert 'data-doc="adr/ADR-001-python-core"' in rewritten
    assert 'href="https://example.com/doc.md"' in rewritten


def test_rewrite_doc_images_maps_readme_and_page_assets() -> None:
    readme = '<img src="docs/images/gui-profiles.png" alt="Profiles">'
    page = '<img src="images/gui-batch-filters.png" alt="Batch">'
    external = '<img src="https://example.com/shot.png" alt="External">'

    assert 'src="/docs-images/gui-profiles.png"' in _rewrite_doc_images(readme, "readme")
    assert 'src="/docs-images/gui-batch-filters.png"' in _rewrite_doc_images(
        page, "web-gui"
    )
    assert _rewrite_doc_images(external, "web-gui") == external


def test_docs_catalog_contains_guides_and_adrs() -> None:
    catalog = _docs_catalog()
    assert "profiles" in catalog
    assert "adr/ADR-001-python-core" in catalog
    summary = _doc_summary("profiles", catalog["profiles"])
    assert summary["title"] == "Profiles"
    assert summary["description"]


def test_batch_config_model_forwards_regex_filters() -> None:
    config = BatchConfigModel(
        input_dir="in",
        output_dir="out",
        include_regex=r"^scan-\d{4}\.pdf$",
        exclude_regex="(?i)backup",
    )
    assert config.include_regex == r"^scan-\d{4}\.pdf$"
    assert config.exclude_regex == "(?i)backup"
