"""Decoding of the Baloo term lists (DocTermsCodec)."""
import pytest

from bagheerasearch.tools.baloo_tools.baloo_tools import (
    fold_text, get_mime_type_baloo_name)
from bagheerasearch.tools.baloo_tools import baloo_tools as bt

# A real docxatrrterms value, shortened: comment words, the rating and the
# tags. A term that starts with the previous one is stored as the suffix only,
# ended by \x01: b"Cdetail\x00ed\x01" holds b"Cdetail" and b"Cdetailed".
XATTR_VALUE = (
    b"C2\x00.5\x01Caward\x00Cdetail\x00ed\x01Cwoman\x00R7\x00"
    b"TAG-AI\x00/AIg\x01TAG-AI/Result/Mayor issues\x00TAG-Classified\x00"
    b"TAG-Juan\x00ito\x01TAai\x00g\x01TAclassified\x00")


def test_split_baloo_terms_rebuilds_suffixes():
    assert bt.split_baloo_terms(b"TAG-AI\x00/AIg\x01TAx\x00") == [
        b"TAG-AI", b"TAG-AI/AIg", b"TAx"]


def test_split_baloo_terms_chains_suffixes():
    assert bt.split_baloo_terms(b"a\x00b\x01c\x01d\x00") == [
        b"a", b"ab", b"abc", b"d"]


def test_split_baloo_terms_handles_text_and_empty_values():
    assert bt.split_baloo_terms("x\x00y\x01") == ["x", "xy"]
    assert bt.split_baloo_terms(b"") == []


def test_parse_xattr_terms_keeps_the_rating_after_comments():
    tags, rating, comments = bt._parse_xattr_terms.__wrapped__(XATTR_VALUE)
    assert rating == 7
    assert comments == ("2", "2.5", "award", "detail", "detailed", "woman")


def test_parse_xattr_terms_keeps_tags_that_prefix_others():
    tags, _rating, _comments = bt._parse_xattr_terms.__wrapped__(XATTR_VALUE)
    assert tags == ("AI", "AI/AIg", "AI/Result/Mayor issues", "Classified",
                    "Juan", "Juanito")


def test_parse_xattr_terms_without_comments_gives_the_same_tags_and_rating():
    full = bt._parse_xattr_terms.__wrapped__(XATTR_VALUE, True)
    fast = bt._parse_xattr_terms.__wrapped__(XATTR_VALUE, False)
    assert fast == (full[0], full[1], ())


def test_parse_xattr_terms_ignores_suffix_pieces_that_look_like_terms():
    # b"TAG-x" here is a suffix of b"Cfoo" (it ends with \x01): the comment
    # word "fooTAG-x", not a tag. b"R9" is likewise the comment "fooR9".
    value = b"Cfoo\x00TAG-x\x01R9\x01TAG-Real\x00"
    for comments in (True, False):
        tags, rating, _ = bt._parse_xattr_terms.__wrapped__(value, comments)
        assert tags == ("Real",)
        assert rating is None


def test_parse_xattr_terms_without_tags_or_rating():
    assert bt._parse_xattr_terms.__wrapped__(b"Cword\x00", False) == (
        (), None, ())


def test_prefixed_terms_are_found_in_the_sorted_list():
    terms = ["Ca", "Cb", "D", "R7", "TA", "TAG-", "TAG-A", "TAG-b", "TAG.",
             "TAa"]
    assert bt._prefixed_terms(terms, "TAG-") == ["TAG-", "TAG-A", "TAG-b"]
    assert bt._prefixed_terms(terms, "C") == ["Ca", "Cb"]
    assert bt._prefixed_terms(terms, "X") == []
    assert bt._prefixed_terms([], "C") == []


def test_mime_type_gives_every_type_of_the_file():
    info = get_mime_type_baloo_name(
        b"Mapplication\x00Mspreadsheet\x00T5\x00T6\x00word\x00")
    assert info["type"] == "Document"
    assert info["types"] == ["Document", "Spreadsheet"]
    assert info["mimetype"] == ["application", "spreadsheet"]
    assert get_mime_type_baloo_name(b"Mimage\x00Mjpeg\x00T4\x00word\x00") == {
        "type": "Image", "types": ["Image"], "mimetype": ["image", "jpeg"]}
    assert get_mime_type_baloo_name(b"") == {
        "type": "Unknown", "types": ["Unknown"], "mimetype": "Unknown"}


@pytest.mark.parametrize(("text", "folded"), [
    ("Plain Text", "plain text"),
    ("Música", "musica"),
    ("Mu\u0301sica", "musica"),
    ("ÉLITE/Año/Ñandú.JPG", "elite/ano/nandu.jpg"),
    ("/plain/Ñandú", "/plain/nandu"),
    ("/Año/plain", "/ano/plain"),
    # The voiced marks of the kana are accents too, for Baloo.
    ("ガギ", "カキ"),
    ("각/ﬁn", "각/fin"),
    ("ＡＢＣ", "abc"),
    (1920, "1920"),
    ("", ""),
])
def test_a_text_is_folded_as_baloo_compares_it(text, folded):
    assert fold_text(text) == folded
