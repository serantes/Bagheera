"""
Context-aware completion of Bagheera Search queries.

Works out what can be written at the cursor: a query only offers what Baloo
understands, and a HAVING expression also NOT, "!=", "!:" and "changed". This
module does not use Qt; the popup is in querycompleter.py.
"""
import re
from typing import NamedTuple

QUERY = "query"
HAVING = "having"

# The properties used most, shown first when nothing has been written yet.
_COMMON_PROPERTIES = (
    "tags", "type", "filename", "folder", "rating", "modified", "resolution",
    "width", "height", "title", "userComment", "person", "musician", "album",
    "artist", "author", "duration", "mimetype", "imageDateTime",
)
_OTHER_PROPERTIES = (
    "albumArtist", "arranger", "aspectRatio", "assistiveAlternateDescription",
    "audioCodec", "bitRate", "channels", "colorSpace", "comment",
    "compilation", "composer", "conductor", "copyright", "creationDate",
    "description", "discNumber", "ensemble", "frameRate", "generator",
    "genre", "imageMake", "imageModel", "imageOrientation", "keywords",
    "label", "language", "license", "lineCount", "location", "lyricist",
    "lyrics", "manufacturer", "model", "opus", "originEmailMessageId",
    "originEmailSender", "originEmailSubject", "originUrl", "pageCount",
    "performer", "photoApertureValue", "photoDateTimeOriginal",
    "photoExposureBiasValue", "photoExposureTime", "photoFNumber",
    "photoFlash", "photoFocalLength", "photoFocalLengthIn35mmFilm",
    "photoGpsAltitude", "photoGpsLatitude", "photoGpsLongitude",
    "photoISOSpeedRatings", "photoMeteringMode", "photoPixelXDimension",
    "photoPixelYDimension", "photoSaturation", "photoSharpness",
    "photoWhiteBalance", "pixelFormat", "publisher", "releaseYear",
    "replayGainAlbumGain", "replayGainAlbumPeak", "replayGainTrackGain",
    "replayGainTrackPeak", "sampleRate", "subject", "trackNumber",
    "translationLastAuthor", "translationLastUpDate",
    "translationTemplateDate", "translationUnitsTotal",
    "translationUnitsWithDraftTranslation", "translationUnitsWithTranslation",
    "videoCodec", "wordCount",
)
#: Properties of a Baloo query, and those of a HAVING expression.
QUERY_PROPERTIES = _COMMON_PROPERTIES + _OTHER_PROPERTIES
HAVING_PROPERTIES = _COMMON_PROPERTIES + ("changed",) + _OTHER_PROPERTIES

TYPES = ("Image", "Audio", "Video", "Document", "Folder", "Text", "Archive",
         "Spreadsheet", "Presentation")

#: Comparison operators of a Baloo query, and those of a HAVING expression.
QUERY_OPERATORS = (":", "=", "==", ">", ">=", "<", "<=")
HAVING_OPERATORS = (":", "!:", "=", "==", "!=", ">", ">=", "<", "<=")
# Bagheera Search replaces these with properties of Baloo, which does not
# know them.
_VIRTUAL_PROPERTIES = frozenset(("folder", "musician", "person", "resolution"))
# These are compared with a name: an order operator is an error or useless.
_UNORDERED_PROPERTIES = frozenset(("folder", "type"))

# Properties that HAVING can usefully compare with each other.
_COMPARABLE = (("width", "height"), ("modified", "changed"))

_MAX_HISTORY = 10

# An apostrophe only opens a quote where a token starts, as in the search
# library: "artist=O'Brien" has none.
_TOKEN = re.compile(
    r"""(?P<space>\s+)|(?P<quoted>"[^"]*"|'[^']*')|(?P<open>["'])"""
    r"""|(?P<op>==|!=|!:|>=|<=|[=:<>!])|(?P<paren>[()])"""
    r"""|(?P<word>(?:\\.|[^\s()=!:<>"\\])+|\\)""")
_WORD_REST = re.compile(r"\w*")


class Suggestion(NamedTuple):
    """A text that can be written at the cursor.

    Attributes:
        text: The text to insert.
        kind: "property", "type", "operator", "logical", "clause" or
            "history".
        start: Where the text it replaces starts.
        end: Where the text it replaces ends.
    """
    text: str
    kind: str
    start: int
    end: int


class Completion(NamedTuple):
    """What can be written at the cursor.

    Attributes:
        prefix: The word being written, or "".
        section: QUERY or HAVING, the part of the query of the cursor.
        suggestions: The Suggestion tuples, the best ones first.
    """
    prefix: str
    section: str
    suggestions: list


