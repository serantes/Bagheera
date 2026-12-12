#!/usr/bin/env bash
# Extract the translatable messages of each Bagheera application.
#
# This follows the KDE "scripty" convention: the caller provides $XGETTEXT
# (xgettext with the KI18n keywords) and $podir (output directory for the
# .pot templates). Use po/update_translations.sh to run it locally.
cd "$(dirname "$0")" || exit 1
$XGETTEXT -L Python $(find src/bagheeraview -name '*.py' | sort) -o "$podir/bagheeraview.pot"
$XGETTEXT -L Python $(find src/bagheeragui -name '*.py' | sort) -o "$podir/bagheeragui.pot"
$XGETTEXT -L Python $(find src/bagheeratags -name '*.py' | sort) -o "$podir/bagheeratags.pot"
$XGETTEXT -L Python $(find src/bagheerasearch src/bagheerarunner -name '*.py' | sort) -o "$podir/bagheerasearch.pot"
$XGETTEXT -L Python $(find src/bagheerainfo -name '*.py' | sort) -o "$podir/bagheerainfo.pot"
$XGETTEXT -L Python $(find src/bagheeramanager -name '*.py' | sort) -o "$podir/bagheeramanager.pot"
