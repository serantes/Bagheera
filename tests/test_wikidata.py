"""Tests for the Wikidata client of bagheerainfo (no network)."""
import pytest

from bagheerainfo.core.entities import Entity
from bagheerainfo.core.wikidata import (
    apply_item, entity_links, get_item, search_items)

ITEM = {
    "entities": {"Q456": {
        "labels": {"en": {"value": "Arthur C. Clarke"},
                   "es": {"value": "Arthur C. Clarke"}},
        "descriptions": {"en": {"value": "British science fiction writer"}},
        "aliases": {"en": [{"value": "Arthur Charles Clarke"},
                           {"value": "Charles Willis"}]},
        "claims": {
            "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
            "P1233": [{"mainsnak": {"datavalue": {"value": "1"}}}],
            "P856": [{"mainsnak": {"datavalue": {
                "value": "https://clarkefoundation.org"}}}],
        },
        "sitelinks": {"enwiki": {"title": "Arthur C. Clarke"},
                      "glwiki": {"title": "Arthur C. Clarke"}},
    }},
}


def test_search_items_keeps_items_only():
    asked = []

    def fetch(params):
        asked.append(params)
        return {"search": [
            {"id": "Q456", "label": "Arthur C. Clarke", "description": "writer"},
            {"id": "P31", "label": "instance of"},
        ]}

    found = search_items("Arthur Clarke", ["gl", "en"], fetch=fetch)
    assert found == [{"id": "Q456", "label": "Arthur C. Clarke",
                      "description": "writer"}]
    assert asked[0]["language"] == "gl"
    assert search_items("  ", fetch=fetch) == []


def test_get_and_apply_item():
    item = get_item("Q456", ["es", "en", "gl"], fetch=lambda params: ITEM)
    assert item.label == "Arthur C. Clarke"
    assert item.description == "British science fiction writer"
    assert item.names == ["Arthur C. Clarke", "Arthur Charles Clarke",
                          "Charles Willis"]
    assert item.kind == "person"
    assert item.sitelinks == {"en": "Arthur C. Clarke", "gl": "Arthur C. Clarke"}
    assert item.ids == {"isfdb": "1", "website": "https://clarkefoundation.org"}
    with pytest.raises(ValueError):
        get_item("456", fetch=lambda params: ITEM)

    entity = Entity(id="c1", name="Arthur C. Clarke", aliases=["Arthur Clarke"])
    apply_item(entity, item)
    assert entity.kind == "person"
    assert entity.aliases == ["Arthur Clarke"]
    assert entity.imported == {"wikidata": ["Arthur Charles Clarke",
                                            "Charles Willis"]}
    assert entity.ids["wikidata"] == "Q456"
    links = dict(entity_links(entity, ["gl", "en"]))
    assert links["Wikipedia (gl)"] == "https://gl.wikipedia.org/wiki/Arthur_C._Clarke"
    assert links["Wikidata"] == "https://www.wikidata.org/wiki/Q456"
    assert links["ISFDB"] == "https://www.isfdb.org/cgi-bin/ea.cgi?1"
    assert links["clarkefoundation.org"] == "https://clarkefoundation.org"