class _Context:
    """What precedes the cursor, read token by token."""

    def __init__(self, section, clauses, virtual):
        self.section = section
        self.clauses = clauses
        self.virtual = virtual
        self.subqueries = False
        self._start_section(section)

    def _start_section(self, section):
        self.section = section
        # "term": a condition is expected; "property": after a property
        # name; "value": after a comparison operator; "done": after a word
        # or a condition.
        self.state = "term"
        self.property = None
        self.logical = None  # The operator just written, such as "AND".
        self.depth = 0

    def _done(self):
        self.state = "done"
        self.property = None
        self.logical = None

    def add(self, kind, text, standalone):
        """Read a token; standalone tells whether a space precedes it."""
        if kind == "word":
            self._add_word(text, standalone)
        elif kind == "op":
            if self.state == "value":
                return
            if self.state != "property":
                self.property = None
            self.state = "value"
            self.logical = None
        elif text == "(":
            self.state = "term"
            self.logical = None
            self.depth += 1
        else:
            if text == ")":
                self.depth = max(0, self.depth - 1)
            self._done()

    def properties(self):
        """Return the names of the properties that can be used."""
        names = HAVING_PROPERTIES if self.section == HAVING else QUERY_PROPERTIES
        if self.virtual:
            return names
        return [name for name in names if name not in _VIRTUAL_PROPERTIES]

    def is_property(self, word):
        """Whether a word is the name of a property.

        MODIFIED in uppercase starts a date expression (MODIFIED TODAY).
        """
        return word != "MODIFIED" and word.lower() in {
            name.lower() for name in self.properties()}

    def _add_word(self, text, standalone):
        if standalone and text.startswith("-") and self.state != "value":
            # An option of the command line and its value: "--type image".
            self._done()
            self.state = "value"
            self.property = "type" if text in ("-t", "--type") else None
        elif standalone and self.clauses and text in ("HAVING", "SUBQUERY"):
            self.subqueries = self.subqueries or text == "SUBQUERY"
            self._start_section(HAVING if text == "HAVING" else QUERY)
        elif (standalone or self.state != "value") and (
                text in ("AND", "OR") or (text == "NOT" and (
                    self.section == HAVING or self.clauses))):
            joined = self.logical in ("AND", "OR") and text == "NOT"
            self.logical = f"{self.logical} NOT" if joined else text
            self.state = "term"
            self.property = None
        elif text == "EXCLUSIVE" and self.logical == "OR" and self.clauses:
            self.logical = "OR EXCLUSIVE"
        elif self.state != "value" and self.is_property(text):
            self.state = "property"
            self.property = text.lower()
            self.logical = None
        else:
            self._done()


def _operators(context):
    operators = HAVING_OPERATORS if context.section == HAVING else QUERY_OPERATORS
    if context.property in _UNORDERED_PROPERTIES:
        return [op for op in operators if op[0] not in "<>"]
    return list(operators)


def _values(context):
    """Return the (text, kind) values known for the property compared."""
    if context.property == "type":
        return [(name, "type") for name in TYPES]
    if context.section == HAVING:
        for names in _COMPARABLE:
            if context.property in names:
                return [(n, "property") for n in names if n != context.property]
    return []


def _clauses(context):
    """Return the clauses that can follow what is written."""
    if not context.clauses or context.depth:
        return []
    logical = context.logical
    if logical is not None:
        if logical == "AND":
            return ["SUBQUERY", "NOT SUBQUERY"]
        if logical == "OR":
            return ["SUBQUERY", "NOT SUBQUERY", "EXCLUSIVE SUBQUERY"]
        return ["SUBQUERY"]
    if context.section == HAVING and context.state == "term":
        return []  # The expression of the HAVING comes first.
    # HAVING can only follow a query.
    clauses = [] if context.section == HAVING else ["HAVING"]
    clauses.append("SUBQUERY")
    if context.subqueries:
        # The operator of the first subquery is ignored, except NOT.
        clauses += ["AND NOT SUBQUERY", "OR SUBQUERY", "OR NOT SUBQUERY",
                    "OR EXCLUSIVE SUBQUERY"]
    else:
        clauses.append("NOT SUBQUERY")
    return clauses


