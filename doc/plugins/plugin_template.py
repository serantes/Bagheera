#!/usr/bin/env python3
"""Template of a plugin for the tag information of Bagheera, in Python.

It looks for a writer in Open Library (https://openlibrary.org), lets the user
choose one if there are several, and tells what goes wrong. It works as it is:
it only needs Python, and kdialog to choose.

To make your own plugin:

1. Copy this file to ~/.local/share/iserantes/bagheera/plugins. The name of
   the copy is the one in the list: "Open Library.py" is shown as Open Library.
2. Make the copy executable: chmod +x "Open Library.py"
3. Change its first part, which has all that depends on the site.

What Bagheera expects from a plugin:

* Argument: the name to look for. There are no others.
* Standard output: the text to add, in Markdown and UTF-8.
* Standard error: the errors, and any other message for the user.
* Exit code: 0 if everything went well, even if nothing was found (it writes no
  text then). With any other one the plugin has failed, and its text is not used.

To try it in a terminal: ./"Open Library.py" "Arthur C. Clarke"
"""
import json
import subprocess
import sys
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# --- 1. What depends on the site: change it -------------------------------

SITE = "https://openlibrary.org"
# Some sites refuse the programs that do not say who they are.
USER_AGENT = "my-plugin/1.0"


def search(name):
    """Look for a name in the site.

    Args:
        name (str): The name, as it is in Bagheera.

    Returns:
        dict[str, str]: The results: what identifies each one in the site, and
            the text to choose it by. Empty if there are none.
    """
    answer = read_json("/search/authors.json", q=name, limit=20)
    results = {}
    for writer in answer["docs"]:
        # The date and the work may be missing.
        texts = [writer["name"], writer.get("birth_date"), writer.get("top_work")]
        results[writer["key"]] = " · ".join(filter(None, texts))
    return results


def card(key):
    """Return the text of a result, in Markdown.

    Args:
        key (str): What identifies it in the site.
    """
    writer = read_json(f"/authors/{key}.json")
    parts = [f"# {writer['name']}"]
    # Any of the rest may be missing. A photo that was removed has the number -1.
    photos = [number for number in writer.get("photos", []) if number > 0]
    if photos:
        parts.append(f"![Photo](https://covers.openlibrary.org/a/id/{photos[0]}-M.jpg)")
    if writer.get("birth_date"):
        parts.append(f"**Born**: {writer['birth_date']}")
    if writer.get("death_date"):
        parts.append(f"**Died**: {writer['death_date']}")
    biography = writer.get("bio")
    if isinstance(biography, dict):  # Some are a text, and others an object.
        biography = biography["value"]
    if biography:
        parts.append(biography)
    parts.append(f"[Open Library]({SITE}/authors/{key})")
    return "\n\n".join(parts)


# --- 2. What any plugin needs: it can stay as it is -----------------------

PLUGIN = Path(__file__).stem  # Its name in the list.
TIMEOUT = 20  # Seconds to wait for an answer of the site.


class PluginError(Exception):
    """Why the plugin cannot go on, in words for the user."""


def tell(message):
    """Write a message, which Bagheera shows to the user."""
    print(message, file=sys.stderr)


def read_json(path, **parameters):
    """Ask the site for something.

    Args:
        path (str): What follows the name of the site in the address.
        **parameters: What follows the question mark: q="Ana" adds ?q=Ana.

    Returns:
        dict | list: The answer, which has to be JSON.

    Raises:
        PluginError: The site did not answer, or not with JSON.
    """
    address = SITE + path
    if parameters:
        address += "?" + urlencode(parameters)
    request = Request(address, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=TIMEOUT) as answer:
            return json.load(answer)
    except HTTPError as error:  # Such as 403 (refused) or 503 (busy).
        reason = f"the site answered with the error {error.code}"
    except (OSError, HTTPException) as error:  # No connection, or it was cut.
        reason = getattr(error, "reason", error)
    except ValueError:
        reason = "the answer is not JSON"
    raise PluginError(f"Could not read {address}: {reason}.")


def choose(results):
    """Let the user choose one of the results.

    A plugin can open windows: Bagheera waits for it as long as it takes.

    Args:
        results (dict[str, str]): What search() returned, if not empty.

    Returns:
        str | None: What identifies the one chosen; None if the user cancels.

    Raises:
        PluginError: The window could not be shown.
    """
    keys = list(results)
    if len(keys) == 1:
        return keys[0]
    options = [text for result in results.items() for text in result]
    try:
        # The size needs a position: without it, kdialog may put the window out
        # of the screen. The notices of kdialog itself are not for the user.
        window = subprocess.run(
            ["kdialog", "--title", PLUGIN, "--geometry", "600x400+200+200",
             "--menu", f"{len(keys)} results:", "--", *options],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except FileNotFoundError:
        tell(f"This is the first of {len(keys)} results. Install kdialog to choose.")
        return keys[0]
    if window.returncode == 1:  # The user cancelled it.
        return None
    if window.returncode:
        raise PluginError(f"kdialog failed (exit code {window.returncode}).")
    return window.stdout.strip()


def main():
    """Run the plugin.

    An error that is not foreseen here, such as an answer without the data
    expected, also ends it with the exit code 1: Python tells where it was.

    Returns:
        int: Its exit code.
    """
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # Whatever the system uses.
    if len(sys.argv) != 2 or not sys.argv[1].strip():
        tell(f'Usage: {sys.argv[0]} "NAME"')
        return 2
    try:
        results = search(sys.argv[1])
        if not results:
            return 0  # Bagheera says that there are no results.
        key = choose(results)
        if key is None:
            tell("No result was chosen.")
            return 0
        print(card(key))
    except PluginError as error:
        tell(error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
