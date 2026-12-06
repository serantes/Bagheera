# Bagheera Search User Manual

## 1. Introduction

**Bagheera Search** is a high-performance search utility and library that enhances the standard **KDE Baloo** search experience. It allows users to locate files using a combination of file metadata, hierarchical tags, and advanced logical expressions.

## 2. Command Line Interface (CLI)

The primary way to interact with the search engine is via the `bagheerasearch` command.

### Basic Usage

```bash
bagheerasearch "your query terms" [options]
```

### Global Options

- `--help-query`: Shows detailed help regarding the supported query syntax.
- `--type [type]`: Filters results by file type (e.g., `image`, `video`, `audio`).
- `--id`: Displays document IDs.
- `--konsole`: Displays files using the `file:/` protocol and quotes.
- `--year [YYYY]`: Filters results by a specific year.
- `--month [MM]`: Filters results by month (requires `--year`).
- `--day [DD]`: Filters results by day (requires `--year` and `--month`).
- `--no-aliases`: Searches the tags as written, not by their aliases (see
  [Tag Aliases](#tag-aliases)).
- `--version`: Displays the current version of the **Bagheera Search**.

Without subqueries, the type and date filters apply to the main search. With
subqueries, they apply only to the items found inside the selected folders.

For more options, please consult the CLI help (`--help`).

### BagheeraGui

The graphical interface accepts `HAVING` and multiple `SUBQUERY` clauses in
the search bar. Use its controls rather than command-line options for the
directory, type, limit, offset and other filters. The advanced HAVING field
adds a filter to the main query. The optional subquery controls can add or
remove multiple subqueries, appended in their displayed order after those in
the search bar. Each has its own operator and HAVING filter. An active
subquery with an empty query searches all items in the selected folders.
Deactivating the controls preserves their contents for later use. The search
bar's syntax help describes the operators.

Clear icons erase the current text or reset a list to its default without
deleting its history. Hiding icons skips thumbnail generation and can improve
performance for large result sets. Long result paths are shortened in the
middle according to the column width; the full path remains available in the
tooltip and is used for opening and exporting.

---

## 3. Query Syntax

**Bagheera** Search supports Baloo's rich query syntax for keyword matching. Additionally, the `having` options support an even more advanced syntax for fine-grained filtering.

```text
query [HAVING expression] [[operator] SUBQUERY [query] [HAVING expression]]...
```

Each `HAVING` filters the immediately preceding search; an empty `HAVING` is
ignored and repeated `HAVING` clauses in a search are joined with `AND`, each
one as a whole: `HAVING "a OR b" HAVING c` is `(a OR b) AND c`.
An empty `SUBQUERY` searches all items in the folders selected by the main query. Clause names and
operators are uppercase. Options can be interspersed with the query:
after an option and its value, text continues in the current section. The whole
query may also be passed as a single quoted argument. Preserve inner quotes
where needed for literal values and quote shell operators such as `>` and `(`.
For example, `bagheerasearch 'filename="HAVING" SUBQUERY'` searches for the
literal value `HAVING` in the main query. The old `--having`, `--subquery`, and
`--subquery-having` options and their short aliases are no longer supported.

### Logical Operators

Combine multiple criteria using uppercase logical operators:

- `AND`: Both conditions must be true.
- `OR`: At least one condition must be true.
- `NOT`: Inverts the following condition (only available within `having` options).
  **Baloo** has no `NOT`: a query or subquery with `NOT` stops with an error
  instead of finding nothing. Use `HAVING "NOT tags=Work"` (or
  `HAVING tags!=Work`) or `AND NOT SUBQUERY` to leave files out.
- `(...)`: Use parentheses to group expressions and define the order of evaluation.

**Baloo** evaluates `AND` and `OR` from left to right, without precedence:
`a OR b AND c` is `(a OR b) AND c`. `HAVING` follows the usual precedence
instead (see [Having](#8-having)); use parentheses when in doubt.

**Example:** `bagheerasearch 'type:Image AND modified>=2025-01-01 AND (tags:vacaciones OR tags:summer) HAVING NOT (tags:work OR tags:trabajo)'`

### Property Filters

Filter by specific file metadata using the `property <operator> value` syntax. When using having options, you can also use `property <operator> property` to compare two different metadata fields.

| Property   | Description                                                                       |
| ---------- | --------------------------------------------------------------------------------- |
| `tags`     | Keywords or labels assigned to the file.                                          |
| `rating`   | File rating (from 1 to 10).                                                       |
| `filename` | The name of the file.                                                             |
| `height`   | Image height in pixels.                                                           |
| `width`    | Image width in pixels.                                                            |
| `type`     | The file **Baloo** type (a full list of available types is provided in Chapter 6) |
| `mimetype` | The file mimetype (e.g., `jpeg`).                                                 |

A full list of available properties is provided in Chapter 7.

### Comparison Operators

**Bagheera** supports various ways to compare values:

- `=`: Equals.
- `==`: Strict equality (case-sensitive), available only with `having` options or equal comparison on date properties to avoid hour/minute/second comparison.
- `!=`: Not equal, available only with `having` options.
- `>` / `<`/ `>=`/ `<=`: Greater than, less than, greater than or equal to, less than or equal to (for numeric values and dates).
- `:`:  Contains or starts with (case-insensitive).
- `!:`: Does not contain, available only with `having` options.

**Examples:**

- **Find large images**: `bagheerasearch "width > 1920" AND "height > 1080"`
- **Find specific ratings**: `bagheerasearch rating = 5`
- **Property-to-Property comparison**: `bagheerasearch --type image HAVING "width > height"` (finds landscape images).

---

## 4. Advanced Date Parsing

One of **Bagheera's** standout features is its **English Natural Language Date Parser**, which allows you to filter files by their modification date using human-readable strings.

### Supported Expressions

The first word of an expression (`MODIFIED`) must be written in uppercase.

- `MODIFIED TODAY` or `MODIFIED THIS DAY`: Files changed today.
- `MODIFIED YESTERDAY` or `MODIFIED LAST DAY`: Files changed during the previous day.
- `MODIFIED THIS WEEK`, `MODIFIED THIS MONTH`, `MODIFIED THIS YEAR`: Files changed since the start of the current week (Monday), month or year.
- `MODIFIED LAST WEEK`, `MODIFIED LAST MONTH`, `MODIFIED LAST YEAR`: Files changed during the previous calendar week, month or year.
- `MODIFIED LAST [N] DAYS`: Files changed within the last N days, today included (e.g., `MODIFIED LAST 7 DAYS`). `WEEKS`, `MONTHS` and `YEARS` count back the same way from today.
- `MODIFIED [N] DAYS AGO`: Files changed on that day. With `WEEKS`, `MONTHS` or `YEARS`, files changed during that calendar week, month or year (e.g., `MODIFIED 1 YEAR AGO` is the whole previous year).
- **Number Conversion**: You can use words from ONE to TWENTY instead of digits (e.g., `MODIFIED LAST TWO DAYS`).

### Galician and Spanish

The same expressions can be written in Galician and Spanish, whatever the language of the system, so a saved search works everywhere. The first word, `MODIFICADO`, must be in uppercase; accents and articles are optional (`MODIFICADO ULTIMOS 7 DIAS`, `MODIFICADO SEMANA PASADA`).

| English | Spanish | Galician |
| --- | --- | --- |
| `MODIFIED TODAY` | `MODIFICADO HOY` | `MODIFICADO HOXE` |
| `MODIFIED YESTERDAY` | `MODIFICADO AYER` | `MODIFICADO ONTE` |
| `MODIFIED THIS WEEK` | `MODIFICADO ESTA SEMANA` (`ESTE DÍA`, `ESTE MES`, `ESTE AÑO`) | `MODIFICADO ESTA SEMANA` (`ESTE DÍA`, `ESTE MES`, `ESTE ANO`) |
| `MODIFIED LAST WEEK` | `MODIFICADO LA SEMANA PASADA` (`EL DÍA/MES/AÑO PASADO`) | `MODIFICADO A SEMANA PASADA` (`O DÍA/MES/ANO PASADO`) |
| `MODIFIED LAST 7 DAYS` | `MODIFICADO LOS ÚLTIMOS 7 DÍAS` (`LAS ÚLTIMAS 2 SEMANAS`) | `MODIFICADO OS ÚLTIMOS 7 DÍAS` (`AS ÚLTIMAS 2 SEMANAS`) |
| `MODIFIED 3 DAYS AGO` | `MODIFICADO HACE 3 DÍAS` | `MODIFICADO HAI 3 DÍAS` |
| `ONE` … `TWENTY` | `UNO`/`UN`/`UNA` … `VEINTE` | `UN`/`UNHA` … `VINTE` |

Number words are numbers only inside an expression: `One Direction MODIFIED TODAY` still searches for `One Direction`.

---

## 5. Tag Management

**Bagheera** handles tags with high precision, including the hierarchical tags often used in KDE/Dolphin.

### Hierarchical Tags

Tags are stored with a path-like structure (e.g., `Person/Julia`).

- **Searching**: Use `tags=Julia` to find anything tagged with "Julia" regardless of the parent category.
- **Explicit Matching**: `tags="Person/Julia"` looks for the words of the path in that order. **Baloo** matches the words of the tags, not whole tags, so it also finds `Person/Julia Roberts`. For an exact match, filter with `HAVING`: `HAVING 'tags="Person/Julia"'`.

### Known Behaviors & Tips

- **Space Handling**: To search for tags containing spaces (e.g., "María Callas"), quote the value, `tags:"María Callas"`, or use underscores: `tags=María_Callas`. You can also search for the individual parts: `tags:Maria AND tags:Callas`.
- **Normalization**: Both **Baloo** and **Bagheera** automatically handle accents and diacritics. Searching for `tags:vacacion` will match "Vacación".

### Tag Aliases

**Bagheera Image Viewer** can give any tag aliases: other names of a person (a
nickname, a former or stage name, the name in another script), the official
and common names of a place (Kinkaku-ji and Rokuon-ji), synonyms...
**Bagheera Search** reads them and finds a tag by any of its names:

- A `tags:` or `tags=` term whose value is an alias also looks for the tags
  with that alias: `tags:Anita` becomes `(tags:Anita OR tags="Person/Ana García")`.
  An alias of several people finds all of them. The comparison ignores case,
  accents and katakana versus hiragana.
- In `HAVING`, the aliases of the tags of a file count as tags of the file:
  `HAVING "tags=Anita"` keeps the files tagged `Person/Ana García`.
- The aliases of a tag also apply to its subtags: if `Travel/Xapón` has the
  alias `Nihon`, `tags=Nihon` finds the files tagged `Travel/Xapón/Kyoto`,
  both in the query and in `HAVING`.
- An alias replaces a whole name, not a level of a path:
  `tags:"Travel/Nihon/Kyoto"` does not find `Travel/Xapón/Kyoto`.
- `-v` shows the query with the aliases, and `--no-aliases` searches the tags
  as written.
- The aliases are read from the data folder of Bagheera Image Viewer. When it
  uses another one (its `--data-dir` option), set the same folder in the
  `BAGHEERA_DATA_DIR` environment variable to search with its aliases.

---

## 6. Supported types

The following types, to use in `--type` option or `type` property, are supported:

- Archive
- Folder
- Audio
- Video
- Image
- Document
  - Spreadsheet
  - Presentation
- Text

---

## 7. Supported searchable properties

Properties are grouped by file type for easier reference.

### All Files

- filename
- mimetype (Note: You cannot search for full strings like `"text/plain"`. Search for individual words: `mimetype:text AND mimetype:plain`)
- modified (Formatted as yyyy-MM-dd. Note: use always '==' instead of '=' to avoid hour/minute/seconds comparison)
- rating
- tags
- type
- userComment (Note: Use underscores (_) instead of spaces, or search for individual words, as exact searches with quotes and spaces are not supported by the **Baloo engine**)

### Audio

- Album
- AlbumArtist
- Artist
- BitRate
- Channels
- Comment
- Composer
- Duration (Value in seconds; e.g., `'duration > 300'` for files longer than 5 minutes)
- Genre
- Lyricist
- ReleaseYear
- SampleRate
- TrackNumber

### Documents

- Author
- Copyright
- CreationDate (Formatted as yyyy-MM-dd. Note: inconsistent in **Baloo** with '==' comparison; use only in `having` options to obtain reliable results).
- Generator
- Keywords
- Language
- LineCount
- PageCount
- Publisher
- Subject
- Title
- WordCount

### Media

- AspectRatio
- FrameRate
- Height
- Width

### Images

- ImageDateTime (Formatted as yyyy-MM-dd. Note: inconsistent in **Baloo** with '==' comparison; use only in `having` options to obtain reliable results).
- ImageMake
- ImageModel
- ImageOrientation
- PhotoApertureValue
- PhotoDateTimeOriginal
- PhotoExposureBiasValue
- PhotoExposureTime
- PhotoFlash
- PhotoFNumber
- PhotoFocalLength
- PhotoFocalLengthIn35mmFilm
- PhotoGpsAltitude
- PhotoGpsLatitude
- PhotoGpsLongitude
- PhotoISOSpeedRatings
- PhotoMeteringMode
- PhotoPixelXDimension
- PhotoPixelYDimension
- PhotoSaturation
- PhotoSharpness
- PhotoWhiteBalance

### Other available properties

The following properties are undocumented but available in the source code. They may or may not work, but are worth trying:

- AssistiveAlternateDescription
- Arranger
- AudioCodec
- ColorSpace
- Compilation
- Conductor
- Description
- DiscNumber
- Ensemble
- Label
- License
- Location
- Lyrics
- Manufacturer
- Model
- Opus
- OriginUrl
- OriginEmailSubject
- OriginEmailSender
- OriginEmailMessageId
- Performer
- PixelFormat
- ReplayGainAlbumPeak
- ReplayGainAlbumGain
- ReplayGainTrackPeak
- ReplayGainTrackGain
- TranslationUnitsTotal
- TranslationUnitsWithTranslation
- TranslationUnitsWithDraftTranslation
- TranslationLastAuthor
- TranslationLastUpDate
- TranslationTemplateDate
- VideoCodec

---

## 8. Having

The `HAVING` clause allows you to filter the results returned by **Baloo**. It supports the standard **Baloo** syntax plus the `NOT` operator. A word without a property is looked for in the file path: `HAVING "NOT pdf"` drops the files whose path contains `pdf`. Quote or escape shell operators like `>`, `>=`, `<` or `<=`.

Additionally, you can use:

- `==` (case-sensitive equal, behavior is not the same as '==' in Baloo)
- `!=` (not equal)
- `!:` (does not contain)
- Property-to-property comparison (e.g., `width > height`).
- `created`: A **Bagheera-specific** property for file creation dates (Formatted as `yyyy-MM-dd`).

### Important Remarks

- **Precedence**: `NOT` binds tightest, then `AND`, then `OR`, and conditions written one after another are joined with `AND`: `a OR b c` is `a OR (b AND c)`. This is not the order of **Baloo**, which goes from left to right. `AND`, `OR` and `NOT` must be uppercase, and are only values when quoted: `tags="NOT"`.
- **Case Sensitivity**: All text comparisons are case-insensitive unless `==` is used.
- **Numbers**: `=`, `!=`, `>`, `<`, `>=` and `<=` compare numbers when both values are numbers: `rating=05` finds the files rated 5 and `width=1920.0` the images 1920 pixels wide. Other values are compared as texts.
- **Empty Values**: You can check for the presence or absence of values using empty quotes. For example, `tags!=""` matches any file with at least one tag, while `tags=""` matches files with no tags.
- **Missing Values**: A file without a property (an unrated file has no `rating`) only matches `!=` and `!:` comparisons with a value. For example, `rating<4` does not match unrated files: use `rating=""` to find them, `NOT rating>0` to find the files unrated or rated 0, or `rating<4 OR rating=""` to include them.
- **Tag Levels**: Comparisons are performed against the full tag path and each individual level. A file tagged `Person/María Callas` matches `Maria`, `María`, `Callas`, `Person`, and the full string changing spaces for underscores.
- **Lists of Values**: With the tags of a file, `=`, `:` and the other positive comparisons hold when one tag matches; `!=` and `!:` hold when no tag matches. `tags!=Urgent` is the same as `NOT tags=Urgent`: it drops every file tagged `Urgent`, whatever its other tags.
- **Values and Properties**: A quoted value is always a text: `tags="Location"` looks for that tag. An unquoted name of a property compares the two properties (`width > height`). Unquoted numbers and dates are always values.
- **Character Limit**: Unlike **Baloo**, the 3-character minimum limit for string values is not enforced within `having` options.
- **Quotes**: Values with spaces or with symbols other than `.`, `/` and `-` must be quoted: `HAVING 'tags="Science Fiction"'`. Letters of any script need no quotes: `HAVING 'tags=マリア tags=María'`.
- **Syntax Errors**: A `HAVING` clause with a syntax error stops the search with an error message.
- **Speed**: Conditions that **Baloo** can look for itself (a single tag word with `=`, and `rating`, `width`, `height` or `modified` compared with a number or a date, joined with `AND`) are also sent to **Baloo**, so the expression is evaluated on far fewer files. The results are the same.

---

## 9. Subqueries

The main query selects folders; each `SUBQUERY` searches inside those folders.
The global directory restricts the main query, while `--type`, `--year`,
`--month` and `--day` filter only the subquery results, not the folders selected
by the main query. The first subquery starts the
result set: a preceding `AND`, `OR` or `OR EXCLUSIVE` is ignored, but `NOT`
complements its results. Subsequent results are combined by file ID:

For a `--type` other than `Folder`, directories are excluded even if Baloo's
index incorrectly classifies them as that type.

- `SUBQUERY` or `AND SUBQUERY`: intersection.
- `AND NOT SUBQUERY`: difference.
- `OR SUBQUERY`: union.
- `OR NOT SUBQUERY`: union with the complement of the subquery.
- `OR EXCLUSIVE SUBQUERY`: symmetric difference (XOR).

The complement consists of indexed items in the selected folders that meet the
subquery type and date filters and are absent from that subquery's filtered
results. If the main query selects no folders, the result is empty.
`AND` and `AND NOT` have precedence over `OR EXCLUSIVE`, which has precedence
over `OR` and `OR NOT`. Operators at the same precedence are evaluated left to
right. Each search can have its own `HAVING`. Results retain the order of their
first appearance in the searches; `--offset` and `--limit` apply after the set
operations. The ordering requested by `--sort` applies separately to each search,
not globally to the combined result.

**Example:** Find documents modified last week inside folders matching "Project".

```bash
bagheerasearch --type Document Project AND SUBQUERY "MODIFIED LAST WEEK"
```

---

## 10. Examples

Here are some practical examples of how to use **Bagheera Search** effectively:

```bash
# Images taken today.
bagheerasearch --type image MODIFIED TODAY

# Landscape is not tagged as "Work".
bagheerasearch --type image HAVING "width > height AND NOT tags:Work"

# Find high-rated files one year ago.
bagheerasearch "rating >= 9 AND MODIFIED 1 YEAR AGO"

# Complex multi-criteria search.
bagheerasearch "(tags:cosplay OR tags:portrait) AND width < 1000 AND rating > 0"

# Get files matching Baloo inside folders matching KDE in "~/Documents".
bagheerasearch --directory '~/Documents' KDE SUBQUERY Baloo

# Get presentations matching Baloo or Bagheera inside folders matching KDE.
bagheerasearch --directory '~/Documents' KDE SUBQUERY Baloo OR SUBQUERY Bagheera --type Presentation

# Get files tagged as "Science" ignoring "Science Fiction" tag.
bagheerasearch tags=Science HAVING "NOT tags=Fiction"
```

---

## 11. Troubleshooting

### Incorrect or missing results

Ensure **Baloo** is enabled and has finished indexing, use `balooctl status` or `balooctl6 status` and check that `Indexer state` is `Idle`. Bagheera reads the Baloo database located at `~/.local/share/baloo/index`.

### Dependency Issues

Bagheera requires the compiled C++ wrapper `libbaloo_wrapper.so`. If the tool fails to start, ensure you have the `KF6Baloo` and `Qt6Core` development headers installed and reinstall the package to trigger the `setup.py` compilation.
