"""
Context-aware completion of Bagheera Search queries.

Works out what can be written at the cursor: a query only offers what Baloo
understands, and a HAVING expression also NOT, "!=", "!:" and "changed". This
module does not use Qt; the popup is in querycompleter.py.
"""
import re
import unicodedata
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

# Date expressions of Bagheera Search, understood whatever the language of the
# system. "#" is a number: those with a default are offered before one is
# written, the others only after it.
_DATES = {
    "en": (
        "MODIFIED TODAY", "MODIFIED YESTERDAY", "MODIFIED THIS WEEK",
        "MODIFIED THIS MONTH", "MODIFIED THIS YEAR", "MODIFIED LAST WEEK",
        "MODIFIED LAST MONTH", "MODIFIED LAST YEAR", "MODIFIED LAST #7 DAYS",
        "MODIFIED LAST # WEEKS", "MODIFIED LAST # MONTHS",
        "MODIFIED LAST # YEARS", "MODIFIED #3 DAYS AGO",
        "MODIFIED # WEEKS AGO", "MODIFIED # MONTHS AGO",
        "MODIFIED # YEARS AGO"),
    "es": (
        "MODIFICADO HOY", "MODIFICADO AYER", "MODIFICADO ESTA SEMANA",
        "MODIFICADO ESTE MES", "MODIFICADO ESTE AÑO",
        "MODIFICADO LA SEMANA PASADA", "MODIFICADO EL MES PASADO",
        "MODIFICADO EL AÑO PASADO", "MODIFICADO LOS ÚLTIMOS #7 DÍAS",
        "MODIFICADO LAS ÚLTIMAS # SEMANAS", "MODIFICADO LOS ÚLTIMOS # MESES",
        "MODIFICADO LOS ÚLTIMOS # AÑOS", "MODIFICADO HACE #3 DÍAS",
        "MODIFICADO HACE # SEMANAS", "MODIFICADO HACE # MESES",
        "MODIFICADO HACE # AÑOS"),
    "gl": (
        "MODIFICADO HOXE", "MODIFICADO ONTE", "MODIFICADO ESTA SEMANA",
        "MODIFICADO ESTE MES", "MODIFICADO ESTE ANO",
        "MODIFICADO A SEMANA PASADA", "MODIFICADO O MES PASADO",
        "MODIFICADO O ANO PASADO", "MODIFICADO OS ÚLTIMOS #7 DÍAS",
        "MODIFICADO AS ÚLTIMAS # SEMANAS", "MODIFICADO OS ÚLTIMOS # MESES",
        "MODIFICADO OS ÚLTIMOS # ANOS", "MODIFICADO HAI #3 DÍAS",
        "MODIFICADO HAI # SEMANAS", "MODIFICADO HAI # MESES",
        "MODIFICADO HAI # ANOS"),
}
_DATE_WORDS = ("MODIFIED", "MODIFICADO")
# They can be left out of an expression.
_ARTICLES = frozenset(("EL", "LA", "LOS", "LAS", "O", "A", "OS", "AS"))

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
        kind: "property", "type", "operator", "logical", "clause",
            "date" or "history".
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

    def admits_condition(self):
        """Whether a condition can be written next."""
        if self.state == "value" or self.logical == "OR EXCLUSIVE":
            return False
        # Baloo has no NOT: there it only precedes SUBQUERY.
        return self.section == HAVING or not (self.logical or "").endswith("NOT")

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


def _without_accents(text):
    return "".join(char for char in unicodedata.normalize("NFD", text.upper())
                   if not unicodedata.combining(char))


def _date_expression(template, written):
    """Return a date expression if it continues the words written.

    Args:
        template: One of _DATES.
        written: The words written, the last one "" after a space.

    Returns:
        The expression with the number written, or None.
    """
    words = template.split()
    if len(written) > 2 and words[1] in _ARTICLES and \
            _without_accents(written[1]) not in _ARTICLES:
        # Written without the article: "MODIFICADO SEMANA PASADA".
        del words[1]
    elif len(written) == 2 and words[1] in _ARTICLES and not \
            words[1].startswith(_without_accents(written[1])):
        del words[1]
    if len(written) > len(words):
        return None
    for i, word in enumerate(written):
        last = i == len(written) - 1
        if words[i].startswith("#"):
            if word.isdecimal():
                words[i] = word
            elif word or not last:
                return None
        elif last:
            if not _without_accents(words[i]).startswith(_without_accents(word)):
                return None
        elif _without_accents(words[i]) != _without_accents(word):
            return None
    if "#" in words:
        return None  # Its number has not been written.
    expression = " ".join(words).replace("#", "")
    return None if expression == " ".join(written) else expression


def _dates(written, language):
    """Return the date expressions that continue a text, in the language of
    the user or, if it is written in another one, in that one."""
    words = written.split()
    if written[-1].isspace():
        words.append("")
    for code in dict.fromkeys((language, "en", "es", "gl")):
        found = [expression for template in _DATES.get(code, ())
                 if (expression := _date_expression(template, words))]
        if found:
            return found
    return []


def complete(text, cursor, section=QUERY, clauses=True, history=(),
             virtual=True, language="en"):
    """Return what can be written at the cursor of a query.

    Args:
        text: The whole text of the field.
        cursor: The position of the cursor.
        section: What the field holds, QUERY or HAVING.
        clauses: Whether the field admits HAVING and SUBQUERY.
        history: Previous texts of the field; they replace the whole text.
        virtual: Whether the properties that only Bagheera Search has, such
            as folder and person, and the date expressions can be used.
        language: Language code of the date expressions offered first.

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
    date_start = None  # Where a date expression being written starts.
    for token in tokens:
        if token.lastgroup == "open":
            in_quotes = True
            break
        if token.lastgroup not in ("space", "word"):
            date_start = None
        elif token[0] in _DATE_WORDS and context.admits_condition():
            date_start = token.start()
        if token.lastgroup != "space":
            context.add(token.lastgroup, token[0], _standalone(before, token))

    if current is not None:
        if current.lastgroup == "op":
            date_start = None
        elif current[0] in _DATE_WORDS and context.admits_condition():
            date_start = current.start()
    dates = [] if date_start is None or not virtual else \
        _dates(before[date_start:], language)

    prefix = ""
    suggestions = []
    if in_quotes or text.lstrip().startswith(("/", "~")):
        pass  # A value, or the path of a file or folder.
    elif dates:
        # Nothing else continues an expression that has been started.
        prefix = current[0] if current is not None else ""
        suggestions = [Suggestion(date, "date", date_start, cursor)
                       for date in dates]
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
        if prefix and virtual and context.admits_condition():
            suggestions += [Suggestion(date, "date", start, end)
                            for date in _dates(prefix, language)]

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
    if suggestion.kind in ("logical", "clause", "type", "date"):
        if not after.startswith(")"):
            if not after[:1].isspace():
                inserted += " "
            cursor += 1  # After the space, new or already there.
    return before + inserted + after, cursor
