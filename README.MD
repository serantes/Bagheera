# Bagheera

Bagheera is a suite of tools designed to improve the KDE Baloo experience:

- **[Bagheera Search](#search-tool)** (`bagheerasearch`): search tool for the
  command line, and library.
- **[Bagheera Search GUI](#bagheera-search-gui)** (`bagheeragui`): the same
  searches in a window.
- **[Bagheera Image Viewer](#bagheeraview)** (`bagheeraview`): image viewer and
  organizer.
- **[Bagheera Tags](#bagheeratags)** (`bagheeratags`): tag editor for the files
  selected in Dolphin or given on the command line.
- **[Bagheera Manager](#bagheera-manager)** (`bagheeramanager`): the people,
  groups, albums and tags of the indexed files.
- **[KRunner plugin](#krunner)** (`bagheera-runner`): Bagheera searches in
  Plasma's KRunner.

## 🛠 Technical Stack

- **Language:** Python 3.13+
- **GUI Framework:** PySide6 (Qt for Python)
- **KDE Integration:** Baloo search and basic management
- **Metadata Handling:** Advanced image header manipulation to store faces, pets,
  bodies, objects, and landmarks, with support for file extended attributes
- **Duplicate Detection:** Using combination of perceptual hashing (pHash),
  histogram and FAISS.
- **Image Similarity Search:** Powered by FAISS for fast feature vector matching.
- **Person Identification:** Facial detection and recognition using deep learning
  embeddings.
- **Tag Aliases:** Other names of any tag: a person's nickname, former or
  stage name or name in another script, a place's official and common names
  (Kinkaku-ji and Rokuon-ji), synonyms... One of them can be marked as the
  real name. Bagheera keeps them and never writes them to the images. They
  are shown under their tag, name faces and find the tag and its subtags in
  searches (an alias of `Travel/Japan` also finds `Travel/Japan/Kyoto`). An
  alias stands for a whole name, not for a level of a path: if
  `Travel/Japan` has the alias `Nihon`, searching `tags:Nihon` finds it, but
  `tags:"Travel/Nihon/Kyoto"` does not find `Travel/Japan/Kyoto`.
- **Batch Regions:** The main menu's Regions section detects faces or pets in
  displayed images or in the library (the folders of its active scope, set in
  Settings > Library). Faces use the usual recognition and unknown-person
  settings; an optional forced tag overrides recognition. Pets require a
  forced tag.
  Cancellation stops after the current image's detection. The same section
  offers person recognition maintenance, which deletes the reference faces
  of images that no longer exist.
- **Geolocation:** OpenStreetMap map tab for viewing, assigning, and copying
  image GPS locations. Search by decimal or DMS coordinates, complete Google
  Plus Code, or place name using Nominatim. A map click outside edit mode
  creates a temporary location marker; click it to remove it, or copy it to
  the selected photo(s). Search and marker placement zoom to a one-kilometer
  radius only when the current view is wider, and GPS updates preserve the
  current map view.

## 📥 Installation (Development)

Ensure you have at least Python 3.13, the necessary PySide6, LMDB, and Exiv2
dependencies, and the KDE development headers for Baloo installed on your
system. For the best integration, install at least PySide6 via your system
package manager. For better results, install all required libraries from your
Linux distribution's repositories if they are available, in particular
`dbus-python` and PyGObject, which pip would have to compile.

```bash
# Clone the repository
git clone https://github.com/serantes/Bagheera.git
cd Bagheera
# Create a virtual environment using system packages
python -m venv venv --system-site-packages
source venv/bin/activate
# Install the package with all dependencies
pip install ".[all]"
# Run applications
python -m bagheerasearch Pink Floyd
python -m bagheeragui
python -m bagheeraview
python -m bagheeratags photo1.jpg photo2.jpg
python -m bagheeramanager
# Run tests
python -m pytest
```

## 📥 Installation (Production)

Ensure you have at least Python 3.13, the necessary PySide6, LMDB, and Exiv2
dependencies, and the KDE development headers for Baloo installed on your
system.

The complete suite includes the [KRunner plugin](#krunner), which needs
`dbus-python` and PyGObject. Install them from your distribution's
repositories (in openSUSE, `python313-dbus-python` and `python313-gobject`):
otherwise pip has to compile them, which needs a C compiler and the D-Bus,
GLib and GObject Introspection development files. To do without them, leave
`runner` out of `BAGHEERA_COMPONENTS` (see below).

### System-Wide Installation

```bash
# Create an installation directory
mkdir -p "$HOME/.local/share/bagheera"
cd "$HOME/.local/share/bagheera"
# Install system-wide
pip install "bagheera-suite[full] @ git+https://github.com/serantes/Bagheera.git"
# Run the applications
bagheerasearch Pink Floyd
bagheeragui
bagheeraview
bagheeratags photo1.jpg photo2.jpg
bagheeramanager
```

The suite can also be installed in parts: `BAGHEERA_COMPONENTS` lists the
components to install (`info`, `search`, `gui`, `view`, `tags`, `manager`,
`runner`), and the ones they need are added. For example,
`BAGHEERA_COMPONENTS=tags pip install .` installs Bagheera Tags with the
viewer and Bagheera Search, which it uses.

### User Installation

```bash
# Create an installation directory
mkdir -p "$HOME/.local/share/bagheera"
cd "$HOME/.local/share/bagheera"
# Create python venv
python -m venv venv --system-site-packages
source venv/bin/activate
# Install
pip install "bagheera-suite[full] @ git+https://github.com/serantes/Bagheera.git"
# Deactivate venv
deactivate
# Run the applications using the absolute venv paths
"$HOME/.local/share/bagheera/venv/bin/bagheerasearch" Pink Floyd
"$HOME/.local/share/bagheera/venv/bin/bagheeragui"
"$HOME/.local/share/bagheera/venv/bin/bagheeraview"
"$HOME/.local/share/bagheera/venv/bin/bagheeratags" photo1.jpg photo2.jpg
"$HOME/.local/share/bagheera/venv/bin/bagheeramanager"
```

## 📖 Documentation

The user manuals are in the [doc](doc/) folder:

| Application | English | Español | Galego |
| --- | --- | --- | --- |
| Bagheera Image Viewer | [User Manual](doc/Bagheera%20Image%20Viewer%20User%20Manual%20(en).md) | [Manual de uso](doc/Manual%20de%20uso%20de%20Bagheera%20Image%20Viewer%20(es).md) | [Manual de uso](doc/Manual%20de%20uso%20de%20Bagheera%20Image%20Viewer%20(gl).md) |
| Bagheera Search | [User Manual](doc/Bagheera%20Search%20User%20Manual%20(en).md) | [Manual de uso](doc/Manual%20de%20uso%20de%20Bagheera%20Search%20(es).md) | [Manual de uso](doc/Manual%20de%20uso%20de%20Bagheera%20Search%20(gl).md) |
| Bagheera Tags | [User Manual](doc/Bagheera%20Tags%20User%20Manual%20(en).md) | [Manual de uso](doc/Manual%20de%20uso%20de%20Bagheera%20Tags%20(es).md) | [Manual de uso](doc/Manual%20de%20uso%20de%20Bagheera%20Tags%20(gl).md) |
| Bagheera Manager | [User Manual](doc/Bagheera%20Manager%20User%20Manual%20(en).md) | [Manual de uso](doc/Manual%20de%20uso%20de%20Bagheera%20Manager%20(es).md) | [Manual de uso](doc/Manual%20de%20uso%20de%20Bagheera%20Manager%20(gl).md) |

The manual of Bagheera Search also covers Bagheera Search GUI.

`bagheerasearch --help-query` shows the query syntax in the terminal.

## 🤝 Contributing

We follow an **English-first policy** for the codebase and documentation.

1.  **Fork** the project.
2.  Create your **Feature Branch** (`git checkout -b feature/AmazingFeature`).
3.  **Commit** your changes (`git commit -m 'Add some AmazingFeature'`).
4.  **Push** to the branch (`git push origin feature/AmazingFeature`).
5.  Open a **Pull Request**.

## 📋 Requirements

### System Dependencies

Bagheera requires KDE Frameworks 6 (specifically Baloo and KFileMetaData) and
Qt 6 development headers to compile the C++ wrapper.

- KDE Frameworks 6 (Baloo, KFileMetaData, KCoreAddons)
- Qt 6 Core
- `pkg-config` and `g++` (for compilation)
- `msgfmt`, from gettext (compiles the translations)
- CMake and Extra CMake Modules (only for the
  [manual compilation](#manual-compilation-development) of the wrapper)
- ExifTool (optional, to rotate and flip JPEG files in the viewer)
- `kde-open` (for the KRunner plugin)

### Python Dependencies

- `lmdb`
- `pyparsing`
- `PySide6` (all the applications except the command line search)
- `geopy`, `imagehash`, `Pillow`, `psutil`, `requests` and `watchdog` (Bagheera
  Image Viewer, and Bagheera Tags and Bagheera Manager, which use it)
- `dbus-python` and `PyGObject` (KRunner plugin)

### Optional Python Dependencies

- `exiv2`
- `face-recognition`
- `face-recognition-models`
- `faiss-cpu`
- `faiss-gpu`
- `mediapipe`

### Prerequisites

Before installing, ensure your system has Python 3.13 and the following KF6
development libraries and tools installed:

#### openSUSE

```bash
zypper install kf6-baloo-devel kf6-kfilemetadata-devel kf6-kcoreaddons-devel \
    qt6-base-devel gcc-c++ pkgconf gettext-tools \
    python313-pyside6 python313-dbus-python python313-gobject
```

The manual compilation of the wrapper also needs `cmake` and
`kf6-extra-cmake-modules`.

### PySide6 Must Match the Installed Qt

PySide6 uses private Qt interfaces, so it only works with the exact Qt
version it was built for. Rolling distributions sometimes update Qt before
PySide6 (for example, Qt 6.12.1 with PySide6 6.12.0). Bagheera then crashes
at random with a segmentation fault. Check both versions; they must be the
same:

```bash
python3 -c "import PySide6; from PySide6.QtCore import qVersion; print('PySide6', PySide6.__version__, '- Qt', qVersion())"
```

If they differ, update the system again until the distribution publishes the
matching PySide6 (on openSUSE: `zypper se -s python313-pyside6`).

Do not work around it by installing PySide6 from PyPI (`pip install
PySide6`) in the virtual environment. That PySide6 brings its own Qt, which
cannot be mixed in one process with the system Qt that the Baloo wrapper
loads. The "Bagheera" search engine then fails with an error such as:

```text
Error during bagheerasearch library call: .../PySide6/Qt/lib/libQt6Core.so.6: version `Qt_6.12.1_PRIVATE_API' not found (required by /lib64/libQt6Xml.so.6)
```

If you need a PyPI PySide6 meanwhile, choose the "Baloo" file search engine
in Settings > Scanner: it runs `baloosearch` in its own process, but does
not support the Bagheera query syntax (`HAVING` clauses, tag aliases).

### Manual Compilation (Development)

If you need to compile the Baloo wrapper manually due to compilation issues or
for development purposes:

```bash
cd "src/bagheerasearch/tools/baloo_wrapper/"
mkdir -p build && cd build
cmake .. && make
```

### Running Tests

To run the unit tests, install the package in editable mode from the cloned
repository, with its dependencies and `pytest`:

```bash
source venv/bin/activate
pip install -e ".[test]"
python -m pytest
```

## Search Tool

**Bagheera Search Tool** is a high-performance CLI client and library designed to
enhance the file search experience in the **KDE** ecosystem. It acts as an
enhanced interface for the **Baloo** search engine, adding features like natural
language date parsing, advanced exclusion filters, and direct metadata
extraction.

### 🚀 Key Features

- **Natural Language Queries**: Search for modified files using intuitive
  expressions like `MODIFIED TODAY`, `MODIFIED LAST 2 WEEKS`, or
  `MODIFIED 3 MONTHS AGO`, also in Galician and Spanish (`MODIFICADO HOXE`,
  `MODIFICADO HACE 3 MESES`).
- **Subquery Search**: Combine searches within selected folders using set operations.
- **Advanced Filtering**: Use `HAVING` before or after `SUBQUERY` with the
  additional logical operator `NOT`, comparison operators like *not equal* `!=`,
  *does not contain* `!:`, *case-sensitive equal* `==`, and
  property-to-property comparisons like `width > height`.
- **Names and Aliases**: Tags are found by any of their aliases, and people,
  groups and albums by any of the names they have in
  [Bagheera Manager](#bagheera-manager).
- **Metadata Integration**: Direct access to file *tags* and *metadata* via
  **Baloo's LMDB index**.
- **CLI & Library**: Use it as a standalone command-line tool or integrate the
  `BagheeraSearcher` class into your own Python projects.

### Usage

#### Basic Search

```bash
# Fetch all files containing the terms 'Pink' and 'Floyd'.
bagheerasearch Pink Floyd
```

#### Natural Language Dates

```bash
# Fetch all files modified yesterday.
bagheerasearch MODIFIED YESTERDAY
```

#### Advanced Filtering

Exclude specific types or tags using complex logic:

```bash
# Fetch files containing 'report' while abandoning results where the file path includes 'pdf' or the file is marked with the 'Draft' tag.
bagheerasearch report HAVING "NOT (pdf OR tags:Draft)"
```

In `HAVING`, a word without a property is looked for in the file path, `!=`
and `!:` on tags hold when no tag matches (`tags!=Draft` is `NOT tags=Draft`),
and a quoted value is always a text, never the name of another property.

#### Subquery Search

Combine searches inside the folders selected by the main query.

```bash
# Fetch presentations matching Baloo or Bagheera within folders matching KDE.
bagheerasearch --directory '~/Documents' KDE SUBQUERY Baloo OR SUBQUERY Bagheera --type Presentation
```

### Query Syntax

Use `query [HAVING expression] [[operator] SUBQUERY [query] [HAVING expression]]...`.
The main query selects folders; the first subquery starts the result set.
Its `AND`/`OR` is ignored, but `NOT` complements its results. Subsequent
`SUBQUERY` and `AND SUBQUERY` intersect results, `AND NOT SUBQUERY` subtracts,
`OR SUBQUERY` unions, `OR NOT SUBQUERY` unions with the complement within the
selected folders, and `OR EXCLUSIVE SUBQUERY` computes XOR. `AND`/`AND NOT` take precedence
over XOR, then `OR`/`OR NOT`; equal-precedence operators are left-associative.
An empty `SUBQUERY` searches all items within the selected folders; an empty `HAVING` is ignored.
Clause names are uppercase, and repeated `HAVING` clauses in a search are joined
with `AND`, each one as a whole. Baloo has no `NOT`: a query or subquery with
`NOT` stops with an error; use `HAVING` or `AND NOT SUBQUERY` instead. In `HAVING`,
`NOT` binds tightest, then `AND`, then `OR` (Baloo goes from left to right), and
`=` compares numbers as numbers. Options may appear between query terms. Quote shell operators and
retain inner quotes for literal values. The selected folders themselves are not
results. The combined results are sorted by modification date, newest first
(oldest first with `--sort modified`), by name with `--sort filename`, by size
with `--sort size`, or keep the order in which the searches found them with `--sort none`; `--offset`
and `--limit` apply after that.

#### Comparison Operators

- `:` : Contains (text comparison)
- `=` : Equal
- `==` : Case-sensitive equal (extended in Bagheera 'having' expressions)
- `!=` : Not equal (available only in Bagheera 'having' expressions)
- `!:` : Does not contain (available only in Bagheera 'having' expressions)
- `>`, `>=`, `<`, `<=` : Numeric and date comparisons

#### Logical Operators

- `AND` : Available in Baloo queries and Bagheera 'having' expressions
- `OR` : Available in Baloo queries and Bagheera 'having' expressions
- `NOT` : Available in Bagheera 'having' expressions

#### Parentheses Operators

Parentheses are supported in both Baloo queries and Bagheera 'having'
expressions.

#### Supported File Types

Use the `--type` flag or `type:` property: `Archive`, `Audio`, `Document`,
`Folder`, `Image`, `Presentation`, `Spreadsheet`, `Text`, `Video`.

#### Common Properties

These are some common properties available to use in queries (run `--help-query`
for the full list):

- **Common**: `filename`, `mimetype`, `modified`, `rating`, `tags`
- **Audio**: `Artist`, `Album`, `Duration`, `Genre`
- **Document**: `Author`, `PageCount`, `Title`
- **Media**: `Width`, `Height`, `Manufacturer`, `PhotoFlash`

Bagheera adds two properties that look in several at once:

- `musician:` looks in every music property: artist, album artist, composer,
  lyricist, performer, ensemble, arranger and conductor.
- `person:` looks in those, in the author and in the tags linked to the person
  in Bagheera Manager. In `HAVING` it leaves out the linked tags.

These two, `author:`, `artist:`, `composer:` and the other properties of people,
and `album:` find a name by any of its other names in Bagheera Manager.
`--no-aliases` searches the names as written.

Two more are shortcuts of other properties, also in `HAVING` and `SUBQUERY`:

- `folder:Photos` finds the folders with that word in their names: it is
  `type:folder AND filename:Photos`.
- `resolution>=1920x1080` compares the width and the height: it is
  `width>=1920 AND height>=1080`.

Baloo 6.32 and later do not find a phrase in a property with several values,
such as the artists of a duet, which also affects these names. The
[Search manual](doc/Bagheera%20Search%20User%20Manual%20(en).md#a-phrase-is-not-found-in-a-property-with-several-values)
explains how to find those files.

### BagheeraSearch Command Help

```text
usage: bagheerasearch [-h] [-d DIRECTORY] [-i] [-k] [-l LIMIT] [-o OFFSET] [-0] [-s SORT] [-t TYPE]
                      [-v] [--no-aliases] [--day DAY] [--month MONTH] [--year YEAR] [--help-query]
                      [--version]
                      [query]

An improved search tool for Baloo

positional arguments:
  query                 query [HAVING expression] [[operator] SUBQUERY query [HAVING expression]]...

options:
  -h, --help            show this help message and exit
  -d, --directory DIRECTORY
                        limit search to specified directory tree
  -i, --id              show document IDs
  -k, --konsole         show files using file:/ and quotes
  -l, --limit LIMIT     the maximum number of results
  -o, --offset OFFSET   offset from which to start the search
  -0, --null            end each result with a null character instead of a new line, writing it as
                        soon as it is found
  -s, --sort SORT       sorting criteria <auto|none|modified|filename|size>
  -t, --type TYPE       type of Baloo data to be searched
  -v, --verbose         Verbose mode
  --no-aliases          search the tags and names as written, without their aliases
  --day DAY             filter by the day of modification, --month is required
  --month MONTH         filter by the month of modification, --year is required
  --year YEAR           filter by the year of modification
  --help-query          show query syntax help
  --version             show version information
```
The full query syntax help is available by running:

```bash
    bagheerasearch --help-query
```

### 🌐 Internationalization (i18n)

BagheeraSearch messages and its query syntax help are available in
**English**, **Galician** and **Spanish**, following the system locale. The
clauses and operators of the query syntax (`HAVING`, `SUBQUERY`, `AND`...)
are always written in English; the date expressions can also be written in
Galician and Spanish (`MODIFICADO HOY`, `MODIFICADO HAI 3 DÍAS`).

## Bagheera Search GUI

**Bagheera Search GUI** (`bagheeragui`) runs the searches of Bagheera Search in
a window. The search bar accepts the whole query syntax, with `HAVING` and
`SUBQUERY`, and there are controls for the folder, the type, the order, the
dates, the limits and any number of subqueries.

- **Results:** a list with thumbnails, generated only for the rows on screen,
  which can be exported to a CSV file.
- **Baloo Information…**, in the context menu of a result, shows what the Baloo
  index knows about the file, as `balooshow -x` does: its document ID, dates,
  MIME type, properties and terms.
- **Reindex**, in that window, makes Baloo read the file again and replace all
  its information. Baloo has to be running and to index the folder. The file is
  not modified, but its change date (`changed`) is updated.

## BagheeraView

**BagheeraView** is an image viewer specifically designed for the KDE ecosystem.
Built with **Python** and **PySide6**, it leverages **Baloo** to deliver a
powerful, agile, and fluid metadata-based image management experience without
abandoning classic folder-based navigation.

### 🚀 Key Features

- **Enhanced Baloo Search:** Blazing fast image retrieval using the **KDE Baloo**
  indexing framework. It features advanced capabilities not natively available
  in **Baloo**—such as **subquery search** and **results exclusion**—provided
  that the **BagheeraSearch** library is available.
- **Versatile Thumbnail Grid:** A fluid and responsive browser for large
  collections, offering **Flat View**, multiple **Date View** modes, **Rating View**,
  and **Folder View** modes.
  File rotation and flipping are limited to verified single-frame JPEG and
  PNG, BMP and TIFF images of up to 8 bits per channel; RAW and other uncertain
  formats are left untouched. Files with multiple hard links are also protected.
  JPEG edits require ExifTool, and other supported formats require Exiv2.
- **Region Management:** Integrated computer vision to detect *faces* and *pets*
  within your photos and assign tag names. *Body*, *object*, and *landmark*
  regions are supported as well, but without automated computer vision
  detection.
- **Metadata Viewer:** A basic viewer and editor for **EXIF, IPTC, and XMP** data.
- **Tagging, Rating & Comments System:** Effortlessly manage tags, ratings, and
  comments that integrate directly with your filesystem's extended attributes
  and are natively used by **Baloo**.
- **Result Filtering:** Filter results by tags, filename, and discovered file
  extensions.
- **Duplicates Management:** A system to detect and manage duplicate images using
  perceptual hashing, including an image comparison form and an ignore list.
- **Image Similarity Management:** A search and discovery system to find visually
  similar images using FAISS vector indexing, featuring similarity threshold
  controls and match browsing.
- **People & Face Management:** A system to automatically detect and identify
  individuals in photos using facial recognition embeddings, including face
  tagging tools and person profile management.
- **Smart State Persistence:** The application remembers your workflow. Your
  **last used search**, **last used sort order**, and **view settings** are
  automatically saved and restored upon startup. When started directly with an
  image, the Information tab, flat view and ascending name order are selected
  instead.
- **Bookmarks:** Frequently used searches can be saved and reused.
- **Caching:** The thumbnail cache and image hashes are stored in highly
  performant local LMDB databases. Older PNG, WebP and RAW thumbnails are
  regenerated as needed to apply their image orientation.
- **Window Manager Support:** **X11** and **Wayland** are supported. Layouts
  can be saved on X11 or KDE Wayland, and restored on X11 or KDE Wayland
  (through KWin, which supplies the actual Wayland window-frame geometry).

### 🌐 Internationalization (i18n)

BagheeraView is designed for a global audience with localized interface
support. Initial supported languages include:

- **English** (Base development language)
- **Galician**
- **Spanish**

> **Note:** Following development consistency standards, all source code labels
> and developer logs are maintained in English.

Translations follow the KDE (KI18n) conventions: user-visible strings are
written in English in the code and wrapped in `i18nc("@context", "Text %1",
value)` (or `i18n`, `i18np`, `i18ncp`), and each application has its own
gettext catalog in `po/<lang>/<app>.po`. `Messages.sh` extracts the messages
(KDE *scripty* style) and `po/update_translations.sh` merges them into the
`.po` files and compiles the `.mo` catalogs for running from the source tree
(`--compile-only` just compiles). Package builds compile them automatically
(requires `msgfmt` from gettext).

### ⚙️ Configuration & Persistence

BagheeraView is built for workflow continuity. The application stores the
user's environment state in the local configuration files:

- **Restore Last Layout:** Your last active layout and preferences are
  automatically saved and restored every time you launch the app.
- **Keyboard Configuration:** All hotkeys can be fully customized and
  parameterized by the user.
- **Interface Language:** The application automatically detects the system locale
  and applies the corresponding translation on startup, or the user can
  manually force a preferred language.

## BagheeraTags

**BagheeraTags** is the Tags tab of BagheeraView as an application of its
own, to edit the tags of the files given on the command line (paths or
`file://` URLs):

```bash
bagheeratags ~/Pictures/2026/*.jpg
```

Installed with the suite, Dolphin offers *Edit Tags with Bagheera* at the
top level of the context menu of the selected files. For a user
installation in a virtual environment, copy the service menu and make it
executable (KIO only runs executable service menus outside the system
folders), and make sure `bagheeratags` is in the `PATH`:

```bash
install -Dm755 data/servicemenus/bagheeratags.desktop \
    ~/.local/share/kio/servicemenus/bagheeratags.desktop
```

- **Tags tab:** the same tag tree as the viewer, with the tags of the
  checked files (italic when only some of them have a tag), aliases, tag
  information and renaming. Searching, grouping and quick tags, which need
  the viewer, are not offered.
- **Files tab:** the files sorted by path, each with a check box. All are
  checked at start; Select All, Select None, Invert Selection, a click on
  the check box or Space on the highlighted rows change them, and the Tags
  tab follows. Changes not applied yet are kept when the checked files
  change. Add Files… adds several files at once; Remove (or Delete) takes
  the highlighted ones out of the list.
- **Apply** writes the changes to the checked files and keeps the window
  open, **OK** writes them and closes it, and **Cancel**, **Escape** or
  closing the window discard them.

It uses the viewer's configuration and data (language, tag filters, tag
information and aliases), also with `--config-dir` and `--data-dir`, and
is translated into Galician and Spanish like the other applications.

## Bagheera Manager

**Bagheera Manager** (`bagheeramanager`) shows the people, groups and albums
found in the metadata of the files indexed by Baloo, and the tags. The files are
not modified, except when a tag is renamed.

- **Lists:** the Persons, Authors, Musicians, Albums and Tags tabs list the
  names with their numbers of files. Each name has an information card and the
  list of its files, which can be opened in Bagheera Search GUI. The names are
  read in the background, again only when the index has changed (or with F5).
- **Names:** join the spellings of a name, with a suggestion of those that may
  be the same, add aliases, set its kind (person, group or organization), link
  tags to it and split a value that credits several names. Bagheera Search
  finds the files by any of those names.
- **Persons from tags:** create persons by hand, from a tag or from all the
  subtags of a tag. A filter shows the person tags linked to nobody.
- **Wikidata:** identify a name to add its other names, its kind and its links.
  Only the name looked for or the item chosen is sent.
- **Undo, export and import:** the changes to the names can be undone, and the
  names exported to a JSON file and imported from it.

It uses the viewer's configuration and data (language, tag information and
aliases), also with `--config-dir` and `--data-dir`. `--no-read` does not read
the names at start. It is translated into Galician and Spanish.

## KRunner

Bagheera includes a Plasma 6 D-Bus runner. Install the suite or select
`BAGHEERA_COMPONENTS=runner`; this also installs Search and Search GUI.
The runner needs the distribution's Python D-Bus and GObject bindings
(`dbus-python` and PyGObject), and `kde-open`. For a virtual environment,
create it with `--system-site-packages` so those bindings are available.

For a user or virtual-environment installation, register the interpreter
and runner with:

```bash
bagheera-runner --install
```

The full-search result opens Dolphin by default. To use Bagheera Search GUI
instead, install with `bagheera-runner --install --full-search bagheeragui`.
Reinstall with `--full-search dolphin` to change it back. Only the selected
application is offered.

Run that command using the installed environment, and keep it available.
Installation stops any running Bagheera runner service automatically, even if
it is busy with a search. Restart KRunner and enable Bagheera in its settings.
The service stops after two minutes without use, to free its memory, and
D-Bus starts it again with the next search.
The system package installs the D-Bus service and runner metadata directly.
If an older runner was installed in the user's data directory, its files
take precedence over the system package; run the new `bagheera-runner
--install` to replace that user registration.

Bagheera's runner does not need Plasma's own file search plugin, which can be
disabled in KRunner's settings to avoid duplicate results. It does need
Baloo's file indexing to be enabled, because it searches that index.

To remove the user registration, run `bagheera-runner --uninstall`, stop the
running service with `qdbus6 org.kde.runners.bagheera /App
org.kde.runners.bagheera.Quit`, and restart KRunner. This does not remove the
Python package or a system-wide runner installation.

Type `search help` for help, `search help examples` for examples, or
`search help types` to browse properties by type. Select `search help full`
to open the complete Search syntax reference in a read-only window. Searches
support Bagheera's `HAVING`, `SUBQUERY`, natural-language dates and
configured tag and person aliases. Results include an option to open the
complete search in the selected application, plus an action to open a result's
containing folder. KRunner shows 15 rows at most, shared with the other plugins
that find something; the complete search has no such limit.

Dolphin receives the query through `filenamesearch:`, searching file contents
from the root folder. To interpret it as a Bagheera query, configure Dolphin's
content-search helper as described in the
[Search manual](doc/Bagheera%20Search%20User%20Manual%20(en).md#dolphin-search).
Without that helper Dolphin uses its normal content search, which does not
understand Bagheera syntax. Dolphin also checks the query as a regular
expression before searching. A query with an error, such as an unfinished
`HAVING`, shows the error as a result.

The old runner's shortcuts remain, in lowercase or with a capital letter:

- `recently used` opens the recently used files and locations.
- `modified` opens the timeline, and `modified 2026-12-10` searches a day.
- `modified today`, `modified yesterday` and `modified two days ago`.
- `modified current week/month/year` and `modified last week/month/year`.
- `modified` followed by any other date of Bagheera Search, such as
  `modified last 2 weeks` or `modified 3 days ago`.

A shortcut is the whole query. To combine a date with other terms, or to
write it in Spanish or Galician, use uppercase, as in Bagheera Search:
`type:Image MODIFIED LAST 2 WEEKS`. Anything else after `modified` is an
ordinary search: `modified photos` looks for both words.

- - -
*Bagheera uses Baloo's documentation as a reference but extends it with custom
logic for a more robust CLI and graphical experience.*
