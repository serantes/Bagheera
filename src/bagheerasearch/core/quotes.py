"""
The quoted texts of a query.

A double quote opens a quoted text anywhere; an apostrophe only where a value
starts: "artist=O'Brien" has none. A quote that is never closed opens nothing:
it is one more character ("rock '90s").
"""


def starts_quote(text: str, index: int) -> bool:
    """Whether the character at index opens a quoted text, if the same
    character closes it later."""
    char = text[index]
    return char == '"' or (char == "'" and (
        index == 0 or text[index - 1].isspace()
        or text[index - 1] in "=!:<>("))


def split_quoted(text: str) -> list:
    """Split a text into its quoted and unquoted parts.

    Returns:
        list[tuple[bool, str]]: Whether each part is a quoted text, which
        keeps its quotes, and the part. Joined, they are the text.
    """
    parts = []
    start = index = 0
    while index < len(text):
        if text[index] in "\"'" and starts_quote(text, index):
            end = text.find(text[index], index + 1)
            if end >= 0:
                if index > start:
                    parts.append((False, text[start:index]))
                parts.append((True, text[index:end + 1]))
                start = index = end + 1
                continue
        index += 1
    if start < len(text):
        parts.append((False, text[start:]))
    return parts
