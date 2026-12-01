=========
Changelog
=========

Unreleased
==========

Version 1.3.0
=============

- Added a Regions tab to the Browse sidebar that shows the regions stored in
  the images as thumbnails, by region type and tag, for the displayed images
  or the whole library; the region tree can be browsed with the keyboard.
- Added grouping of the thumbnails by region tags (Separate by Person, Pet,
  Body, Object or Landmark) and by the tags below any tag chosen in the tag
  tree (Separate by this tag).
- Search navigation restores the grouping, sort order and filters of each
  entry; selecting a file opens it through its folder, and new folder
  searches start in flat grouping. Added a setting for the number of lines
  of folder thumbnail names.
- Duplicate manager: keeping two pairs that share an image (A-B, B-C) now
  also ignores the third pair (A-C) unless it is more similar or an exact
  duplicate; this can be disabled in Settings. Mutually similar images are
  shown as groups, and the new Keep Group action (G) ignores a whole group
  at once. Keep Both can be undone.
- Listing the library folders (duplicate detection, batch region detection,
  the region browser and the settings image count) no longer blocks the
  interface and stops at once, even on slow network or cloud mounts.
- Regions without a name are saved without one instead of as "Unknown".
- Faster thumbnail views, duplicate detection and deletions; map, Wikipedia
  and Markdown image loading no longer runs on the interface thread.
- Translations follow the KDE gettext standard, including the keyboard
  shortcut descriptions, with complete Spanish and Galician catalogs.
- BagheeraSearch: in ``HAVING``, a file without a property only matches
  ``!=`` and ``!:`` comparisons, so ``rating<4`` no longer returns unrated
  files (use ``rating=""`` or ``NOT rating>0``). ``HAVING`` accepts Unicode
  identifiers, limit and offset apply after ``HAVING``, and the Baloo sort
  options are no longer swapped.

Version 1.2.0
=============

- Added search navigation with history and Baloo tag selection, and made
  direct paths start in flat grouping.
- Added batch face and pet detection, recursive region scanning and region
  data removal; improved duplicate detection with AI vector similarity.
- Added similar-image search, richer bookmark grouping and sorting, and
  thumbnail group-selection commands.
- Improved filmstrip thumbnail prioritization, EXIF orientation handling and
  cache invalidation; added warnings for unsupported image modifications.
- Improved image loading and resizing, and reduced startup cost by loading
  optional person-recognition dependencies lazily.

Version 1.1.0
=============

- BagheeraSearch: replaced the ``--having``, ``--subquery`` and
  ``--subquery-having`` options with ``HAVING`` and ``SUBQUERY`` clauses.
  Existing commands using the removed options must be updated.
- Added multiple subqueries combined with AND, OR, NOT and exclusive OR.
  An empty ``SUBQUERY`` searches the contents of the selected folders; an
  empty ``HAVING`` is ignored.
- Date and type options filter subquery results when subqueries are present;
  otherwise they apply to the main search. Fixed folders incorrectly returned
  as files when Baloo indexes their type incorrectly.
- BagheeraView: added support for the new syntax with the integrated
  BagheeraSearch engine.
- BagheeraGui: added editable subquery rows and HAVING controls, contextual
  help and clear buttons; improved the layout, pagination controls, path
  display and icon performance guidance.
- Updated search help and manuals, and added tests for the search syntax,
  combined results and graphical integrations.
- Improved desktop integration and packaging, and fixed GPU availability
  checks in the duplicate manager.
- Duplicate manager: new tabbed comparison interface (Side by Side / Overlay),
  a second tab bar inside Overlay with Toggle, Split, Difference and Opacity
  sub-modes, per-layer independent zoom and pan (Shift / Ctrl to target a
  single layer), fit/1:1 double click, Split and Opacity resets, overlay
  legend that follows the visible layer, and a new Overwrite action that
  renames the selected image over the other one (with confirmation).
- Duplicate list: the similarity percentage is now colored inside the %
  column instead of showing a separate label; the Link Panes button moved to
  the bottom action bar and is configurable (L); the overlay controls gained
  hotkey tooltips.

Version 1.0.0
=============

- Added bagheragui, Bagheera search tool gui
- Added bagherasearch, Bagheera search tool
- Added bagheraview, Bagheera image viewer
