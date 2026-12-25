"""
The date expressions of the queries ("MODIFIED LAST WEEK").
"""
# The first word of every expression, in uppercase. A query without them needs
# no parser: loading it, with its regular expressions, took longer than many
# searches.
KEYWORDS = ("MODIFIED ", "MODIFICADO ")

# Singleton instance to avoid recreating the parser on every call.
_parser = None


def parse_date(query):
    """Return a query with its date expressions as Baloo date ranges (see
    BagheeraQueryParser)."""
    global _parser
    if not query or not any(word in query for word in KEYWORDS):
        return query
    if _parser is None:
        from .query_parser import BagheeraQueryParser
        _parser = BagheeraQueryParser()
    return _parser.parse_date(query)
