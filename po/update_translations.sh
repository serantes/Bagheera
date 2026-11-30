#!/usr/bin/env bash
# Maintain the gettext catalogs of the Bagheera applications.
#
# Usage: po/update_translations.sh [--compile-only]
#
# Without arguments: extract the messages (Messages.sh), merge them into
# every po/<lang>/<domain>.po and compile the catalogs. With
# --compile-only: only compile po/<lang>/<domain>.po into
# src/<domain>/locale/<lang>/LC_MESSAGES/<domain>.mo, which is where the
# applications look for them when run from the source tree.
set -euo pipefail
cd "$(dirname "$0")/.."

compile() {
    for po in po/*/*.po; do
        lang=$(basename "$(dirname "$po")")
        domain=$(basename "$po" .po)
        out="src/$domain/locale/$lang/LC_MESSAGES"
        mkdir -p "$out"
        msgfmt --check -o "$out/$domain.mo" "$po"
    done
}

if [[ "${1:-}" == "--compile-only" ]]; then
    compile
    exit 0
fi

XGETTEXT="xgettext --from-code=UTF-8 --add-comments=i18n: --sort-by-file \
  --package-name=bagheera --msgid-bugs-address=https://github.com/serantes/Bagheera/issues \
  -ki18n:1 -ki18nc:1c,2 -ki18np:1,2 -ki18ncp:1c,2,3 \
  -kxi18n:1 -kxi18nc:1c,2 -kxi18np:1,2 -kxi18ncp:1c,2,3 \
  -kkli18n:1 -kkli18nc:1c,2 -kkli18np:1,2 -kkli18ncp:1c,2,3"
podir=$(mktemp -d)
trap 'rm -rf "$podir"' EXIT
export XGETTEXT podir
bash Messages.sh

for pot in "$podir"/*.pot; do
    domain=$(basename "$pot" .pot)
    for po in po/*/"$domain".po; do
        [[ -e "$po" ]] || continue
        msgmerge --quiet --update --backup=none --no-fuzzy-matching "$po" "$pot"
    done
done
compile