def _terms(context, prefix):
    """Return the (text, kind) pairs that can start at the cursor."""
    terms = []
    if context.state != "term":
        terms += [("AND", "logical"), ("OR", "logical")]
    negated = context.logical is not None and context.logical.endswith("NOT")
    if context.section == HAVING and not negated:
        terms.append(("NOT", "logical"))
    terms += [(clause, "clause") for clause in _clauses(context)]
    # Baloo has no NOT: in a query it can only precede SUBQUERY.
    if context.logical == "OR EXCLUSIVE" or (
            negated and context.section == QUERY):
        return terms
    # After a condition the operators come first; the properties are
    # offered when a name is being written.
    if prefix or context.state == "term":
        terms += [(name, "property") for name in context.properties()]
    if prefix:
        terms += [(f"type:{name}", "type") for name in TYPES]
    return terms


def _matching(candidates, prefix):
    """Return the candidates for a prefix: those that start with it first,
    then the names that contain it."""
    if not prefix:
        return list(candidates)
    written, prefix = prefix, prefix.lower()
    starting, containing = [], []
    for text, kind in candidates:
        lower = text.lower()
        # Operators and clauses only work in uppercase: "and" offers AND.
        if text == written or (lower == prefix and kind == "property"):
            continue  # Already written.
        if lower.startswith(prefix):
            starting.append((text, kind))
        elif prefix in lower and kind in ("property", "type"):
            containing.append((text, kind))
    return starting + containing


def complete(text, cursor, section=QUERY, clauses=True, history=(),
             virtual=True):
    """Return what can be written at the cursor of a query.

    Args:
        text: The whole text of the field.
        cursor: The position of the cursor.
        section: What the field holds, QUERY or HAVING.
        clauses: Whether the field admits HAVING and SUBQUERY.
        history: Previous texts of the field; they replace the whole text.
        virtual: Whether the properties that only Bagheera Search has, such
            as folder and person, can be used.

    Returns:
        The Completion.
    """
    before = text[:cursor]
    context = _Context(section, clauses, virtual)
    tokens = list(_TOKEN.finditer(before))
    current = None
    if tokens and tokens[-1].lastgroup in ("word", "op"):
        current = tokens.pop()
    in_quotes = False
    for token in tokens:
        if token.lastgroup == "open":
            in_quotes = True
            break
        if token.lastgroup != "space":
            context.add(token.lastgroup, token[0], _standalone(before, token))

    prefix = ""
    suggestions = []
    if in_quotes or text.lstrip().startswith(("/", "~")):
        pass  # A value, or the path of a file or folder.
    elif current is not None and current.lastgroup == "op":
        written = current[0]
        if context.state == "property":
            suggestions = [
                Suggestion(op, "operator", current.start(), cursor)
                for op in _operators(context)
                if op.startswith(written) and op != written]
            if written != "!":
                context.add("op", written, False)
                suggestions[:0] = [Suggestion(value, kind, cursor, cursor)
                                   for value, kind in _values(context)]
    else:
        start = end = cursor
        if current is not None:
            prefix = current[0]
            start = current.start()
            # The rest of a word the cursor is in is replaced too.
            end = _WORD_REST.match(text, cursor).end()
        if context.state == "value":
            candidates = _values(context)
        else:
            candidates = _terms(context, prefix)
            after_name = _Context(context.section, False, virtual)
            if prefix and end == cursor:
                after_name.add("word", prefix, True)
            elif not prefix:
                after_name = context
            if after_name.state == "property":
                suggestions = [Suggestion(op, "operator", cursor, cursor)
                               for op in _operators(after_name)]
        suggestions += [Suggestion(value, kind, start, end)
                        for value, kind in _matching(candidates, prefix)]

    written = text.strip().lower()
    if written and cursor == len(text):
        found = [entry for entry in history
                 if written in entry.lower() and entry.strip().lower() != written]
        # Stable: the most recent ones first.
        found.sort(key=lambda entry: not entry.lower().startswith(written))
        suggestions += [Suggestion(entry, "history", 0, len(text))
                        for entry in found[:_MAX_HISTORY]]
    return Completion(prefix, context.section, suggestions)


def _standalone(text, token):
    start = token.start()
    return start == 0 or text[start - 1].isspace()


def apply_suggestion(text, suggestion):
    """Write a suggestion in a query.

    Words that are complete are followed by a space; a property or an
    operator is not, as its operator or value comes next.

    Returns:
        The new text and the new position of the cursor.
    """
    before = text[:suggestion.start]
    after = text[suggestion.end:]
    inserted = suggestion.text
    cursor = len(before) + len(inserted)
    if suggestion.kind in ("logical", "clause", "type"):
        if not after.startswith(")"):
            if not after[:1].isspace():
                inserted += " "
            cursor += 1  # After the space, new or already there.
    return before + inserted + after, cursor
