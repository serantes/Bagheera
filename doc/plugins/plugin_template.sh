#!/bin/bash
# Template of a plugin for the tag information of Bagheera, in Bash.
#
# It looks for a writer in Open Library (https://openlibrary.org), lets the user
# choose one if there are several, and tells what goes wrong. It works as it is:
# it needs curl and jq, and kdialog to choose.
#
# To make your own plugin:
#
# 1. Copy this file to ~/.local/share/iserantes/bagheera/plugins. The name of
#    the copy is the one in the list: "Open Library.sh" is shown as Open Library.
# 2. Make the copy executable: chmod +x "Open Library.sh"
# 3. Change its first part, which has all that depends on the site.
#
# What Bagheera expects from a plugin:
#
# * Argument: the name to look for. There are no others.
# * Standard output: the text to add, in Markdown and UTF-8.
# * Standard error: the errors, and any other message for the user.
# * Exit code: 0 if everything went well, even if nothing was found (it writes no
#   text then). With any other one the plugin has failed, and its text is not used.
#
# To try it in a terminal: ./"Open Library.sh" "Arthur C. Clarke"

# A | B fails if A does, and not only if B does.
set -o pipefail

# --- 1. What depends on the site: change it -------------------------------

site=https://openlibrary.org
# Some sites refuse the programs that do not say who they are.
user_agent=my-plugin/1.0
# The programs that the plugin needs.
needed=(curl jq)

# Look for a name in the site.
# Argument: the name, as it is in Bagheera.
# Output: two lines for each result, what identifies it in the site and the text
# to choose it by. Nothing if there are no results.
search() {
    read_site /search/authors.json --data-urlencode "q=$1" --data limit=20 |
        jq --raw-output '.docs[] |
            .key,
            # In a single line. The date and the work may be missing.
            ([.name, .birth_date, .top_work] | map(values) | join(" · ") |
                gsub("\n"; " "))'
}

# Write the text of a result, in Markdown.
# Argument: what identifies it in the site.
card() {
    read_site "/authors/$1.json" |
        jq --raw-output --arg page "$site/authors/$1" '[
            "# \(.name // error("the answer has no name"))",
            # Any of the rest may be missing. A photo that was removed has the
            # number -1.
            (first(.photos[]? | select(. > 0)) |
                "![Photo](https://covers.openlibrary.org/a/id/\(.)-M.jpg)"),
            (.birth_date | values | "**Born**: \(.)"),
            (.death_date | values | "**Died**: \(.)"),
            # Some biographies are a text, and others an object.
            (.bio | values | .value? // .),
            "[Open Library](\($page))"
        ] | join("\n\n")'
}

# --- 2. What any plugin needs: it can stay as it is -----------------------

plugin=${0##*/}
plugin=${plugin%.*}  # Its name in the list.
timeout=20  # Seconds to wait for an answer of the site.

# Write a message, which Bagheera shows to the user.
tell() {
    printf '%s\n' "$1" >&2
}

# Tell why the plugin cannot go on, and end it.
fail() {
    tell "$1"
    exit 1
}

# Ask the site for something, and write its answer.
# Arguments: what follows the name of the site in the address, and any options
# of curl. It tells by itself what went wrong: no connection, an error of the
# site…
read_site() {
    curl --silent --show-error --fail --location --max-time "$timeout" \
        --user-agent "$user_agent" --get "${@:2}" "$site$1"
}

# Let the user choose one of the results, and write what identifies it.
# A plugin can open windows: Bagheera waits for it as long as it takes.
# Arguments: the lines that search wrote.
# Exit code: 0, or that of kdialog, which is 1 if the user cancels it.
choose() {
    local count=$(($# / 2))
    if ((count > 1)); then
        if command -v kdialog > /dev/null; then
            # The size needs a position: without it, kdialog may put the window
            # out of the screen. The notices of kdialog are not for the user.
            kdialog --title "$plugin" --geometry 600x400+200+200 \
                --menu "$count results:" -- "$@" 2> /dev/null
            return
        fi
        tell "This is the first of $count results. Install kdialog to choose."
    fi
    printf '%s\n' "$1"
}

if [[ $# -ne 1 || -z ${1//[[:space:]]/} ]]; then
    tell "Usage: $0 \"NAME\""
    exit 2
fi
for program in "${needed[@]}"; do
    command -v "$program" > /dev/null || fail "This plugin needs $program."
done

# "fail" cannot end the plugin from inside $(…), so it goes after it.
found=$(search "$1") || fail "The search in $site failed."
[[ -n $found ]] || exit 0  # Bagheera says that there are no results.
mapfile -t results <<< "$found"

key=$(choose "${results[@]}")
code=$?
if ((code == 1)); then
    tell "No result was chosen."
    exit 0
elif ((code != 0)); then
    fail "kdialog failed (exit code $code)."
fi

text=$(card "$key") || fail "The result could not be read."
printf '%s\n' "$text"
