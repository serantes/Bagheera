# Bagheera Search User Manual

## 1. Introduction

**Bagheera Search** is a high-performance search utility and library that enhances the standard **KDE Baloo** search experience. It allows users to locate files using a combination of file metadata, hierarchical tags, and advanced logical expressions.

It can be used from the [command line](#2-command-line-interface-cli), in its [own window](#3-graphical-interface), in the search bar of Bagheera Image Viewer (with its Bagheera search engine), in [Dolphin](#dolphin-search) and in [KRunner](../README.MD#krunner). The query syntax is the same in all of them.

## 2. Command Line Interface (CLI)

The primary way to interact with the search engine is via the `bagheerasearch` command.

### Basic Usage

```bash
bagheerasearch "your query terms" [options]
```

### Global Options

What is searched:

- `-d`, `--directory [folder]`: Searches only in that folder and those inside it.
  It accepts `~` and relative paths.
- `-t`, `--type [type]`: Filters results by file type, such as `image`, `video` or
  `audio` (see [Supported types](#7-supported-types)).
- `--year [YYYY]`: Filters results by the year they were modified.
- `--month [MM]`: Filters results by the month they were modified (requires
  `--year`).
- `--day [DD]`: Filters results by the day they were modified (requires `--year`
  and `--month`).
- `--no-aliases`: Searches the tags and the names as written, not by their aliases
  (see [Tag Aliases](#tag-aliases) and
  [People, groups and albums](#people-groups-and-albums)).

Which results are shown:

- `-s`, `--sort [order]`: Orders the results: `auto` (the last modified first, as
  without the option), `modified` (those modified longest ago first), `filename`
  (by name), `size` (the largest first) or `none` (as they are found).
- `-l`, `--limit [N]`: Shows N results at most (none with 0).
- `-o`, `--offset [N]`: Skips the first N results.

How they are shown:

- `-i`, `--id`: Adds to each result the ID of the document in Baloo.
- `-k`, `--konsole`: Shows the files with the `file:/` protocol and quotes.
- `-0`, `--null`: Ends each result with a null character instead of a new
  line and writes it as soon as it is found, for programs that read the
  results, such as `xargs -0` or the Dolphin search. Errors and warnings go
  to the standard error output.
- `-v`, `--verbose`: Also shows the query, with the aliases added to it, the
  options, how many files were found and how long it took.

Help:

- `-h`, `--help`: Shows a summary of all the options.
- `--help-query`: Shows detailed help on the supported query syntax.
- `--version`: Shows the version of **Bagheera Search**.

For scripts, the exit status is 0 when the search finishes, even without
results; 2 when an option or a date is wrong; 130 when it is stopped with
`Ctrl+C`, so the list is not complete; and 1 with any other error.

```bash
# The 20 largest images of those modified in June 2025.
bagheerasearch --type image --year 2025 --month 6 --sort size --limit 20
```

Without subqueries, the type and date filters apply to the main search. With
subqueries, they apply only to the items found inside the selected folders.

### Dolphin search

Dolphin searches the contents of the files with the script
`kio-filenamesearch-grep` of kio-extras, in `/usr/share/kio_filenamesearch/`,
which runs an external program such as ripgrep. With the following script in
its place, Dolphin searches with Bagheera Search: the text of the search bar
is a query of Bagheera Search, with `HAVING` and `SUBQUERY`, and the results
are the indexed files of the folder and its subfolders.

Save it as `~/.local/share/kio_filenamesearch/kio-filenamesearch-grep` and make
it executable (`chmod +x`). That copy takes precedence over the one of the
system, and the updates of kio-extras do not overwrite it. Delete it to get the
Dolphin search back as it was.

```sh
#!/bin/sh
# Dolphin search with Bagheera Search: the text searched is a query of
# Bagheera Search over the indexed files of the folder and its subfolders.
set -ef

case $1 in
    --check)
        # Without bagheerasearch --null, Dolphin uses its own search.
        bagheerasearch --help 2>/dev/null | grep -q -- '--null' || exit 127
        ;;
    --run)
        exec bagheerasearch --null -d "$PWD" -- "$2"
        ;;
    *)
        echo "Invalid argument: $1" >&2
        exit 1
        ;;
esac
```

- Dolphin uses the script when it searches the contents of the files without
  the file indexer.
- Only the folders that Baloo indexes have results: in the others the search
  finds nothing.
- The script requires the `--null` option of `bagheerasearch`. Without it,
  Dolphin uses its own search.
- Dolphin checks the text as a regular expression before the search: a query
  with a parenthesis that is not closed is rejected as "Invalid search query".
- Dolphin shows the errors of the query, such as a wrong `HAVING` expression.

---

## 3. Graphical Interface

**Bagheera Search GUI** makes the same searches in a window. Open **Bagheera
Search** from the application menu, or run `bagheeragui`.

![Bagheera Search GUI - A search](BagheeraGui%20-%20search%20(en).png)

The screenshot shows the landscape photos of the `Travel` folder with the tag
`Portugal`, rated 8 or more (4 stars) and modified this year. The text goes in
the search bar, and the rest is chosen with the controls.

### Searching

1. Write the query in the search bar. It accepts the whole
   [query syntax](#4-query-syntax), with `HAVING` and `SUBQUERY`. While you
   write, it [suggests](#suggestions-while-writing) what can come next.
2. Choose the filters you need. All of them are optional.
3. Press **Enter** or **Search**. While it searches, the button becomes
   **Cancel**.

The bar under the results tells how many are shown, and warns about what may
explain them: a name in the query or in **Having** that is not a property, a
value that the property cannot have, or a folder that is not in the Baloo index. Changing the query or a filter goes back to the first page, and
the arrows of the pages are disabled until you search again.

| Control | What it does |
| --- | --- |
| **Directory** | Searches only in that folder and those inside it. While you write, it offers folders. The **...** button chooses it. |
| **Type** | Shows only one type of file. For the types not in the list, write `type:` in the query. |
| **Order** | Which results go first (see below). |
| **Hide Icons** | Hides the thumbnails, which are then not read. |
| **Having** | Adds a filter to the main query (see [Having](#9-having)). Write it without outer quotes: `NOT tags=Work`. |
| **Max Results** | How many results each page has: 100, unless you change it. With 0, all of them are shown. |
| **Offset** | How many results are skipped. The arrows next to it go to the previous and next pages. |
| **Year**, **Month**, **Day** | Show only the files modified then. The month needs a year, and the day a month. |

The command line options, such as `--type image`, cannot be written in the search
bar: use the controls.

**Order** has these options:

* **Auto**: the last modified first.
* **Modified**: the opposite, those modified longest ago first.
* **Filename**: by name, from A to Z, whatever the folder. `IMG_9` goes before
  `IMG_10`.
* **Size**: the largest first. The sizes are read from the disk, so a search with
  many results in a slow disk or a network folder takes longer.
* **None**: as they are found.

It orders all the results, not only those of the page. Clicking the title of a
column sorts only the page shown, and those of the next searches, until you choose
another **Order**.

The buttons next to the fields:

* **Syntax Help**: shows examples of what can be written there.
* **Clear value**: empties the field, or returns a list to its first option.
* **Clear History** (the broom): forgets the previous values of that field, after
  asking. Each field keeps the last 25.
* **Clear**, next to **Search**: empties all the fields and the results. It does
  not delete the histories.

If a tag is renamed in another application of the suite, the fields and their
previous values get its new name.

When you close the window, its fields are kept for the next time. A search opened
from Bagheera Manager or KRunner does not use the filters of the last time, only its
limit and its order.

### Subqueries

![Bagheera Search GUI - Subqueries](BagheeraGui%20-%20subqueries%20(en).png)

A [subquery](#10-subqueries) searches inside the folders found by the main query.
You can write it in the search bar or use the controls:

1. Write in the search bar what the **folders** have to match.
2. Check **Activate Subquery**.
3. Write in **Subquery** what the **files** inside them have to match. If it is
   empty, all the files are found.
4. Press **+ Add subquery** to combine it with another one, and choose its
   **Operator**. The **-** button removes it.

The screenshot looks in the folders named `Portugal` for the images with the tag
`Sunset` rated 8 or more, and takes out (**AND NOT**) those with the tag `Family`,
which is in the second subquery. In the search bar it would be:

```text
filename:Portugal SUBQUERY tags:Sunset HAVING rating>=8 AND NOT SUBQUERY tags:Family
```

* The **Operator** of the first subquery has no effect, unless it has **NOT**: then
  the files that do not match it are searched for.
* Each subquery has its own **Having**. The one above, in **Advanced**, is for the
  main query.
* The type and date filters apply to the files, not to the folders.
* The subqueries of the controls are added after those in the search bar, in the
  order shown.
* Unchecking **Activate Subquery** does not delete them.

### Results

* **Double-click** a result to open it.
* The **thumbnails** are those of the cache of the desktop, which Dolphin and other
  programs also use, for videos and documents too. When that of an image is missing, it
  is made and added to that cache, except in encrypted volumes: it would be readable
  once they are closed.
* **Long paths** are shortened in the middle. Hover over one to read it whole.
* The line at the bottom says which results are shown, or why the search failed.
* The last button of the search bar (**…**) opens a menu with **Export to CSV…**,
  which saves the path and the type of the results of the page to a file;
  **Bagheera Search Handbook** (**F1**), which opens this manual in the language
  of the application; and **About Bagheera Search**, which shows its version. The
  sections of the manual are in a tree at the left, and the field at the top
  searches its text, even if you type it without accents: **Enter** or **F3** goes
  to the next match and **Shift+F3** to the previous one.

The context menu of a result has:

* **Open**: with the default application or with another one, whose program is chosen
  on the disk.
* **Open location**: shows the file in its folder, in Dolphin.
* **Baloo Information…**: see below.
* **Clipboard**: copies the path of the file, that of its folder or its URL.

If the file no longer exists, or its drive is not mounted, the menu says **File not
found** and only has **Clipboard**.

### Baloo Information

![Bagheera Search GUI - Baloo Information](BagheeraGui%20-%20baloo%20information%20(en).png)

**Baloo Information…** shows what the **Baloo** index knows about the file, the same
as `balooshow6 -x`. It is useful to find out why a file is not found: what is not
here cannot be searched for.

* **Internal name** is the name of the property in the queries, such as `width`.
* **Cached properties** are its metadata, and **Internal information**, further down,
  the terms by which it is found: its name, its tags and its text.
* Select a row to read its whole value below.
* **Ctrl+C** copies the selected rows, and **Copy All** the whole table.

**Reindex** makes Baloo read the file again and replace all its information, as
`balooctl6 clear` and `balooctl6 index` would, but without taking the file out of the
index meanwhile. Use it when the information is old or incomplete.

* It takes about a second, or a few more if the file was modified or reindexed in
  the last two minutes.
* Baloo has to be running and has to index the folder, and the file has to be yours.
* The content of the file and its modification date stay the same. Its change date
  (`changed`) becomes the current one.

Bagheera Manager has the same window in the context menu of its **Files** tab.

### Suggestions While Writing

The search bar and the **Having** and **Subquery** fields suggest what can be written
at the cursor, with a short description:

* **Properties**, and after them the comparison operators. After `type:`, the file types.
* **AND**, **OR**, `HAVING` and `SUBQUERY` after a word or a condition.
* `!=`, `!:`, `changed` and the conditions with `NOT` only in a `HAVING` expression,
  because the query does not accept them.
* **Date expressions** such as `MODIFIED TODAY`, in the language of the system or in the one
  you are writing. Write a number to get more: `MODIFIED LAST 2` offers days, weeks, months
  and years.
* **Previous searches** that contain what is written. They replace the whole text.

Choose a suggestion with the arrows and **Enter**, or with the mouse. **Tab** completes
the word with the first suggestion. With none selected, **Enter** searches. **Ctrl+Space**
opens the suggestions at any time, and **Esc** closes them.

### Keyboard Shortcuts

| Key | Action |
| --- | --- |
| Enter | Searches, from the search bar or from any filter that is written. |
| Ctrl+F | Goes to the search bar. |
| Ctrl+Space | Shows the suggestions. |
| Ctrl+Home | Goes back to the first page of results. |

### Settings

The language is that of the system. The `BAGHEERA_LANG` environment variable chooses
another one (`en`, `es` or `gl`). The fields and the histories are kept in
`~/.config/iserantes/bagheera/bagheeraguirc`.

## 4. Query Syntax

**Bagheera** Search supports Baloo's rich query syntax for keyword matching. Additionally, the `HAVING` clause supports an even more advanced syntax for fine-grained filtering.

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

An apostrophe that is never closed is part of the word: `rock '90s HAVING
rating>=8`. A double quote that is not closed before a `HAVING` or `SUBQUERY`
stops the search with an error.

### Logical Operators

Combine multiple criteria using uppercase logical operators:

- `AND`: Both conditions must be true.
- `OR`: At least one condition must be true.
- `NOT`: Inverts the following condition (only available in `HAVING`).
  **Baloo** has no `NOT`: a query or subquery with `NOT` stops with an error
  instead of finding nothing. Use `HAVING "NOT tags=Work"` (or
  `HAVING tags!=Work`) or `AND NOT SUBQUERY` to leave files out.
- `(...)`: Use parentheses to group expressions and define the order of evaluation.

**Baloo** evaluates `AND` and `OR` from left to right, without precedence:
`a OR b AND c` is `(a OR b) AND c`. `HAVING` follows the usual precedence
instead (see [Having](#9-having)); use parentheses when in doubt.

**Example:** `bagheerasearch 'type:Image AND modified>=2025-01-01 AND (tags:holidays OR tags:summer) HAVING NOT (tags:work OR tags:office)'`

### Property Filters

Filter by specific file metadata using the `property <operator> value` syntax. In `HAVING`, you can also use `property <operator> property` to compare two different metadata fields.

| Property   | Description                                                          |
| ---------- | -------------------------------------------------------------------- |
| `tags`     | Keywords or labels assigned to the file.                             |
| `rating`   | File rating, from 1 to 10. Each star is 2: `rating=8` is 4 stars.    |
| `filename` | The name of the file.                                                |
| `height`   | Image or video height in pixels.                                     |
| `width`    | Image or video width in pixels.                                      |
| `type`     | The file **Baloo** type (see [Supported types](#7-supported-types)). |
| `mimetype` | The file MIME type (e.g., `jpeg`).                                   |

The full list is in [Supported searchable properties](#8-supported-searchable-properties).

**Baloo** finds nothing for a name that is not a property, as in `artits:Queen` or
`Alien: Romulus`. The search gives a warning, and a quoted text looks for its
words: `"Alien: Romulus"`.

It finds nothing either for a value that the property cannot have. The search
gives a warning with what it has to be:

| Properties | Values | Not these |
| --- | --- | --- |
| `rating`, `width`, `duration`... | Whole numbers | `rating:high`, `width>1920px`, `tracknumber=08` |
| `photofnumber`, `framerate`... | Numbers, with a point | `photofnumber>2,8` |
| `type` | One of the [supported types](#7-supported-types) | `type:Picture`, `type:jpeg` (that is `mimetype:jpeg`) |
| `modified` | Whole dates | `modified:2025`, `modified>2025-6-1` |
| `imagedatetime`, `photodatetimeoriginal`, `creationdate` | A year with `:`, or whole dates with `>`, `>=`, `<` and `<=` | `imagedatetime:2025-06-10`: use `imagedatetime>=2025-06-10 imagedatetime<2025-06-11` |

A number with decimals finds the files that show it, whatever digits the index keeps:
`photofnumber=3.3` finds the photos with that aperture, which is 3.299999952316284
there. The index of **Baloo** has no signs: in a query, `photoexposurebiasvalue=-1.5`
also finds 1.5, and `photogpslongitude<0` does not find the west. Use `HAVING` with
negative numbers.

What only `HAVING` has (`NOT`, `!=`, `!:`, `changed`, `path` and the comparison of
two properties) stops a query or a subquery with an error instead of finding
nothing.

### Comparison Operators

**Bagheera** supports various ways to compare values:

- `=`: Equals.
- `==`: Strict equality (case-sensitive), available only in `HAVING`. In the **Baloo** query it is the same as `=`.
- `!=`: Not equal, available only in `HAVING`.
- `>` / `<`/ `>=`/ `<=`: Greater than, less than, greater than or equal to, less than or equal to (for numeric values and dates). With a date, **Baloo** compares with the start of that day: `modified>2025-06-10` also finds the files of that day and `modified<=2025-06-10` leaves them out. Use `>=` and `<`: `modified>=2025-06-10 modified<2025-06-11` is that day.
- `:`:  Contains or starts with (case-insensitive). In the **Baloo** query it looks for words, not for a text inside the value (see [A phrase is not found in a property with several values](#a-phrase-is-not-found-in-a-property-with-several-values)).
- `!:`: Does not contain, available only in `HAVING`.

**Examples:**

- **Find large images**: `bagheerasearch "width > 1920" AND "height > 1080"`
- **Find specific ratings**: `bagheerasearch rating = 5`
- **Property-to-Property comparison**: `bagheerasearch --type image HAVING "width > height"` (finds landscape images).

---

## 5. Advanced Date Parsing

One of **Bagheera's** standout features is its **natural language date parser**, which allows you to filter files by their modification date using human-readable strings.

### Supported Expressions

The first word of an expression (`MODIFIED`) must be written in uppercase.

- `MODIFIED TODAY` or `MODIFIED THIS DAY`: Files modified today.
- `MODIFIED YESTERDAY` or `MODIFIED LAST DAY`: Files modified during the previous day.
- `MODIFIED THIS WEEK`, `MODIFIED THIS MONTH`, `MODIFIED THIS YEAR`: Files modified since the start of the current week (Monday), month or year.
- `MODIFIED LAST WEEK`, `MODIFIED LAST MONTH`, `MODIFIED LAST YEAR`: Files modified during the previous calendar week, month or year.
- `MODIFIED LAST [N] DAYS`: Files modified within the last N days, today included (e.g., `MODIFIED LAST 7 DAYS`). `WEEKS` counts N × 7 days the same way. `MONTHS` and `YEARS` start on the same day N months or years back (e.g., on 2026-12-09, `MODIFIED LAST 2 MONTHS` goes from 2026-10-09 to today).
- `MODIFIED [N] DAYS AGO`: Files modified on that day. With `WEEKS`, `MONTHS` or `YEARS`, files modified during that calendar week, month or year (e.g., `MODIFIED 1 YEAR AGO` is the whole previous year).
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

## 6. Tag Management

**Bagheera** handles tags with high precision, including the hierarchical tags often used in KDE/Dolphin.

### Hierarchical Tags

Tags are stored with a path-like structure (e.g., `People/Julia`).

- **Searching**: Use `tags=Julia` to find anything tagged with "Julia" regardless of the parent category.
- **Explicit Matching**: `tags="People/Julia"` looks for the words of the path in that order. **Baloo** matches the words of the tags, not whole tags, so it also finds `People/Julia Roberts`. For an exact match, filter with `HAVING`: `HAVING 'tags="People/Julia"'`.

### Known Behaviors & Tips

- **Space Handling**: To search for tags containing spaces (e.g., "María Callas"), quote the value, `tags:"María Callas"`, or use underscores: `tags=María_Callas`. Both find the words together and in that order (see [Phrases](#phrases-quotes-and-underscores)). You can also search for the individual parts: `tags:Maria AND tags:Callas`.
- **Normalization**: Both **Baloo** and **Bagheera** automatically handle accents and diacritics. Searching for `tags:vacacion` will match "Vacación".

### Tag Aliases

**Bagheera Image Viewer**, **Bagheera Tags** and **Bagheera Manager** can give
any tag aliases: other names of a person (a nickname, a former or stage name,
the name in another script), the official and common names of a place
(Kinkaku-ji and Rokuon-ji), synonyms... **Bagheera Search** reads them and finds
a tag by any of its names:

- A `tags:` or `tags=` term whose value is an alias also looks for the tags
  with that alias: `tags:Anita` becomes `(tags:Anita OR tags="People/Ana García")`.
  An alias of several people finds all of them. The comparison ignores case,
  accents and katakana versus hiragana.
- In `HAVING`, the aliases of the tags of a file count as tags of the file:
  `HAVING "tags=Anita"` keeps the files tagged `People/Ana García`.
- The aliases of a tag also apply to its subtags: if `Travel/Japan` has the
  alias `Nihon`, `tags=Nihon` finds the files tagged `Travel/Japan/Kyoto`,
  both in the query and in `HAVING`.
- An alias replaces a whole name, not a level of a path:
  `tags:"Travel/Nihon/Kyoto"` does not find `Travel/Japan/Kyoto`.
- `-v` shows the query with the aliases, and `--no-aliases` searches the tags
  as written.
- The aliases are read from the data folder of Bagheera Image Viewer. When it
  uses another one (its `--data-dir` option), set the same folder in the
  `BAGHEERA_DATA_DIR` environment variable to search with its aliases.

---

## 7. Supported types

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

A file can have several types: a spreadsheet is `Spreadsheet` and `Document`, and a
text file is `Text` and almost always `Document`. It is found by any of them.

---

## 8. Supported searchable properties

Properties are grouped by file type for easier reference.

### All Files

- filename
- mimetype (A whole type, like `mimetype:image/jpeg`, or one of its words, like `mimetype:jpeg`. **Baloo** takes minutes to find a whole type that many files have, so **Bagheera** looks for its words then: with thousands of files, `mimetype:application/zip` may also find those of `application/epub+zip`)
- modified (Formatted as yyyy-MM-dd. `=` finds the files modified that day, at any time; a month or a year alone, like `modified=2025-06`, finds nothing)
- rating
- tags
- type
- userComment (Note: Quote the texts with spaces, like `userComment:"perfect face"`, or use underscores instead: `userComment:perfect_face`)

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
- CreationDate (A date and time, like `2024-04-02T10:30:00`. Note: `=`, `==` and `:` with a day find nothing; use `>=` and `<`, like `creationdate>=2024-04-02 creationdate<2024-04-03`, or `:` with a year: `creationdate:2024`. For `HAVING`, see the **Dates** remark in [Having](#9-having)).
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

- ImageDateTime (A date and time, like `2024-04-02T10:30:00+02:00`. Note: `=`, `==` and `:` with a day find nothing; use `>=` and `<`, like `imagedatetime>=2024-04-02 imagedatetime<2024-04-03`, or `:` with a year: `imagedatetime:2024`. For `HAVING`, see the **Dates** remark in [Having](#9-having)).
- ImageOrientation
- Manufacturer (The make of the camera)
- Model (The model of the camera)
- PhotoApertureValue
- PhotoDateTimeOriginal (A date and time, like ImageDateTime)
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

The **Baloo** documentation does not include these properties, but they can be searched too. They only find something if **Baloo** reads that information from your files:

- Arranger
- AssistiveDescription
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

### Bagheera shortcuts

These two properties are not in **Baloo**: **Bagheera** writes them with others.
They work in the main query, in `SUBQUERY` and in `HAVING`.

| Shortcut | Same as | Finds |
| -------- | ------- | ----- |
| `folder:Photos` | `(type:folder AND filename:Photos)` | The folders with that word in their names, not the files inside them. |
| `resolution>=1920x1080` | `(width>=1920 AND height>=1080)` | The images and videos of at least that width and that height. |

- `folder` accepts `:`, `=` and `==`, and `resolution` also `>`, `<`, `>=` and
  `<=`. In `resolution`, `:` is the same as `=`.
- `resolution` compares both sides: `resolution>=1920x1080` leaves out a
  portrait photo of 1080x1920.
- `!=` and `!:` only work in `HAVING`: `HAVING resolution!=1920x1080`.
- A resolution that is not `WIDTHxHEIGHT` stops the search with an error.

```bash
# The images of at least 1920x1080 inside the folders named "Holidays".
bagheerasearch 'folder:Holidays SUBQUERY type:Image resolution>=1920x1080'
```

### People, groups and albums

A person, a group or an album is found by any of the names it has in
[Bagheera Manager](Bagheera%20Manager%20User%20Manual%20(en).md): if *Julio Verne* is
an alias of *Jules Verne*, `author:"Julio Verne"` finds the books under both names.
This applies to `author`, `artist`, `albumartist`, `composer`, `lyricist`,
`performer`, `ensemble`, `arranger`, `conductor` and `album`.

**Bagheera** also has two properties that look in several at once:

| Property | Looks in |
| -------- | -------- |
| `musician:Wagner` | All the music properties of the list above, that is, all but `author` and `album`. |
| `person:Verne` | The same ones, `author` and the tags linked to that person in Bagheera Manager. |

- They also work without Bagheera Manager, but only with the name you write.
- In the query they accept `:`, `=` and `==`. In `HAVING`, the other operators too.
- In `HAVING`, `album` only compares the title in the file.
- `--no-aliases` searches the name as written.
- A name of several words may not be found in the files with several artists or
  authors (see [A phrase is not found in a property with several
  values](#a-phrase-is-not-found-in-a-property-with-several-values)).

```bash
# The music Richard Wagner takes part in, as the composer or otherwise.
bagheerasearch 'musician:"Richard Wagner"'
```

---

## 9. Having

The `HAVING` clause allows you to filter the results returned by **Baloo**. It supports the standard **Baloo** syntax plus the `NOT` operator. A word without a property is looked for in the file path: `HAVING "NOT pdf"` drops the files whose path contains `pdf`. Quote or escape shell operators like `>`, `>=`, `<` or `<=`.

Additionally, you can use:

- `==` (case-sensitive equal, behavior is not the same as '==' in Baloo)
- `!=` (not equal)
- `!:` (does not contain)
- Property-to-property comparison (e.g., `width > height`).
- `changed`: A **Bagheera-specific** property with the day of the last change of the file or of its attributes: its contents, name, permissions or tags (the `ctime` that **Baloo** keeps, formatted as `yyyy-MM-dd`). It is not the creation date, which **Baloo** does not keep.

### Important Remarks

- **Precedence**: `NOT` binds tightest, then `AND`, then `OR`, and conditions written one after another are joined with `AND`: `a OR b c` is `a OR (b AND c)`. This is not the order of **Baloo**, which goes from left to right. `AND`, `OR` and `NOT` must be uppercase, and are only values when quoted: `tags="NOT"`.
- **Case and Accents**: Text comparisons ignore case and accents, as **Baloo** does, unless `==` is used: `author=jose` finds "José", and `author==José` only that. `<` and `>` ignore them too. The punctuation counts: `subject="Science Fiction"` does not find "Science-Fiction", while **Baloo** finds both.
- **Numbers**: `=`, `!=`, `>`, `<`, `>=` and `<=` compare numbers when both values are numbers: `rating=05` finds the files rated 5 and `width=1920.0` the images 1920 pixels wide. As in **Baloo**, `:` looks for the number, not for its digits: `rating:1` does not find the files rated 10. In the properties with decimals, three characters or more also find the numbers that start with them: `framerate:29.9` finds 29.97. A number with decimals is the one that is shown: `photofnumber=3.3` also finds 3.299999952316284. Other values are compared as texts: `width>1920px` also finds the images 300 pixels wide, so a value that is not a number gives a warning. So do a type or a date that a file cannot have.
- **Dates**: Dates are compared as texts, which keeps their order. `modified` and `changed` are local days (`yyyy-MM-dd`), so `=` finds a day and `:` a month or a year (`modified:2025-06`). The dates of the metadata (ImageDateTime, PhotoDateTimeOriginal, CreationDate...) have a time too (`2024-04-02T10:30:00`): `=` and `==` with a day never match them and `<=` leaves that day out. Use `:` (`imagedatetime:2024-04-02`, `imagedatetime:2024-04`) or `>=` and `<`.
- **Empty Values**: You can check for the presence or absence of values using empty quotes. For example, `tags!=""` matches any file with at least one tag, while `tags=""` matches files with no tags.
- **Missing Values**: A file without a property (an unrated file has no `rating`) only matches `!=` and `!:` comparisons with a value. For example, `rating<4` does not match unrated files: use `rating=""` to find them, `NOT rating>0` to find the files unrated or rated 0, or `rating<4 OR rating=""` to include them.
- **Tag Levels**: Comparisons are performed against the full tag path, each of its levels and each of its words. A file tagged `People/María Callas` matches `People`, `María Callas`, `Maria`, `María`, `Callas` and the full path, also changing spaces for underscores (`María_Callas`, `People/María_Callas`). A path does not match its subtags: `tags=Travel/Japan` does not find `Travel/Japan/Kyoto`, but `tags:Travel/Japan` does.
- **MIME Types**: `mimetype=image/jpeg` compares the whole type, and `mimetype=jpeg` one of its words. With `:` the type has all the words, the last one maybe not finished: `mimetype:application/zip` also finds `application/epub+zip`, and `=` does not.
- **Lists of Values**: With the tags of a file, or with several artists or authors, `=`, `:` and the other positive comparisons hold when one of the values matches; `!=` and `!:` hold when none does. `tags!=Urgent` is the same as `NOT tags=Urgent`: it drops every file tagged `Urgent`, whatever its other tags. It is the same when the two sides are properties: `albumartist=artist` holds when the album artist is one of the artists.
- **Values and Properties**: A quoted value is always a text: `tags="Location"` looks for that tag. An unquoted name of a property compares the two properties (`width > height`), and with the tags it is a tag too: `tags=Model` finds the files tagged `Model`. A file without the second property does not meet `>`, `<`, `>=` or `<=`. Unquoted numbers and dates are always values.
- **Character Limit**: Unlike **Baloo**, the 3-character minimum limit for string values is not enforced in `HAVING`.
- **Quotes**: Values with spaces, parentheses, operators or any of `,` `;` `|` `*` `?` must be quoted: `HAVING 'tags="Science Fiction"'`. Letters of any script and other symbols need no quotes: `HAVING 'tags=マリア tags=María'`, `HAVING 'tags=AT&T'`, `HAVING "artist=O'Brien"`.
- **Other Names**: As in **Baloo**, `kind`, `mtime` and `tag` are `type`, `modified` and `tags`. `content`, `metadata`, `includefolder` and `embeddedrating` only work in the query: `HAVING` gives a warning.
- **Syntax Errors**: A `HAVING` clause with a syntax error stops the search with an error message. A misspelled property (`artits:Queen`) does not stop it, but gives a warning.
- **Speed**: Conditions that **Baloo** can look for itself are also sent to **Baloo**, so the expression is evaluated on far fewer files, or on none when **Baloo** finds just the files of the whole expression, as with `width>=1920 height>=1080`. The results are the same. They are listed in the [summary](#summary) of the limitations of **Baloo**.

---

## 10. Subqueries

The main query selects folders; each `SUBQUERY` searches inside those folders.
Without a main query, they search in the whole global directory, or in every
indexed file. The global directory restricts the main query, while `--type`, `--year`,
`--month` and `--day` filter only the subquery results, not the folders selected
by the main query. The first subquery starts the
result set: a preceding `AND`, `OR` or `OR EXCLUSIVE` is ignored, but `NOT`
complements its results. Subsequent results are combined by file ID:

- `SUBQUERY` or `AND SUBQUERY`: intersection.
- `AND NOT SUBQUERY`: difference.
- `OR SUBQUERY`: union.
- `OR NOT SUBQUERY`: union with the complement of the subquery.
- `OR EXCLUSIVE SUBQUERY`: symmetric difference (XOR).

For a `--type` other than `Folder`, directories are excluded even if Baloo's
index incorrectly classifies them as that type.

The complement consists of indexed items in the selected folders that meet the
subquery type and date filters and are absent from that subquery's filtered
results. If the main query selects no folders, the result is empty.
`AND` and `AND NOT` have precedence over `OR EXCLUSIVE`, which has precedence
over `OR` and `OR NOT`. Operators at the same precedence are evaluated left to
right. Each search can have its own `HAVING`. The folders selected by the main
query are not results, only what they hold (a selected folder inside another one
is). Results are sorted by modification date, newest first, as Baloo sorts a
search, unless `--sort` asks for another order; with `--sort none` they keep the
order in which the searches first found them. `--offset` and `--limit` apply
after the set operations and the sorting.

**Example:** Find documents modified last week inside folders matching "Project".

```bash
bagheerasearch --type Document Project SUBQUERY "MODIFIED LAST WEEK"
```

---

## 11. Baloo limitations and how to overcome them

**Bagheera Search** sends the query to **Baloo** and then works on what
**Baloo** returns. Some searches cannot be written in the **Baloo** syntax at
all, and some give different results from what you would expect. The extended
syntax of **Bagheera** (`HAVING`, `SUBQUERY` and the date expressions) covers
them. This section lists each limitation with an example and the way to get
the search you want.

How the two parts work together:

- The **query** (everything before `HAVING` or `SUBQUERY`) goes to **Baloo**,
  with its syntax and its limits. It should narrow the search as much as it
  can: a type, a folder (`--directory`), a tag or a date.
- `HAVING` reads the index of every file **Baloo** returned and keeps the ones
  that match the expression. It has its own, richer syntax (see
  [Having](#9-having)).
- `SUBQUERY` runs independent **Baloo** searches inside the folders that the
  main query selects, and combines their results as sets (see
  [Subqueries](#10-subqueries)).

### There is no NOT

**Baloo** has no `NOT` operator. It takes `NOT` as one more word to look for,
so a query like this does not leave anything out: it finds only the images
that also contain the word "not" (often none), without an error:

```bash
bagheerasearch 'type:Image NOT tags:Work'    # Baloo syntax: looks for the word "not"
```

**Bagheera** stops such a query with an error instead of returning an empty
result. To leave files out, use one of these forms:

```bash
# HAVING with NOT: the images without the tag Work.
bagheerasearch type:Image HAVING NOT tags=Work

# The same with "not equal".
bagheerasearch type:Image HAVING tags!=Work

# Subtract the results of a second search with AND NOT SUBQUERY.
bagheerasearch --directory ~/Pictures SUBQUERY type:Image AND NOT SUBQUERY tags:Work
```

`HAVING` compares the tags of each file exactly: `tags!=Work` leaves out the
files with the tag `Work`, a level `Work` (`Projects/Work`) or a word `Work`
(`Work Trips`), but keeps `Workshop`. With several words, the tag or one of its
levels must be the whole value: `tags!="Julia Roberts"` leaves out
`People/Julia Roberts`. `AND NOT SUBQUERY tags:Work` subtracts
what **Baloo** finds for `tags:Work`, and **Baloo** also finds words that begin
with `Work`, so it leaves `Workshop` out too. Use `HAVING` when you need the
exact rule and `SUBQUERY` when you want the **Baloo** meaning of the subtracted
search, or to subtract a whole search with its own conditions.

### There is no "not equal" or "does not contain"

**Baloo** has no `!=` or `!:` either: a query with them stops with an error.
`HAVING` has both:

```bash
# Images whose title does not contain "draft".
bagheerasearch type:Image HAVING 'title!:draft'

# Images whose camera model is not "Pixel 7" (quoted: it has a space).
bagheerasearch type:Image HAVING 'model!="Pixel 7"'
```

### AND and OR have no precedence in Baloo

**Baloo** evaluates `AND` and `OR` from left to right, without giving `AND`
precedence over `OR`:

```bash
# Baloo reads this as (tags:Family OR tags:Travel) AND rating>=4:
bagheerasearch 'tags:Family OR tags:Travel AND rating>=4'

# Write the parentheses to get Family, or Travel rated 4 or more:
bagheerasearch 'tags:Family OR (tags:Travel AND rating>=4)'
```

`HAVING` follows the usual precedence (`NOT`, then `AND`, then `OR`), so the
same text means a different thing there:

```bash
# HAVING reads this as tags=Family OR (tags=Travel AND rating>=4):
bagheerasearch type:Image HAVING 'tags=Family OR tags=Travel AND rating>=4'
```

Use parentheses in both places whenever you mix `AND` and `OR`.

### A tag search also finds the longer tags that contain it

**Baloo** does not keep the tags as you wrote them for searching, but the words
they are made of: for a file tagged `People/Julia Roberts` it keeps the words
`people`, `julia` and `roberts` (lowercase and without accents). A search for
`tags="People/Julia"` finds the files with a tag that has the words `people`
and `julia`, in that order, so it also finds the longer tags that contain them:

| Tag of the file | Found by `tags="People/Julia"`? |
| --- | --- |
| `People/Julia` | Yes |
| `People/Julia Roberts` | Yes: it has the words `people` and `julia` |
| `People/Julia Child` | Yes, for the same reason |
| `People/Juliana` | No: `juliana` is another word (between quotes, words must be whole) |

`HAVING` compares the tags as you wrote them, so it keeps only the exact tag:

```bash
# Finds People/Julia, but also People/Julia Roberts and People/Julia Child.
bagheerasearch 'tags="People/Julia"'

# Only the files tagged exactly People/Julia:
bagheerasearch 'tags="People/Julia"' HAVING 'tags="People/Julia"'

# Science, but not Science Fiction:
bagheerasearch tags=Science HAVING 'tags!="Science Fiction"'
```

Keep the **Baloo** term before `HAVING`: it makes **Baloo** return few files,
and `HAVING` only has to check those.

### Partial words need three characters

**Baloo** finds words that begin with a text only when the text has three
characters or more. Shorter texts must be whole words:

```bash
bagheerasearch tags:Jo     # Baloo syntax: only a tag word that is exactly "Jo"
bagheerasearch tags:Joh    # Baloo syntax: John, Johnson...
```

`HAVING` looks for any text inside the value, whatever its length:

```bash
# Images with a tag that contains "jo": Jo, John, Major...
bagheerasearch type:Image HAVING tags:jo
```

### Folder names are not searched

The words **Baloo** finds for a file come from its name and its contents, not
from the folders it is in. A photo `IMG_1234.jpg` in the folder `Holidays 2024`
is not found by the word `holidays`:

```bash
bagheerasearch holidays    # Baloo syntax: the folder and files named "holidays", not the photos in it
```

**Bagheera** has three ways to search by folder:

```bash
# A word without a property in HAVING is looked for in the whole path.
bagheerasearch type:Image HAVING holidays

# The folders that match "holidays", then the images inside them.
bagheerasearch holidays SUBQUERY type:Image

# A known folder: restrict the search to it.
bagheerasearch --directory '~/Pictures/Holidays 2024' type:Image
```

### Files without a value cannot be found

**Baloo** has no term for a value a file does not have: an unrated file has no
rating, so `rating=0` finds nothing, and there is no way to ask for the files
without tags. `HAVING` checks for a value with empty quotes:

```bash
# Images without a rating.
bagheerasearch type:Image HAVING 'rating=""'

# Images without tags, and images with at least one tag.
bagheerasearch type:Image HAVING 'tags=""'
bagheerasearch type:Image HAVING 'tags!=""'

# Rated below 3, including the unrated ones.
bagheerasearch type:Image HAVING 'rating<3 OR rating=""'
```

### Two properties cannot be compared

**Baloo** compares a property only with a value: a query with `width>height`
stops with an error. In `HAVING`, an unquoted property name on the right is the value of that
property:

```bash
# Landscape images.
bagheerasearch type:Image HAVING 'width>height'

# Images whose name, permissions or tags changed after their contents.
bagheerasearch type:Image HAVING 'changed>modified'
```

### There is no change date

**Baloo** keeps the date of the last change of each file (`ctime`: contents,
name, permissions or tags), but does not search by it: a query with `changed`
stops with an error. `HAVING` has it (there is no creation date: **Baloo** does not keep it):

```bash
# Images whose name, permissions, tags or contents changed in 2024 or later.
bagheerasearch type:Image HAVING 'changed>=2024-01-01'
```

### Text comparisons ignore case

**Baloo** has no case-sensitive comparison. In `HAVING`, `==` compares the
exact text:

```bash
# The tag written "NASA", not "Nasa" or "nasa".
bagheerasearch tags:nasa HAVING tags==NASA
```

### Relative dates

**Baloo** only understands fixed dates. **Bagheera** turns date expressions
into the date ranges **Baloo** understands, in the query, in `HAVING` and in
subqueries (see [Advanced Date Parsing](#5-advanced-date-parsing)):

```bash
bagheerasearch type:Image MODIFIED LAST WEEK
bagheerasearch type:Image HAVING MODIFIED THIS YEAR
```

### Combining separate searches

A single **Baloo** query cannot combine two searches as sets: it has no
difference and no "one or the other but not both". With subqueries, each
search runs on its own (with its own `HAVING`) and their results are combined:

```bash
# Tagged Family or Travel, but not both (symmetric difference).
bagheerasearch --directory ~/Pictures SUBQUERY tags:Family OR EXCLUSIVE SUBQUERY tags:Travel

# Each search with its own HAVING: Family rated 5, or Travel rated 4 or more.
bagheerasearch --directory ~/Pictures --type Image SUBQUERY tags:Family HAVING rating=5 OR SUBQUERY tags:Travel HAVING 'rating>=4'

# Modified this month and not tagged Work or Draft.
bagheerasearch --directory ~/Pictures SUBQUERY MODIFIED THIS MONTH AND NOT SUBQUERY tags:Work AND NOT SUBQUERY tags:Draft
```

The main query selects the folders where the subqueries search. Here it is
empty, so they search all of `--directory`, its subfolders included.

### Phrases: quotes and underscores

**Baloo** looks for a text in double quotes as a phrase: its words together and
in that order. Words joined by `_` are the same phrase, in every property
(`tags`, `usercomment`, `title`, `generator`...) and in the text of the files.
These two find the same files:

```bash
bagheerasearch 'usercomment:"perfect face"'
bagheerasearch usercomment:perfect_face
```

**Baloo** does not know single quotes: in `usercomment:'perfect face'` it looks
for the two words anywhere, so it finds other files, or none
(`generator:'Adobe Photoshop'` finds nothing), and it finds nothing for a type,
a number or a date (`type:'Image'`, `width>'1920'`). **Bagheera** sends every
quoted text, in single or double quotes, in double quotes and with its words
joined with `_`, so both quotes work with any value. Bagheera Image Viewer does
the same with its two search engines.

The shell removes the quotes before **Bagheera** sees them. In
`bagheerasearch usercomment:"perfect face"` it gets `usercomment:perfect face`:
the word `perfect` in the comment, and `face` anywhere. Put single quotes
around the term or the whole query, so that the shell drops them and keeps the
double quotes, or join the words with `_`:

```bash
bagheerasearch usercomment:"perfect face"        # the shell drops the quotes: two words
bagheerasearch usercomment:'"perfect face"'      # a phrase
bagheerasearch 'usercomment:"perfect face"'      # a phrase
bagheerasearch usercomment:perfect_face          # a phrase
bagheerasearch tags='"Utada Hikaru"' type:Image  # a phrase in one term of the query
```

The search bar of Bagheera Image Viewer is not a shell: type the query without
the outer quotes the shell needs, `tags="Utada Hikaru"` or `tags=Utada_Hikaru`
(single quotes, `tags='Utada Hikaru'`, work too). It keeps the quotes after a
property, but removes them from a whole quoted word, as the shell does: for a
phrase without a property write `perfect_face`.

In `HAVING`, `_` is a character like the others, except in the tags, which are
also compared with their spaces changed to `_`. A user comment is compared word
by word: **Baloo** keeps its words, not the text, so
`HAVING 'usercomment=perfect usercomment=face'` works, but neither
`usercomment:perfect_face` nor `'usercomment:"perfect face"'` finds anything
there. Look for a phrase of a comment in the query, before `HAVING`.

### A phrase is not found in a property with several values

A file can have several values in a property: the authors of a book written by
two people, or the artists of a duet. Since version 6.32, **Baloo** does not
find a phrase in such a property, with `:` or `=`, in quotes or with `_`. It
misses the file for every one of its values, although it finds each of their
words: a song by `"Joliet" Jake Blues` and `Ray Charles` is found by neither
`artist:"Joliet Jake Blues"` nor `artist:"Ray Charles"`. So looking for an
author or an artist by their whole name can miss files just because the field
has more names. Tags and the text of the files are not affected.

With several words, `:` and `=` are the same search in **Baloo**: the words
together and in that order. **Baloo** keeps the words of a value, not its text
(see [A tag search also finds the longer tags that contain
it](#a-tag-search-also-finds-the-longer-tags-that-contain-it)), so `:` does not
look for a text inside the value. It only differs from `=` with a single word,
which it also finds at the start of longer words (see [Partial words need
three characters](#partial-words-need-three-characters)).

**Bagheera** looks for the names of people it knows, the ones Bagheera
Manager lists, as phrases too, by every spelling found in the files, so it
has the same limit. A **Baloo** with this fixed finds the songs that Lionel
Richie shares with other artists with `artist:"Lionel Richie"`. Until then,
look for each word in the property, and add `HAVING` to keep only the files
where one of the values is that name, since the words may come from different
names (`artist:Lionel artist:Richie` also finds "Richie Lionel"):

```bash
# Each word in the artists: also finds the songs with more artists.
bagheerasearch artist:Lionel artist:Richie

# Only the files with the artist Lionel Richie, alone or with others.
bagheerasearch 'artist:Lionel artist:Richie HAVING artist="Lionel Richie"'
```

### Quoting

Write the query so that the shell passes the `HAVING` expression without its
outer quotes. These two forms are the same:

```bash
bagheerasearch type:Image HAVING 'tags!="Science Fiction"'
bagheerasearch 'type:Image HAVING tags!="Science Fiction"'
```

In Bash, write the conditions with `!:` in single quotes, like `'title!:draft'`.
Without quotes, or in double quotes, Bash takes `!:` for a history command and gives
an error. And without quotes, `>` and `<` write or read a file:
`HAVING width>height` creates one named `height`.

But quotes around the whole `HAVING` expression inside an already quoted query
make it a text to look for in the path: in
`bagheerasearch 'type:Image HAVING "NOT tags=Work"'`, `HAVING` keeps the files
whose path contains `NOT tags=Work`. The search bar of Bagheera Image Viewer
removes the outer quotes of each word, as the shell does, so there
`type:Image HAVING "NOT tags=Work"` works. The search bar and the **Having**
fields of Bagheera Search GUI keep them, so write the expression there without
outer quotes: `NOT tags=Work`.

### Summary

| You want | Baloo | Bagheera |
| --- | --- | --- |
| Leave out a tag | Not possible (`NOT` is looked for as a word) | `HAVING tags!=Work`, `HAVING NOT tags=Work` or `AND NOT SUBQUERY tags:Work` |
| A phrase | `"a b"` or `a_b` (`'a b'` looks for the words anywhere) | `"a b"`, `'a b'` or `a_b` |
| A name among several values of a property | Each word: `artist:Lionel artist:Richie` (the phrase misses the file) | The same as **Baloo**: `artist:Lionel artist:Richie HAVING artist="Lionel Richie"` |
| Not equal, does not contain | Not possible | `HAVING title!=x`, `HAVING 'title!:x'` |
| `AND` before `OR` | Left to right: write parentheses | `HAVING` gives `AND` precedence |
| An exact tag | Also finds longer tags | `HAVING 'tags="People/Julia"'` |
| Part of a word of 1 or 2 characters | Not possible | `HAVING tags:jo` |
| Files inside folders by folder name | Not possible | `HAVING holidays`, `holidays SUBQUERY type:Image` |
| Files without a value | Not possible | `HAVING 'rating=""'`, `HAVING 'tags=""'` |
| Compare two properties | Not possible | `HAVING 'width>height'` |
| Change date (`ctime`) | Not possible | `HAVING 'changed>=2024-01-01'` |
| Case-sensitive text | Not possible | `HAVING tags==NASA` |
| Relative dates | Not possible | `MODIFIED LAST WEEK` |
| Difference, XOR of searches | Not possible | `AND NOT SUBQUERY`, `OR EXCLUSIVE SUBQUERY` |

`HAVING` reads the index of every file **Baloo** returns, so it is slower than
a **Baloo** term: give **Baloo** a query that narrows the search. **Bagheera**
already sends **Baloo** the `HAVING` conditions it can look for itself, so
`HAVING 'rating>=4'` is as fast as the **Baloo** term. They are:

- Numbers: `rating`, `width`, `height`, `duration`, `releaseYear`,
  `trackNumber` and the like against a number, except with `!=`.
- Dates: `modified` against a date, except with `!=`.
- Tags: a word, a level or the whole tag (`tags=paris`,
  `tags="Julia Roberts"`) or a part of a tag (`tags:paris`).
- Types: `type=Image`, and the MIME type or a word of it (`mimetype=png`).
- Texts: `title`, `album`, `genre`, `model`, `subject` and the like, and the
  whole name of the file, with `=` or `==` (`model="NIKON D90"`,
  `filename=beach.jpg`). Not with `:`, which finds any part of the text, nor
  the names of people (`artist`, `author`...), which `HAVING` finds by their
  other names too.

They can be joined by `AND`, and by `OR` when **Baloo** can look for every
condition of the `OR`; those with `NOT` are not sent.

---

## 12. Examples

Here are some practical examples of how to use **Bagheera Search** effectively:

```bash
# Images modified today.
bagheerasearch --type image MODIFIED TODAY

# Landscape images without the tag "Work".
bagheerasearch --type image HAVING "width > height AND NOT tags:Work"

# High-rated files modified last year.
bagheerasearch "rating >= 9 AND MODIFIED 1 YEAR AGO"

# Complex multi-criteria search.
bagheerasearch "(tags:cosplay OR tags:portrait) AND width < 1000 AND rating > 0"

# Files matching Baloo inside folders matching KDE in "~/Documents".
bagheerasearch --directory '~/Documents' KDE SUBQUERY Baloo

# Presentations matching Baloo or Bagheera inside folders matching KDE.
bagheerasearch --directory '~/Documents' KDE SUBQUERY Baloo OR SUBQUERY Bagheera --type Presentation

# Files tagged "Science" without the tag "Fiction".
bagheerasearch tags=Science HAVING "NOT tags=Fiction"
```

---

## 13. Troubleshooting

### Incorrect or missing results

1. Check with `balooctl6 status` that **Baloo** is running and has finished indexing:
   the indexer state has to be *Idle*. If it is disabled, enable it with
   `balooctl6 enable`.
2. Check that **Baloo** indexes the folder of the file, in the System Settings of
   Plasma. Bagheera only finds what is in the **Baloo** index
   (`~/.local/share/baloo/index`).
3. See what **Baloo** knows about the file, with
   [Baloo Information](#baloo-information) or with `balooshow6 -x file`. If the
   information is old, use **Reindex**.
4. Check with `-v` the query that is searched, and read
   [Baloo limitations and how to overcome them](#11-baloo-limitations-and-how-to-overcome-them):
   many searches that look right mean something else to **Baloo**.

### Dependency Issues

Bagheera needs the library `libbaloo_wrapper.so`, which is compiled when it is
installed. If the search fails because it is not found ("Baloo wrapper … not
found"), install the development packages listed in the
[README](../README.MD#-requirements) and install Bagheera again.