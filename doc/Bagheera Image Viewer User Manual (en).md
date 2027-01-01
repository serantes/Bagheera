# Bagheera Image Viewer User Manual

## 1. Introduction

Welcome to the Bagheera Image Viewer! This application is designed to help you
browse, organize, and manage your image collection efficiently, with a focus on
integration with Baloo, KDE's file indexing service. Bagheera provides a
virtualized thumbnail grid, advanced filtering capabilities, duplicate
detection, and a feature-rich image viewer.

### Key Features

* **Thumbnail Grid**: Browse large image collections with a responsive,
  virtualized view.
* **Advanced Filtering**: Filter images by filename, tags (including
  hierarchical tags), and file extension.
* **Bookmarks and History**: Keep your frequent searches, with their grouping,
  sort order and a keyboard shortcut.
* **Baloo Integration**: Leverage Baloo's indexing for quick tag management and
  metadata retrieval.
* **Duplicate Detection**: Find and manage duplicate images using various
  methods.
* **Similar Images**: Find the images that look most like a given image, or like
  a cropped part of it.
* **Image Comparison**: Show two, three or four images at once in the viewer, with
  linked zoom and scroll.
* **Maps**: See where your photos were taken and assign them a location.
* **Customizable Layouts**: Save and restore your window and viewer
  arrangements.
* **Image Viewer**: A dedicated viewer with navigation, zoom, slideshow, crop
  and rating tools.
* **Region Detection**: Automatically detects and tags faces and pets. Users can
  also manually add custom regions (e.g., bodies, objects, landmarks) to
  enhance categorization.
* **Person Recognition**: Identifies people in photos using facial-recognition
  embeddings and provides face-tagging tools.
* **Keyboard Shortcuts**: Fully customizable shortcuts for efficient workflow.
* **File System Watcher**: Automatically updates the view when files are added,
  modified, or deleted externally.

## 2. Main Interface Overview

![Bagheera Image Viewer - Main window](BagheeraView%20-%20main%20window%20(en).png)

The main window consists of these areas:

1. **Search bar**, with the navigation buttons on its left (section 2.1).
2. **Main menu** (section 6).
3. **Thumbnail grid** (section 2.2).
4. **Grouping timeline**, in the grouped views (section 2.2).
5. **Status bar** (section 2.3).
6. **Bottom controls**: grouping, sort order and thumbnail size (section 2.4).
7. **Sidebar** (section 3).

When started without arguments, the application goes back to the last search or
folder. When it is started directly with an image, it opens the viewer with the
main window hidden (`Ctrl+H` shows it), selects the **Information** tab and uses
the **Flat** view sorted by name in ascending order, regardless of the saved
values.

### 2.1. Search Bar

Located at the top of the window, the search bar allows you to:

* **Enter Search Queries**: Type keywords, tags (e.g., `tags=landscape`), or
  specific Bagheera queries, and press **Enter** or the **Search** button.
* **Enter File Paths**: Directly type a directory path to scan, or a file path
  to open it in the viewer.
* **Load a layout**: `layout:/name` restores the layout saved with that name
  (see [Layouts](#33-layouts-tab)).
* **Repeat an earlier search**: The arrow at the end of the bar drops down the
  history of searches, folders and layouts.

The buttons around it are:

* **Previous search / Next search**: Navigate searches, paths and layouts
  visited in the current session. Each one also recovers its grouping, sort
  order and filters. Consecutive repetitions are combined; starting a new search
  after going back discards the forward navigation entries. Navigating does not
  reorder the search bar history.
* **Refresh current search** (`F5`): Runs the current search or scan again.
  `Ctrl+F5` reloads it completely: the folders are read and the thumbnails
  created again.
* **Select**: Opens a file dialog to choose an image, which is opened in the
  viewer; the grid shows its folder. To open a folder, type its path in the bar.

Entering an image or directory path in the search bar, choosing an image with
**Select**, or passing a path as a command-line argument initially selects
**Flat** grouping. You can change the grouping afterwards. Searches and layouts
are not affected by this default.

With the Bagheera search engine, queries support `HAVING` and `SUBQUERY`
clauses, including `AND`, `AND NOT`, `OR`, `OR NOT` and `OR EXCLUSIVE`
between subqueries. For example:
`tags=album HAVING rating=5 SUBQUERY tags=cat OR SUBQUERY tags=dog --type image`.
An empty `SUBQUERY` searches the contents of the selected folders; an empty
`HAVING` is ignored. With subqueries, `--type`, `--year`, `--month` and `--day`
filter only the items found inside those folders. See the [Bagheera Search
manual](Bagheera%20Search%20User%20Manual%20(en).md)
for the complete syntax and operator precedence. These clauses require the
Bagheera engine; the external Baloo engine uses its own query syntax.
The view sorts the results itself, so Baloo only sorts them when the search
has `--sort`, `--limit` or `--offset`: with a limit or an offset, its order
chooses which images are shown.

![Bagheera Image Viewer - Search bar suggestions](BagheeraView%20-%20query%20suggestions%20(en).png)

While you write, the search bar suggests what can come next: properties,
comparison
operators, `AND`, `OR`, the clauses, file types, date expressions such as
`MODIFIED TODAY` and previous searches. Choose a
suggestion with the arrows and **Enter**, or with the mouse; **Tab** completes
the word
with the first one. With none selected, **Enter** searches. **Ctrl+Space** opens
the
suggestions and **Esc** closes them. The query of a bookmark has them too when
it is
edited. With the Baloo engine, `HAVING`, `SUBQUERY`, the date expressions and
the properties that only
Bagheera has (`folder`, `resolution`, `person` and `musician`) are not
suggested. The
[Bagheera Search
manual](Bagheera%20Search%20User%20Manual%20(en).md#suggestions-while-writing)
explains them.

Some searches cannot be written in the Baloo syntax, but can with the
Bagheera clauses. Type them in the search bar as shown, without extra quotes:

* **Leave out a tag**: Baloo has no `NOT` (it would look for the word "not" in
  `type:Image NOT tags:Work` instead of leaving files out, so Bagheera stops
  the search and shows the error in a window and in the status bar). Use
  `type:Image HAVING tags!=Work`, `type:Image HAVING NOT tags=Work` or
  `SUBQUERY type:Image AND NOT SUBQUERY tags:Work`.
* **An exact tag**: a tag search also finds the longer tags that contain it.
  Baloo keeps the words of the tags (`people`, `julia`, `roberts`), not the
  whole tags, so `tags="People/Julia"` also finds `People/Julia Roberts`. Add
  `HAVING tags="People/Julia"` to keep only that tag.
* **Images without a rating or without tags**: `type:Image HAVING rating=""`,
  `type:Image HAVING tags=""`.
* **By folder name**: Baloo does not look at the names of the folders.
  `type:Image HAVING holidays` keeps the images whose path contains
  `holidays`; `holidays SUBQUERY type:Image` searches inside the folders that
  match `holidays`.
* **Compare two properties or use the change date**:
  `type:Image HAVING width>height`, `type:Image HAVING changed>=2024-01-01`
  (`changed` is the day of the last change of the file, its name or its tags;
  Baloo does not keep the creation date).
* **Texts with spaces**: Baloo finds a text in double quotes, or with its
  words joined by `_`, as a phrase (`usercomment:"perfect face"` or
  `usercomment:perfect_face`), but takes single quotes as words anywhere.
  Bagheera sends single quoted texts as phrases too, with both search engines.
  The search bar is not a shell: type `tags="Utada Hikaru"` as is, without the
  outer quotes a terminal needs (`bagheerasearch tags='"Utada Hikaru"'`). It
  removes the quotes of a whole quoted word, as the shell does: for a phrase
  without a property write `perfect_face`.
* **AND and OR**: Baloo goes from left to right (`a OR b AND c` is
  `(a OR b) AND c`), while `HAVING` gives `AND` precedence. Write parentheses
  when you mix them.

The [Bagheera Search
manual](Bagheera%20Search%20User%20Manual%20(en).md#11-baloo-limitations-and-how-to-overcome-them)
explains every limitation of Baloo with more examples.

### 2.2. Thumbnail Grid

The central area displays your images as thumbnails. This view is virtualized,
meaning it can handle thousands of images without performance degradation.

* **Selection**: Click on a thumbnail to select it. Use `Ctrl+Click` for
  multiple selections, and `Shift+Click` for range selection. `Ctrl+A` selects
  everything, `Ctrl+Shift+A` nothing and `Ctrl+I` inverts the selection.
* **Double-click or Enter**: Opens the image in the dedicated viewer (section
  4).
* **Keyboard**: The arrow keys, `Home`, `End`, `Page Up` and `Page Down` move
  through the thumbnails; `+` and `-` change their size.
* **Rate without opening**: The keys `1` to `9` and `0` give the selected images
  a rating from 1 to 10 (half stars: `7` is three and a half stars, `0` is
  five). `Ctrl+0` deletes it.
* **Location badge**: An icon in the corner of the thumbnail marks the images
  with GPS data.
* **Drag and drop**: Drag the selected thumbnails to another application to open
  or copy the files.
* **Directory Navigation**: When **Scan Max Level** in the Settings is set to
  `0`,
  a directory search in Flat mode shows its immediate subdirectories alongside
  the images in the current directory; images inside those subdirectories are
  not scanned.
  The parent-directory item navigates upward; directory items are unaffected by
  image filters and are hidden in grouped view modes. Double-click or Enter
  opens the selected directory in the same search flow. Grouped views retain
  their normal image-scanning behavior; switching between Flat and grouped
  views refreshes the current directory accordingly. The context menu of a
  folder can open it with another application, search in it or open it with
  Dolphin. The menu of the parent-directory item has, instead of the search,
  **Go up folder** (`Ctrl+Shift+Up`), which opens it and
  selects the folder you come from, and also **Next folder**
  (`Ctrl+Shift+Right`) and **Previous folder** (`Ctrl+Shift+Left`), which open
  the folders next to the current one, in the sort order of the view; when
  there are no more, the current folder is opened again. These shortcuts do
  nothing when the parent-directory item is not in the view. A folder with an image chosen as its icon in Dolphin (the `Icon`
  entry of its `.directory` file) is shown with that image, if the file
  exists.
* **RAW Thumbnails**: For supported RAW formats with an embedded JPEG preview,
  Bagheera uses that preview to generate thumbnails before falling back to
  decoding the full RAW image.
* **Groups**: In the grouped views, each group has a header with its name and
  number of images. Its buttons collapse or expand it (so does a double-click)
  and jump to the previous or next group.
* **Grouping timeline**: A bar on the right of the grid in the grouped views,
  with one mark per group. Click or drag on it to jump to another date, folder
  or tag. It can be hidden in the Settings.
* **Context Menu**: Right-clicking on a thumbnail or a group header brings up a
  context menu with various actions (see Section 5).

### 2.3. Status Bar

At the bottom of the window, the status bar provides feedback on application
activity:

* **Status Label**: Displays messages like "Ready", "Loading...", "Done: 39
  images", or error messages. It also tells how many files and folders are not
  shown because their names are not UTF-8, as those copied from an old disk may
  be: rename them to see them.
* **Progress**: A circular indicator shows the progress of the background tasks,
  such as scanning, duplicate detection (including AI vector generation, which
  reuses the cached vectors) or cache maintenance. It turns green when they
  finish and red when a search has failed.
* **File System Watcher Indicator**: A small folder icon indicates that changes
  on disk are being watched.
* **Filtered Count**: Number of images visible after applying the filters of the
  **Filter** tab. Without active filters it shows "Filtered: 0".

### 2.4. Bottom Controls

Next to the status bar, you'll find controls for managing the thumbnail view:

* **Load more images** (`Ctrl+D`): (Visible when there are more results) Loads
  the next batch of the current scan.
* **Load all images** (`Ctrl+Shift+D`): (Visible when there are more results)
  Loads all the remaining results. Press it again to stop loading.
* **Cancel Duplicates Button**: (Only visible during duplicate detection) Stops
  the ongoing duplicate detection process.
* **View Mode Dropdown**: Changes how images are grouped in the grid:
  * **Flat**: No grouping, all images displayed in a single list.
  * **Separate by Folder**: Groups images by their parent directory.
  * **Separate by Day/Week/Month/Year**: Groups images by their modification
    date.
  * **Separate by Rating**: Groups images by whole stars.
  * **Separate by Person/Pet/Body/Object/Landmark**: Groups images by the tags
    below the root tags of that region type (see [Regions](#74-regions)). An
    image with several of them goes to the group of that combination, and images
    with none to **Unclassified**, at the end.
  * **Separate by Tag '...'**: Appears after choosing **Separate by this tag**
    in the menu of a tag, and groups in the same way by the tags below it.
* **Sort Dropdown**: Changes the sorting order of images:
  * **Name ↑ / Name ↓**: Sorts alphabetically by filename
    (ascending/descending).
  * **Date ↑ / Date ↓**: Sorts by modification date (oldest first / newest
    first). In date-grouped views, **Date ↑** orders groups from oldest to
    newest; all other sort choices keep date groups newest-first.
* **Thumbnail Size Slider**: Changes the size of the thumbnails, from 64 to 512
  pixels. The current value is shown next to it.

## 3. Sidebar Docks

The main window features a dockable sidebar that provides access to various
tools and information. Open it at the tab you need from the main menu or with
its keyboard shortcut, and close it with the button in its corner. It can be
dragged to the other side of the window or left floating.

| Tab | Contains | Shortcuts |
| --- | --- | --- |
| **Metadata** | Tags, Information | `Ctrl+Shift+T`, `Ctrl+Shift+I` |
| **Browse** | Filter, Bookmarks, History, Regions | `Ctrl+Shift+F`, `Ctrl+Shift+B`, `Ctrl+Shift+H`, `Ctrl+Shift+R` |
| **Layouts** (only on X11 or Wayland) | | `Ctrl+Shift+L` |
| **Maps** | | `Ctrl+Shift+M` |

### 3.1. Metadata Tab

The Metadata tab contains Tags and Information, in that order.

#### Tags

This tab allows you to view and edit tags associated with the currently
selected images.

![Bagheera Image Viewer - Tags tab](BagheeraView%20-%20tags%20(en).png)

Four images are selected in the screenshot. The tags in *italics* are only in
some of them, and those shown in blue have changes that will be saved with
**Apply Changes**.

* **Tag Tree View**: Displays a hierarchical list of tags.
  * **⭐ USED TAGS**: Shows tags currently applied to the selected images.
  * **📂 ALL TAGS**: Shows available tags from your Baloo index, optionally
    filtered by the visible tag regular expressions of the active library
    scope (see [Library](#76-library)). A hidden parent also hides its
    descendants. Switching scopes updates the tree at once.
* **Search Bar**: Filters the tags displayed in the tree view.
* **Add Tag Button (`+`)**: Opens a dialog to create a new tag. You can use `/`
  to create hierarchical tags (e.g., `Nature/Animals`). When a tag is selected
  in the tree, it is offered as the parent tag.
* **Refresh Tags Button**: Reloads the list of available tags from the Baloo
  database.
* **Apply Changes Button**: Saves any changes made to the tags of the selected
  images.
* **Ctrl+Click on Tag**: Forcefully toggles the check state of a tag, allowing
  you to mark it as added or removed even if it's already in that state for
  some files.
* **Tag Context Menu**: Right-click on a tag in the tree view for options:
  * **Search by this tag** and **Search by this tag on a new session**: Search
    for images with this specific tag, in this window or in another one.
  * **Add AND this tag to search**: Adds the tag to your current search query
    using an `AND` operator.
  * **Add OR this tag to search**: Adds the tag to your current search query
    using an `OR` operator.
  * **Separate by this tag**: Groups the thumbnails by the tags below it (see
    section 2.4).
  * **Add tag to quick tags** / **Remove tag from quick tags**: Adds the tag to
    the **Quick tags** menu or removes it (see section 4.11).
  * **Rename tag in all files** / **in viewed files only**: Renames it in every
    indexed image that has it, or only in the images being shown.
  * **Edit tag information**: Opens the information card of the tag, a text with
    notes about it. Double-clicking a tag that already has a card also opens it.
  * **Show in Bagheera Manager**: Opens Bagheera Manager at the person linked to
    the tag or, if there is none, at the tag.
  * The alias options, described below.
* The text font style and color convey specific information about the state of
  each tag:
  * Italic Font: Indicates that the tag is not applied to all currently
    selected files (partial selection).
  * Blue Text: Indicates that the tag change is pending and has not yet been
    saved to the file's metadata.
* **Tag aliases**: Any tag can have other names: a person's nickname, former
  or stage name or name in another script, a place's official and common
  names (Kinkaku-ji and Rokuon-ji), synonyms... The other names are aliases of
  the tag: Bagheera keeps them, they are not written to the images.
  * They are shown under their tag, after **↪** and in a dimmed italic font.
    **★** marks the name chosen as the real name, on the tag or on one of its
    aliases. Checking an alias applies its tag.
  * The search bar finds tags by any of their names, ignoring case, accents
    (*Kono* finds *Kōno*) and katakana versus hiragana.
  * Tag context menu: **Add alias...**, **Mark as real name** or **Unmark as
    real name** (when the tag has aliases) and **Convert into alias of...**,
    which merges the tag into another one and keeps its name as an alias. Alias
    context menu: **Rename alias...**, **Delete alias**, **Mark as real name**
    and **Use as tag name...**, which renames the tag to the alias and keeps the
    old name as an alias. The searches and the tag information are also
    available from an alias.
  * Renaming a tag offers **Keep the old name as an alias**. Renaming onto an
    existing tag merges both tags; when both have different information, you
    choose which one to keep or join them.
  * The searches of the bookmarks, the history and the layouts, and those that
    Bagheera Search remembers, get the new name of a renamed tag. One with only
    the end of the name (`tags=Ana` for *Person/Ana*) is not changed if other tags
    have it too.
  * **Edit tag information** shows the aliases, separated by semicolons, and the
    real name above the text. The web and Wikipedia searches, and your
    [plugins](#plugins-of-the-tag-information), can use any of the names.
  * When naming a face, typing an alias gives its tag, and the list offers
    *alias → name*. The **Regions** tab and Bagheera Search find tags by their
    aliases too.
  * In searches, the aliases of a tag also apply to its subtags: if
    `Travel/Japan` has the alias `Nihon`, `tags=Nihon` finds the images tagged
    `Travel/Japan/Kyoto`. An alias stands for a whole name, not for a level of
    a path: `tags:"Travel/Nihon/Kyoto"` does not find them.
  * When the tag is linked to a person in Bagheera Manager, both have the same
    aliases: those you add or delete here change in the person too.

#### Plugins of the Tag Information

The **Wikipedia** button of the tag information looks for the name in
Wikipedia. Its arrow opens a list with Wikipedia and your plugins: programs of
your own, in any language, that look for the name in other places.

A plugin is a file of the folder `~/.local/share/iserantes/bagheera/plugins`.
Create the folder if it does not exist; with `--data-dir`, it is the folder
`plugins` of the one chosen. The file must have execution permission
(`chmod +x`): a script without it is shown in the list, but cannot be chosen.
The first line of a script must say what runs it, as in
`#!/usr/bin/env python3`. No restart is needed.

* **Name**: that of the file without its extension. `Open Library.sh` is shown
  as *Open Library*.
* **Input**: the name to look for, as the only argument. It is the same one that
  **Web Search** uses.
* **Standard output**: the text for the tag information, in Markdown and UTF-8.
  Images with an `https://` address are shown.
* **Standard error**: the errors and any other message.
* **Exit code**: 0 if everything went well. With any other one the plugin has
  failed, and its text is not used.

A plugin runs in the folder of the plugins. The files it needs can be in a
subfolder, where no plugins are looked for.

Choosing a plugin opens a window that runs it and shows what it finds. You can
stop it there, or change the name and search again. There is no time limit, so a
plugin can open a window of its own, with `kdialog` for example, to choose among
several results. **Accept** copies the text to the tag information, which is not
saved until you save it.

For example, this is `Open Library.sh`, which looks for a writer and needs `curl`
and `jq`:

```bash
#!/bin/bash
set -o pipefail
curl -fsSG https://openlibrary.org/search/authors.json --data-urlencode "q=$1" -d limit=1 |
jq -r '.docs[0] // empty | "# \(.name)\n\n\(.birth_date // "")\n\n" +
       "Best known for: *\(.top_work)*\n\n" +
       "[Open Library](https://openlibrary.org/authors/\(.key))"'
```

This example always uses the first result. The [templates](#plugin-templates) let
you choose, and explain the errors.

A plugin can do anything that you can do: install only those you trust.

#### Plugin Templates

To make your own plugin, start from one of these templates. Both do the same, and
they work as they are: they look for a writer in Open Library, let you choose if
there are several, and tell what goes wrong.

* [plugin_template.py](plugins/plugin_template.py), in Python. It needs nothing
  else.
* [plugin_template.sh](plugins/plugin_template.sh), in Bash. It needs `curl` and
  `jq`.

1. Save a copy in the folder of the plugins, with the name that you want to see in
   the list, such as `Open Library.py`.
2. Give it execution permission: `chmod +x "Open Library.py"`.
3. Change its first part, which has all that depends on the site: the address, the
   function `search`, which looks for the name and gives the results, and the
   function `card`, which gives the text of the one chosen. The second part is good
   for any plugin.

To try it, open a terminal in that folder and run
`./"Open Library.py" "Arthur C. Clarke"`. After that, `echo $?` shows the exit code.

This is what a plugin has to do in each case, and what the templates do:

| What happens | What the plugin does | Exit code | What Bagheera shows |
| --- | --- | --- | --- |
| There is one result | It writes its text | 0 | The text |
| There are several | It opens a `kdialog` window, and writes the text of the one chosen | 0 | The text |
| There are several and `kdialog` is missing | It writes the text of the first one, and a notice to the standard error | 0 | The text and the notice |
| None is chosen | It only writes a message to the standard error | 0 | “No results” and the message |
| There are none | It writes nothing | 0 | “No results” |
| There is no connection, the site takes too long or gives an error, or its answer is not the one expected | It writes the reason to the standard error | 1 | That it failed, and the reason |
| `kdialog` fails or, in Bash, `curl` or `jq` is missing | It writes the reason to the standard error | 1 | That it failed, and the reason |
| It is run in a terminal without a name | It writes how to use it to the standard error | 2 | Nothing: Bagheera always gives a name |

When a plugin is stopped, it and the programs it has opened get the signal
`SIGTERM`, and `SIGKILL` if they go on 2 seconds later. If yours makes temporary
files, remove them when it gets the first one.

#### Information

This tab displays and allows editing of general information for the selected
images.

![Bagheera Image Viewer - Information tab](BagheeraView%20-%20information%20(en).png)

* **Rating**: Assign a rating of 0 to 5 stars, with half stars. Each click on a
  star changes its state (Full -> Half -> Off).
* **Comment**: Add or edit a user comment for the selected images.
* **Apply Changes Button**: Saves the rating or comment. It is only shown when
  there is something to save.
* **Different values**: When the selected images have different ratings or
  comments, the name of the field is shown in red. Applying gives all of them
  the value shown.

### 3.2. Browse Tab

The Browse tab contains Filter, Bookmarks, History, and Regions, in that order.

#### Filter

This tab helps you filter the images displayed in the thumbnail grid.

![Bagheera Image Viewer - Filter tab](BagheeraView%20-%20filter%20(en).png)

The screenshot shows the images with the sunset tag and leaves out those of the
beach with the **NOT** column. The number of hidden and visible items is shown
below.

* **Filter by Filename Input**: Type text to filter images by their filename
  (case-insensitive).
* **Show files by extension**: Lists file extensions discovered during the scan.
  All extensions are shown by default; uncheck an extension to hide those
  files. The list grows as more images are found and can be scrolled when it
  contains more than two entries.
* **Tag Search Input**: Filters the tag list below. It appears above the AND/OR
  and tag-selection controls.
* **Filter Mode (AND/OR)**:
  * **AND**: Images must have ALL selected tags to be shown.
  * **OR**: Images must have AT LEAST ONE of the selected tags to be shown.
  * Filename, extension, and tag filters are combined: an image must pass each
    active filter. AND/OR controls how included tags are matched.
* **Invert Button**: Inverts the inclusion boxes of the tags. Those of the
  **NOT** column do not change.
* **Clear Button**: Clears tag selections and restores all file extensions. The
  text of the filename filter is kept.
* **Filter Stats Label**: Shows how many items are hidden by the current
  filters.
* **Tags List**: A table with the tags of the images shown and their number of
  images.
  * **Tag Column**: Check the box to include images with this tag.
  * **NOT Column**: Check the box to exclude images with this tag. (Checking one
    will uncheck the other in the same row).
  * **Right-click a tag**: **Add tag to files** and **Remove tag from files**
    add the tag to all the files shown, or remove it from them. The files
    hidden by the filters or in collapsed groups do not change. **Add tag to
    selected files** and **Remove tag from selected files** do the same only
    with the selected ones. While the region thumbnails are shown, the files
    are the images of those regions. These changes cannot be undone: the first
    two entries tell the number of files and ask before changing them.
  * **Right-click a region tag** (a tag below the root tags of a region type,
    such as `People/John`) and choose **Show Regions of '...'** to open the
    region thumbnails of that tag.

#### Bookmarks

Save and manage your frequently used search queries.

![Bagheera Image Viewer - Bookmarks tab](BagheeraView%20-%20bookmarks%20(en).png)

* **Search Bar**: Filters your bookmarks by their comment and the names of their
  folders. Everything in a folder found is shown.
* **Bookmarks Tree**: Lists the comment, query, keyboard shortcut, grouping and
  sort order of each bookmark. A double-click loads it. Bookmarks can be grouped
  in folders, also inside other folders: drag a bookmark or a folder to put it in
  another one, or between two items to change its place. Dragging a folder next
  to another with the same name joins them. Collapsed folders are remembered
  between sessions.
* **Load**: Runs the query of the selected bookmark, with its grouping and sort
  order.
* **Add**: Adds the current search as a new bookmark, with the grouping and sort
  order in use. You'll be prompted for a comment. It goes to the selected folder,
  or to that of the selected bookmark; click an empty area of the list first to
  add it outside the folders.
* **New Folder**: Creates a folder, in the same place where a new bookmark would go.
* **Overwrite**: Replaces the selected bookmark's query, grouping and sort order
  with the current ones.
* **Edit**: Edits the comment, query, group and sort order. With **(Keep
  current)**, the bookmark leaves that setting unchanged when it is loaded;
  older bookmarks without these options behave the same way. With a folder
  selected, it changes its name.
* **Shortcut**: Assigns a key combination that loads the bookmark from any
  window of the application.
* **Delete**: Removes the selected bookmark, or the selected folder with
  everything in it, after asking if it is not empty.
* **Move Up / Down**: Reorders the bookmarks and folders inside their folder.

#### History

Keeps a record of your past searches and opened files/directories.

* **History Table**: Lists your browsing history with the query/path and the
  date
  it was accessed.
* **Double-Click**: Re-executes the selected history entry.
* **Clear All Button**: Clears the entire history.
* **Delete Selected Button**: Removes the selected entry from history. It is
  also in the context menu.
* **Delete Older Button**: Removes the selected entry and all older entries from
  history.

#### Regions

Shows the regions (faces, pets, bodies, objects and landmarks) stored in the
images of the current folder or search as thumbnails, instead of the image
thumbnails. Only the images that pass the current filters are used.

![Bagheera Image Viewer - Regions tab](BagheeraView%20-%20regions%20(en).png)

* **Only in displayed images**: Checked by default, the regions come from the
  images of the current folder or search, as described above. When unchecked,
  the regions of all the images of the library are shown: the images of its
  active scope (see [Library](#76-library)), including hidden files and
  folders only when the Scanner settings say so. The folders are searched
  again each time the option is unchecked, the active scope changes or those
  settings change; the option is remembered between sessions.
* **Region Tree**: Lists each region type with its number of regions. Below it
  are the tags the regions belong to, following the tag hierarchy, and an
  **Unnamed** entry with the regions that have no name or whose name does not
  match any tag of the image. The regions are read in the background the first
  time and kept in the cache, so later visits are immediate; the progress is
  shown below the tree.
* **Search Regions**: Filters the tree by tag.
* **Selecting an entry** replaces the thumbnail grid with the thumbnails of its
  regions (512 pixels at most, keeping the aspect ratio). Selecting a region
  type or a tag with tags below it groups the regions by tag. The thumbnails
  follow the size slider and the sort order of the main window; the grouping
  combo of the status bar does not apply to them and is disabled.
* **Images Button / Esc**: Shows the image thumbnails again, with the same
  selection and scroll position as before.
* **Double-click or Enter**: Opens the image of the region in a viewer that
  shows the whole image with the region highlighted. **Next** and **Previous**
  go to the next and previous region (an image with several regions appears
  once per region), and the selection in the region view follows the viewer.
* **Context menu**: Open the image, show it in the image thumbnails, rename
  the region, remove the selected regions (after confirmation), or copy the
  file path.
* **Keyboard**: Arrow keys, Home, End, Page Up and Page Down move through the
  regions; **F2** renames the current region; the select all/none/invert
  shortcuts act on the regions. Deleting, moving or renaming files is not
  available while the regions are shown.
* **Tags, rating and comment of the selected regions**: While the regions are
  shown, the **Tags** and **Information** tabs (and the map) work on the images
  of the selected regions, each image once, instead of the image selection.
  For example, select several regions, check a tag and click **Apply Changes**
  to add it to all their images.
* **Changes are applied at once**: renaming, moving or removing a region (here,
  in a viewer or in the Rename Tag dialog), editing tags, or changes made by
  other applications update only the affected thumbnails. A renamed region
  keeps its cached thumbnail.

### 3.3. Layouts Tab

A layout keeps the size and position of the main window and of the open viewers,
with the search and the images they were showing. Layouts can be saved, edited,
and restored on X11 or KDE Wayland. On Wayland, KWin provides the actual frame
geometry when saving and KWin scripting applies it when restoring. Coordinates
saved under different display-server or monitor configurations may need manual
adjustment.

![Bagheera Image Viewer - Layouts tab](BagheeraView%20-%20layouts%20(en).png)

* **Layouts Table**: Lists your saved layouts with their names and last modified
  dates.
* **Load**: Restores the selected layout.
* **Create**: Saves the current window arrangement as a new layout. You'll be
  prompted for a name.
* **Save**: Overwrites the selected layout with the current window arrangement,
  after confirmation.
* **Edit layout name**, **Copy** and **Delete**: Rename the layout, duplicate it
  with another name or delete it.

Without opening the tab, `S` saves the current arrangement (it asks for a new or
existing name) and `L` opens a list to load a layout, which can be sorted by
last use, name or creation date. A layout can also be loaded by typing
`layout:/name` in the search bar or on the command line.

### 3.4. Maps Tab

The Maps tab displays GPS locations for the currently selected images. It
requires QtWebEngine and an internet connection to load the map.

![Bagheera Image Viewer - Maps tab](BagheeraView%20-%20maps%20(en).png)

The red markers show where the photos selected in the grid were taken. Clicking
a marker selects its photo. The number of selected photos with GPS data is shown
above the map, and those without it are listed below.

* **Search field**: Enter decimal coordinates (`38.199083, 128.466750`), DMS
  coordinates (`38°11'56.7"N 128°28'00.3"E`), a complete Google Plus Code, or a
  place name. Press Enter or click the map-marker button to search. Place names
  are looked up using Nominatim.
* **Search result marker**: A successful search places a temporary marker on the
  map. Clicking the marker removes it. A free map click also creates a
  temporary marker when location editing is not active.
* **Open in Google Maps**: Opens the selected image location in Google Maps. If
  the selected images have different locations, a chooser lets you select one.
  A temporary search or map-click marker is offered first as a location without
  an associated photo.
* **Set / edit location**: Starts editing: click on the map to assign that point
  to all the selected images, or right-click to cancel. It requires the `exiv2`
  library. When a photo moves more than 100 metres, the data about the old
  place, such as the altitude, are removed; the names of the place, if it has
  them, do not change.
* **Copy location**: Copies a location from a selected image or a temporary
  marker to the selected images. When locations differ, choose which location
  to copy; then choose all selected images or only those without a location.
  Cancel leaves the images unchanged.
* **Clear GPS location**: Removes all the GPS data of the photo. If it also has
  the names of the place, such as the city and the country, it asks whether to
  remove them too. It works on a single selected photo.

When a temporary marker exists, it can also be used as the source for copying
coordinates, including when only one image is selected. Searching recenters the
map and zooms to approximately a one-kilometre radius only when the current
view is wider; it does not zoom in further when the map is already closer.
Assigning GPS coordinates preserves the current map view.

## 4. Image Viewer

The Image Viewer is a separate window that opens when you double-click a
thumbnail or open a single image file. Several viewers can be open at once;
`Shift+Q` closes them all.

![Bagheera Image Viewer - Viewer with regions and filmstrip](BagheeraView%20-%20viewer%20(en).png)

Almost all its features are in its context menu (right-click on the image) and
have a keyboard shortcut, which can be changed (see [Keyboard
Shortcuts](#8-keyboard-shortcuts)).

![Bagheera Image Viewer - Context menu of the viewer](BagheeraView%20-%20viewer%20menu%20(en).png)

The status bar at the bottom shows the position in the list, the dimensions of
the image, the zoom and the tags. `F3` shows or hides it.

### 4.1. Navigation

* **Next / Previous Image**: `Space` and `Backspace`, `Page Down` and `Page Up`,
  or the mouse wheel. The selection of the grid follows the image shown.
* **First / Last Image**: `Home` and `End`.
* **Pan the image**: When it does not fit in the window, drag it with the mouse.
* **Pause Animation** (`Shift+P`): Stops or resumes animated images.
* **Show/Hide Main Window** (`Ctrl+H`): Useful when the viewer was opened
  directly with an image.

### 4.2. Zooming

* **Zoom In / Out**: Use the `+` / `-` keys, the mouse wheel with `Ctrl`, or the
  options of the **Zoom** menu.
* **Reset Zoom** (`Z`): Shows the image at 100% of its actual size.
* **Fit to Screen / Actual Size**: In the **Zoom** menu, switches between
  fitting the whole image and its actual size.
* **Double-click on a region**: Zooms in and centers that region.

### 4.3. Fullscreen Mode

`F11`, or a double-click on the image outside any region, turns fullscreen on
and off. The cursor and the status bar hide after a few seconds of inactivity.
`Esc` leaves fullscreen and, when it is not active, closes the viewer.

### 4.4. Slideshow

* **Start Slideshow** (`F6`): Automatically cycles through the images at the
  configured interval. The window title shows **[Slideshow]**.
* **Start Reverse Slideshow** (`Shift+F6`): Cycles through the images in reverse
  order.
* **Set Interval...**: Sets the time each image is shown, from 1 to 3600 seconds
  (3 by default).

During the slideshow only the keys that stop it, fullscreen and `Esc` work. It
waits while a menu or a dialog is open. It is not available when comparing
several images.

### 4.5. Filmstrip

A strip of thumbnails along one edge of the viewer, with the images of the list.
Click one to show it, or drag it to another application. When an image is opened
directly, the strip fills with the other images in its directory. Cached
thumbnails are loaded and missing ones are generated in the background,
prioritizing those currently visible.

* **Show Filmstrip** (`F4`): Shows or hides the strip.
* **Context menu**: Copies the image or its path to the clipboard.
* **Position**: Chosen in the Settings (Bottom, Left, Top or Right); it applies
  to the viewers opened afterwards.

### 4.6. Region Detection

A region is a named box on a face, a pet, a body, an object or a landmark. Its
name is a tag of the image, and the regions are stored in the metadata of the
file (this requires the `exiv2` library).

**Show and detect**

* **Show Faces & other regions** (`F8`; `F7` from the main window): Shows or
  hides the boxes and their names. The color depends on the type of region.
* **Detect faces** (`F`) and **Detect pets** (`P`): Analyze the image and add the
  regions found.
* **Names of the detected regions**: With person recognition enabled, a known
  face gets its tag without asking. For the others a name is requested or the
  unrecognized person tag is assigned, depending on the Settings. When you name
  a face, Bagheera learns it for the next images.

**Add by hand**

* **Drag with the left button**, while the regions are shown: Draws a region.
  Its type is **Face** unless you first choose **Add pet**, **Add body**, **Add
  object** or **Add landmark** in the **Regions management** menu; the status
  bar shows the type of the next region.
* **Drag with the middle button**, at any time: Draws a region and asks for its
  type. Holding `Ctrl` also asks for it with the left button.
* **`Shift` while drawing**: Uses the last name again, without asking.

**Change**

* **Move or resize**: Drag the region or its edges.
* **Rename region**: Changes the tag assigned to a region. Clicking its name
  does the same.
* **Delete region**: Removes the region.
* **Show All Regions of '...'**: Opens the region thumbnails of that tag in the
  main window (see [Regions](#regions)).
* **Delete person recognition data** (faces only): Deletes the record linked to
  the region. When there is no direct link, the face is identified again and the
  record is only deleted if it matches the assigned name.
* **Zoom to Highlighted Region** (`Shift+Z`): When the viewer was opened from
  the region thumbnails, zooms and centers the view on the highlighted region.

To detect regions in many images at once, use **Scan for persons & pets** in the
main menu (see section 6.3).

### 4.7. Image Manipulation

* **Rotate Left / Right** (`Ctrl+-` / `Ctrl++`) and **Flip** horizontally or
  vertically: In the **Manipulate view** menu. They only change the image on
  screen, not the file. To change the file, use **Modify Image** in the
  thumbnail menu (section 5.1).
* **Crop Mode** (`C`): Select an area of the image by dragging the mouse. The
  selection can be moved and adjusted with its handles; hold `Shift` to keep its
  aspect ratio. The status bar shows **[CROP]**.

![Bagheera Image Viewer - Crop mode](BagheeraView%20-%20crop%20(en).png)

Right-click on the selection to choose:

* **Save Selection...** (`Ctrl+S`): Saves the selected area as a new image.
* **Find similar images**: Searches using only the selected area (see section
  5.3). Its search vector is calculated each time and is not saved.
* **Close**: Leaves crop mode.

### 4.8. File Operations

* **View**: Opens the current image in another viewer.
* **Open**: Lists the applications installed for this type of file.
* **Open location with Dolphin**: Opens the folder in the file manager with the
  image selected.
* **Reverse Image Search**: As in the thumbnail menu (section 5.1).
* **Rename** (`F2`): Renames the file of the current image.
* **Clipboard**: Copies the image, the path of the file or that of its folder.
* **Move to Trash** (`Delete`) and **delete permanently** (`Shift+Delete`): They
  are not in the menu. They delete the image the viewer shows (that of the
  active pane when comparing several), even if others are selected in the main
  window.

### 4.9. Properties Dialog

It is opened with `Alt+Enter` and has three tabs:

![Bagheera Image Viewer - Properties of an image](BagheeraView%20-%20properties%20(en).png)

* **General**: Name, location, size, dates, dimensions, format and other data of
  the file. If the file modification time differs from the EXIF capture time,
  you can adjust the date and time and select **Assign exiv date** to apply it
  to the file.
* **Metadata**: Extended attributes of the file (*xattr*), such as the tags, the
  rating and the comment.
* **EXIF**: EXIF, XMP and IPTC metadata included in the image (requires the
  `exiv2` library).

In **Metadata** and **EXIF**, a double click edits a value, and the buttons add a
property, delete the selected ones, delete all of them, save the changes or cancel
them. Only what you have changed is written.

* A property with several values, such as the keywords, shows them separated by
  commas. Put a value that contains a comma in quotes: `"sea, sun", beach`.
* The attributes that are not text, such as those that Samba saves, can be deleted
  but not edited.

### 4.10. Comparing Images

The viewer can show two, three or four images at once: the current one and the
next ones in the list. When there are not enough next images, the previous ones
fill the other panes, and if there are no more images, the current one is
repeated. The images are fitted to their panes. To change the one in a pane, click on it and go to the next or
the previous image.

![Bagheera Image Viewer - Comparison of four images](BagheeraView%20-%20compare%20(en).png)

* **Single View** (`Alt+F1`), **Compare 2 Images** (`Alt+F2`), **Compare 3
  Images** (`Alt+F3`) and **Compare 4 Images** (`Alt+F4`): Change the number of
  panes, starting with the image of the active pane, the last one you clicked.
  The shortcuts and the menu act on that pane. If the desktop uses these keys
  (in KDE Plasma, `Alt+F4` closes the window and `Alt+F3` opens its menu),
  `Alt+1` to `Alt+4` do the same.
* **Link Panes** (`Alt+L`): Zoom and scroll apply to all the panes at once. The
  status bar shows **[Linked]** or **[Unlinked]**.

### 4.11. Quick Tags and Rating

* **Quick Tags** (`T`): Opens a menu with the recently used tags and those added
  to the quick tags. The ones the image already has are checked. A click or
  `Space` sets or removes them, and the menu stays open so that you can choose
  several. **Add tag** (`A`) lets you type another one.
* **Rating**: The keys `1` to `9` and `0` set a rating from 1 to 10 (half stars)
  and `Ctrl+0` deletes it. It is also in the context menu.

## 5. Context Menus

### 5.1. Thumbnail Grid Context Menu (Right-click on a thumbnail)

![Bagheera Image Viewer - Thumbnail context menu](BagheeraView%20-%20context%20menu%20(en).png)

**Rename**, **Move to**, **Copy to**, **Move to Trash**, **Delete**, **Quick
Tags** and **Export Metadata to the Images** act on all the selected images; the
other actions, on the first of them.

* **View**: Opens the image in the viewer, which can go through all the images
  of the grid.
* **Select Submenu**: **Select All** (`Ctrl+A`), **Select None**
  (`Ctrl+Shift+A`) and **Invert Selection** (`Ctrl+I`).
* **Open Submenu**: Lists the applications installed for the type of file.
* **Open in Fullscreen Viewer**: Opens the image in the viewer in fullscreen.
* **Open and search location**: Scans the directory containing the image and
  applies it as the current search.
* **Open location with Dolphin**: Opens the folder in the file manager with the
  image selected.
* **Reverse Image Search**: Sends the selected image straight to all
  available engines or to Bing, Google, TinEye, or Yandex, and opens their
  results in the browser. No intermediate image host is used. It asks for
  confirmation first, since the search engines may keep the image. Google Lens
  receives the image from the browser itself, through a small local page.
  This option is available in both the thumbnail and image viewer context
  menus.
* **Quick Tags**: Sets or removes the recently used tags (see section 4.11).
* **Compare**: Shown only when exactly two images are selected. See section 5.4.
* **Find similar images**: See section 5.3.
* **Rename...** (`F2`): Renames the file. With several images selected, it asks
  for the name of each one.
* **Move to...** and **Copy to...**: Move or copy the images to another folder.
* **Modify Image Submenu**: **Rotate** left or right and **Flip** horizontally
  or vertically. These change the file on disk. They work with JPEG (requires
  `exiftool`), PNG, BMP and TIFF files, not with RAW ones; when an image cannot
  be modified safely, you are told so and it is not changed. Its modification
  date moves forward two seconds, so other programs see that it has changed.
  **Export Metadata to the Images...**: See section 5.5.
* **Move to Trash** (`Delete`): Moves the files to the system trash.
* **Delete** (`Shift+Delete`): Deletes the files permanently, after
  confirmation.
* **Clipboard Submenu**: Copies the image, the path of the file or the path of
  its folder.
* **Regenerate Thumbnail**: Forces the regeneration of the thumbnail of the
  image.
* **Properties**: Opens the Properties dialog (see section 4.9).

When renaming, moving or copying onto an existing file, you are asked before it
is overwritten.

### 5.2. Group Header Context Menu (Right-click on a group header)

* **Collapse/Expand Group**: Toggles the visibility of images within that group.
* **Select All**: Selects all images in the group without changing the selection
  in other groups.
* **Select None**: Deselects images in the group without changing the selection
  in other groups.
* **Invert Selection**: Inverts the selection of images in the group without
  changing the selection in other groups.

### 5.3. Find Similar Images

Finds the images that look most like the chosen one according to an AI model. It
is opened from the menu of a thumbnail or, to search with only a part of the
image, from the crop menu of the viewer. It needs the `faiss` and `mediapipe`
libraries; the model is downloaded the first time.

![Bagheera Image Viewer - Similar images](BagheeraView%20-%20similar%20images%20(en).png)

* **Similarity Threshold**: Minimum similarity of the results, from 40 to 100%
  (65% by default). Click **Rescan** after changing it.
* **Rescan**: Searches again. If another image has been selected in the main
  window, it searches for that one; otherwise it repeats the search for the same
  image or crop. The title of the window shows the image searched for.
* **Search only in displayed images**: Checked by default, it searches the
  images of the grid. When unchecked, it searches the library (its active scope,
  see [Library](#76-library)).
* **Results**: The table shows the similarity percentage of each image. The
  selected one is shown on the right; long names are shortened, and shown in
  full when hovering over them.
* **Context menu**: View or open the image, open its location, compare it with
  the image searched for (see section 5.4), quick tags, rating, regions, clipboard, trash, delete and properties.
* **Zoom**: `+`, `-` or `Ctrl` + wheel; `Z` resets it and `Ctrl+Z` toggles
  fitting to the screen.

The calculated vectors are kept, so the next searches over the same images are
much faster.

### 5.4. Compare Two Images

**Compare** opens a window with two images: those selected in the grid or, from
the similar images window, the image searched for and the selected result. It
requires the `imagehash` library.

It works as the duplicate manager (see section 6.2.1), with the same views,
actions and shortcuts, but without the list of pairs, **Keep Both**,
**Keep Group** and **Skip**. The most recent image is on the left.

* **Undo** (Backspace): takes the place of the Skip button and reverts the last
  action made in this window. The pair is only marked as pending or ignored
  again if it was before.

### 5.5. Export Metadata to the Images

Bagheera keeps the tags, the rating and the comment in the extended attributes of
the file, which other programs may not read and which are lost when you send the
image or copy it to some disks. **Modify Image > Export Metadata to the
Images...** writes them inside the selected images, only when you ask for it
(requires the `exiv2` library). Choose what to write:

* **Tags**: The full tags, for digiKam and Lightroom (`digiKam:TagsList` and
  `lr:hierarchicalSubject`), and their last level as keywords (`dc:subject`),
  which nearly every program reads. The tags of people are included.
* **Names of the people**: The people linked to the tags of the image in Bagheera
  Manager, those of the tags under the roots of faces and bodies, and the names of
  the faces (`PersonInImage`). A person linked to Wikidata also has its
  identifier, which tells two people with the same name apart.
* **Comment, as the description**: In `dc:description`.
* **Rating**: From 1 to 5 stars, in `xmp:Rating`. Half a star counts as one.

If the image already has the same data in other places, such as the IPTC keywords
or the other lists of digiKam, they are brought up to date too.

What other programs wrote is kept, and the images that have something other than
Bagheera are listed at the end. Mark **Replace what other programs wrote** to leave
only what Bagheera has, for example when the images still have tags that you have
renamed. Where Bagheera has nothing, nothing is replaced.

Export again after changing the tags: what you have removed in Bagheera is also
removed from the images, and those without changes are not written. The files keep
their date and their ignored pairs of duplicates. JPEG, PNG, WebP, TIFF and JPEG
2000 images are written; RAW, GIF, BMP and HEIC ones are not.

The names of the people go with every copy of the image that you share.

## 6. Main Menu Options

The main menu is opened with the menu button (three horizontal bars) at the end
of the search bar.

![Bagheera Image Viewer - Main menu](BagheeraView%20-%20main%20menu%20(en).png)

Its first options open each tab of the sidebar (section 3). The others are
described below. **Configure Keyboard Shortcuts...** is explained in [section
8](#8-keyboard-shortcuts).

### 6.1. Cache Management

* **Clear cache (X items, Y MB, Z MB on disk)**: Clears the entire in-memory and
  on-disk thumbnail cache. This action is irreversible. The file of the cache is
  deleted at once and a new one is created. It cannot be done while the cache is
  being used (images are being loaded, the cache maintenance is running or the
  application is open twice): a message asks you to wait and try again.
* **Cache maintenance**: Removes cache entries for files that no longer exist,
  along with outdated metadata and directory entries. It runs in the
  background, with its progress in the status bar. The entries of files in
  folders that are not available, such as a disconnected drive, are kept; those
  of a folder deleted from a drive that is still connected are removed. The
  entries of the images deleted from Bagheera, or with another program while
  they are shown, are removed on their own.

### 6.2. Duplicate Detection

(Requires `imagehash` library to be installed)

* **Current search detection**: Finds duplicate images only among the images
  currently displayed in the thumbnail grid.
* **Current search detection ignoring cache**: Calculates again the hashes of
  the images displayed, even if cached data exists.
* **All files detection**: Scans the images of the library (its active scope,
  see [Library](#76-library)) for duplicates.
* **All files detection ignoring cache**: Calculates again the hashes of all the
  images of the library.
* **Review ignored pairs**: Opens a window to manage the pairs previously marked
  as ignored.
* **Delete all ignored pairs**: Forgets all the ignored pairs, after
  confirmation. They will be detected again in the next scan.
* **Hashes maintenance**: Removes the hashes, pending and ignored pairs and
  similarity vectors of images that no longer exist and rebuilds the internal
  index (BK-Tree) used for duplicate detection. If an image was moved with
  another program and has not been detected in its new folder yet, its pairs
  will be detected again. It also calculates again the similarity of
  the pairs stored as 100% by earlier versions, which may be two photos of a
  burst; the ignored ones that would no longer be detected (not even by the AI
  comparison, when it is enabled) are only deleted if you confirm it. It
  runs in the background, with its progress in the status bar. The entries of
  files in folders that are not available, such as a disconnected drive, are
  kept; those of a folder deleted from a drive that is still connected are
  removed. When most of the database file is free space, it is made smaller.
* **Clear hashes (X items, Y MB on disk)**: Deletes all the hashes and the pairs
  pending review, which will be calculated again in the next detections. The
  ignored pairs are kept. This action is irreversible.

#### 6.2.1. Duplicate Manager dialog

![Bagheera Image Viewer - Duplicate manager, side by side](BagheeraView%20-%20duplicates%20(en).png)

The list on the left shows the pairs found, with these columns: the type
(**Duplicate** by its hash, **Similar** by AI, or **Both**), the percentages
**Hash %** and **AI %**, the **Group** and the names of the files. The dropdown
above it limits it to **Duplicates only**, **Similar only** or **Confirmed by
both**. Each image has a context menu with the usual actions.

Long filenames are shortened in the middle when needed; hover over a filename
label to see the complete name. The same applies to the similar-image preview.

When a duplicate pair is open for resolution, the dialog presents two tabs:

* **Side by Side**: displays both images with synchronized zoom and scroll when
  the **Link Panes** button is enabled (default). The **L** hotkey toggles it.
* **Overlay**: compares both images in one of four sub-modes:
  * **Toggle**: shows one image at a time; press **Tab** or double click to
    switch layers.
  * **Split**: a draggable vertical divider reveals one image on each side.
  * **Difference**: real-time pixel difference between the two images.
  * **Opacity**: a slider (0-100 %) controls the transparency of the top layer.

![Bagheera Image Viewer - Duplicate manager, overlay](BagheeraView%20-%20duplicates%20overlay%20(en).png)

Overlay navigation:

* **Mouse wheel / drag**: moves both layers together.
* **Shift + wheel / drag**: only the top layer.
* **Ctrl + wheel / drag**: only the bottom layer.
* **Double click**: toggles between fit-to-window and 1:1 (real pixels).
* **Z**: resets the view (+ re-centers the splitter or sets the opacity to 50 %
  in the corresponding sub-mode); S swaps the layers.

Bottom action bar (always visible):

* **Trash Left / Trash Right** (U / I): sends the image of the pane to trash.
  Its ignored pairs are kept until the next hashes maintenance: they are still
  ignored if the image is restored, with Undo or with another program. Those of
  an image deleted from the thumbnails are forgotten, so they show up again.
* **Overwrite** (W): renames the image of the active pane (in **Toggle**, the one
  shown) to the name of the other one,
  replacing it (a copy is used when the rename is not possible). The replaced
  file is always sent to the trash before the move, so it can be recovered. A
  confirmation dialog always shows both full paths first.
* **Keep Both** (O) and **Skip** (P) resolve the current pair. Keep Both marks
  the pair as ignored so it does not show up again in later scans.
  * **Ctrl + click** on Keep Both ignores every pair in the list at once.
  * **Deduced ignores**: when two pairs sharing an image are kept (A-B and
    B-C), the third pair (A-C) is ignored too, as long as it is not more
    similar than the other two and is not an exact duplicate. Pairs ignored in
    earlier sessions count as well, and deductions chain. A notice below the
    list shows how many pairs were deduced; Undo reverts them together with
    the pair that triggered them. This can be disabled in Settings (see
    Section 7.7).
* **Keep Group** (G): ignores at once every pair of the current pair's group
  that is visible with the current type filter. It is only enabled when the
  group has more than one pair.
* **Undo** (Backspace), in the drop-down menu of the Skip button, reverts the
  last action made while the window is open, and can be repeated to revert
  the earlier ones. The menu entry names the action it will revert. The pairs
  come back to the list at their places:
  * **Skip**: the pair is listed again.
  * **Keep Both / Keep Group** (including the deduced pairs and a whole
    Ctrl + click batch): the pairs are removed from the ignored list and
    marked as pending again.
  * **Trash Left / Trash Right / Move to Trash**: the image is restored from
    the trash to its original folder, and every pair it was part of comes
    back. An image deleted permanently cannot be restored.
  * **Overwrite**: the renamed image gets its old name back (when a copy was
    used, the copy is removed) and the replaced image is restored from the
    trash.
  * **Remove from ignored** (when reviewing the ignored pairs): the pair is
    ignored again.

  Shift + click on Keep Both also undoes the last action. The window stays
  open when the last pair is resolved, so that action can be undone too.
* When reviewing the ignored pairs, the Skip button becomes **Remove from
  ignored**.

The size and resolution labels below each image are colored independently to
show which file wins each comparison, and the percentage column of the list
applies the same color coding to every row.

The **Group** column gathers mutually similar images (A-B, B-C, A-C...) into
numbered groups, ordered by their most similar pair, and keeps the pairs of
each group together in the list. Pairs that do not belong to a larger group
show a dash. Groups are limited to 20 images (`duplicate_group_max_size` in the
configuration file, 0 = no limit), joining the most similar pairs first, so a
chain of slightly different images does not end up in a single huge group.

### 6.3. Regions

![Bagheera Image Viewer - Batch region detection](BagheeraView%20-%20batch%20regions%20(en).png)

* **Scan for persons & pets**: Opens the batch detection dialog, which detects
  faces or pets in several images at once.
  * **Region**: **Faces** or **Pets**.
  * **Search only in displayed images**: When unchecked, the library (its active
    scope) is searched. The number of images is shown below. When checked, the
    batch uses the list as it is when it starts; later changes of view do not
    alter it.
  * **Forced tag**: Name given to all the detected regions. It is required for
    pets. Without it, known faces are named automatically and for the others the
    name is requested or the unrecognized person tag is assigned.
  * Images that already have a region of that type are skipped. It requires the
    `exiv2` library.
* **Person recognition maintenance**: Checks the reference faces of person
  recognition (the named faces used to recognize people) and offers to delete
  the ones whose image no longer exists, for example because it was deleted or
  moved with another program. Faces of images in folders that are not
  available, such as a disconnected drive, are reported apart and kept unless
  you choose to delete them too. The check runs in the background and nothing
  is deleted without confirmation. Renaming, moving or deleting images from
  Bagheera keeps their reference faces up to date on its own.

### 6.4. Library Scope

Chooses the active library scope (see [Library](#76-library)): **Full
library** or one of the named scopes. The change applies at once, without
restarting: duplicate detection, region scans, the region browser and
similar image searches use the new scope, and the tag editor shows its
visible tags. Work already running keeps the library it started with.
**Edit Library Scopes...** opens the Settings on the Library tab.

### 6.5. Settings

Opens the Settings dialog (see Section 7).

### 6.6. Language

Changes the language of the application: **System**, English, Español or Galego.
A restart is required for the change to take full effect.

### 6.7. Handbook and About

**Handbook** opens this manual in the language of the application. Its sections
are in a tree at the left, and the field at the top searches its text, even if
you type it without accents: `Enter` or `F3` goes to the next match and
`Shift+F3` to the previous one. **About** displays information about the Bagheera
Image Viewer, including its version and author.

## 7. Settings

The **Settings** dialog, opened from the main menu, lets you customize the
application. Its tabs are:

### 7.1. Thumbnails

![Bagheera Image Viewer - Settings, Thumbnails tab](BagheeraView%20-%20settings%20thumbnails%20(en).png)

* **Thumbs refresh interval (ms)**: Delay before refreshing thumbnails after
  resizing.
* **Thumbnails background color**: Background color of the thumbnail grid.
* **Thumbnails filename, tags and rating color**: Colors of the texts under each
  thumbnail.
* **Thumbnails filename and tags font size**.
* **Filename lines**, **Folder name lines** and **Tag lines**: Number of lines
  of each text.
* **Tooltip background color** and **text color**: Look of the tooltips of the
  thumbnails.
* **Show filename**, **rating** and **tags**: Elements visible under each
  thumbnail.
* **Show grouping timeline**: Shows the side bar of the grouped views (section
  2.2).

### 7.2. Image Viewer

* **Viewer mouse wheel speed**: How fast the mouse wheel changes images, from 1
  to 10.
* **Auto resize window on zoom**: Fits the viewer window to the content when
  zooming or changing images.
* **Filmstrip Position**: Bottom, Left, Top or Right, for the viewers opened
  afterwards.

### 7.3. Quick tags

* **Max MRU tags**: How many recently used tags the **Quick tags** menu
  remembers.
* **Plain tags**: Lists each tag of the **Quick tags** menu by its full name.
  When unchecked, the menu shows first the 5 last used tags not assigned to
  the image, the latest first, which the keys `1` to `5` set, and then all of
  those tags grouped in submenus by their levels, in alphabetical order:
  `tag1/a/c` and `tag1/b` show one `tag1` submenu holding an `a` submenu with
  `c`, and the `b` entry. **Add tag** and the tags of the image, by name,
  follow. Checked by default.
* **List of quick tags**: Adds (**Create**) and removes (**Delete**) tags of
  that menu.

The visible tags of the **ALL TAGS** tree are set for each library scope in the
[Library](#76-library) tab.

### 7.4. Regions

![Bagheera Image Viewer - Settings, Regions tab](BagheeraView%20-%20settings%20regions%20(en).png)

There is a sub-tab for each type of region (**Face**, **Pet**, **Body**,
**Object** and **Landmark**), with these options where they apply:

* **Person tags, Pet tags...**: Root tags of the type, separated by commas. The
  tags below them (for example, `People/John`) are the names of its regions.
  Only top-level tags, without `/`, are allowed, and each one can belong to a
  single type.
* **Detection Engine**: Library used to process the image. MediaPipe is
  preferred for faces when available; automatically detected regions (faces and
  pets) less than 126 pixels wide or high are discarded to reduce
  false positives.
* **Download Model**: Downloads the AI models needed by MediaPipe.
* **Box color**: Color of the box drawn around the regions.
* **Max history**: Number of recent names offered when naming a region.
* **Use last name by default**: Fills the name box with the last name used.
* **Enable person recognition** (**Face** only): Identifies the detected faces
  by comparing them with those already named.
* **Unrecognized person action** and **Unrecognized person tag** (**Face**
  only): What to do with the faces that are not identified: **Ask for name** or
  **Assign unrecognized tag**.

The **Interface** sub-tab contains:

* **Reset to 'Face' after selection**: After adding a region of another type,
  the next one is a face again.
* **Region thumbnail margin**: Space added around each region in the Regions
  tab, from 0 to 50% of its size (0% by default). Changing it creates those
  thumbnails again.

### 7.5. Scanner

![Bagheera Image Viewer - Settings, Scanner tab](BagheeraView%20-%20settings%20scanner%20(en).png)

* **Scan Max Level**: Depth of the subfolders that are scanned, from 0 to 10.
  With `0` only the current folder is shown (see [Directory
  Navigation](#22-thumbnail-grid)).
* **Scan Batch Size**: Number of images loaded in each batch, from 16 to 128.
  The scan adds placeholders for the images before generating their thumbnails;
  the visible ones take priority.
* **Generation threads**: Maximum number of simultaneous threads to generate
  thumbnails, from 1 to 32.
* **Scan hidden directories** and **Scan hidden files**: Include the folders and
  files whose names begin with a dot.
* **File search engine**: **Bagheera**, with its whole syntax, or **Baloo**,
  which runs the `baloosearch` command.

### 7.6. Library

![Bagheera Image Viewer - Settings, Library tab](BagheeraView%20-%20settings%20library%20(en).png)

The library is the set of folders used by duplicate detection (**All files
detection**),
region scans, the region browser (with **Only in displayed images**
unchecked) and similar image searches. A **library scope** limits it to a
part of your images, for example a single trip or a family archive, and can
show other tags in the tag editor. The caches are shared by all the scopes,
so switching scopes does not compute anything again.

* **Library scope**: Chooses the scope whose settings are shown: **Full
  library** or a named scope. The selected scope becomes the active one when
  the dialog is accepted. The buttons next to it create a new scope (it starts
  with the folders shown), rename the selected one and delete it (its folders
  are not changed). The active scope can also be changed from the main menu
  (see [Library Scope](#64-library-scope)) or with the `--library` option.

The **Folders** sub-tab sets the folders of the scope shown:

* **Whitelist (folders to include)**: Folders that form the library. The
  scanner's hidden directory and file settings apply within these folders. A
  folder explicitly listed in the whitelist is scanned even if it is hidden;
  hidden directories below it and hidden files still follow their respective
  settings.
* **Blacklist (folders to exclude)**: Folders inside the whitelist that are
  left out of the library.
* **How both lists combine**: For each image, the closest folder listed in
  either list decides: the image is included when it is a whitelist folder
  and excluded when it is a blacklist folder. For example, with `/photos` in
  the whitelist, `/photos/old` in the blacklist and `/photos/old/best` in the
  whitelist again, the images of `/photos/old/best` are included and the rest
  of `/photos/old` is not. A folder listed in both lists is excluded. Every
  feature that uses the library follows this rule.
* The number of images in the folders shown is counted in the background below
  the lists.

The **Visible tags** sub-tab sets the regular expressions (one per line) that
filter the **ALL TAGS** tree of the tag editor:

* An empty whitelist includes every tag; otherwise, a tag must match at least
  one whitelist expression.
* A matching blacklist expression excludes a tag. An empty blacklist excludes
  nothing.
* Expressions are matched against the full hierarchical tag path. If a parent
  tag is hidden, its descendants are hidden too.
* **USED TAGS** always shows tags applied to the selected images, regardless of
  these filters.
* A named scope chooses how it filters the tags with **Visible tags**: **Use
  those of the full library** (the default; they are shown read-only), **Add
  these to those of the full library**, or **Use only these**.

### 7.7. Duplicates

![Bagheera Image Viewer - Settings, Duplicates tab](BagheeraView%20-%20settings%20duplicates%20(en).png)

* **Method**: **Histogram + Hashing** or **ResNet (AI Based)**. ResNet is
  disabled unless its required libraries are installed.
* **Duplicates Similarity Threshold**: Tolerance of the hash comparison, from 50
  to 100%. Higher values require images to be more similar to be considered
  duplicates. The pairs found by the hash are checked with their colors and
  their pixels, which lower the percentage of images that only look alike at a
  small size, such as two photos of a burst: 100% is left for copies, even
  resized or recompressed. Changing it deletes the stored results, after
  confirmation.
* **Similarity Threshold**: Initial value of the search for similar images
  (section 5.3), from 40 to 100%.
* **Use AI similarity (FAISS/MediaPipe) for duplicate detection**: Adds the
  visual comparison based on AI models.
* **AI similarity threshold**: Tolerance of that comparison, from 70 to 100%.
* **Confirm before deleting duplicates**: Asks for confirmation before moving a
  duplicate image to the trash.
* **Deduce ignored pairs**: When A-B and B-C are kept, also ignore A-C unless it
  is more similar than them or an exact duplicate (enabled by default).
* **Delete key sends to trash by default**: When unchecked, `Delete` removes the
  images permanently.

The folders used by **All files detection** are those of the library (see
[Library](#76-library)).

## 8. Keyboard Shortcuts

You can view and edit the keyboard shortcuts of the application from the main
menu (**Configure Keyboard Shortcuts...**).

![Bagheera Image Viewer - Keyboard shortcuts](BagheeraView%20-%20shortcuts%20(en).png)

The shortcuts are organized in categories: those of the main window, the viewer,
the duplicate manager and the similar images. The search box at the top filters
the list. Single-key shortcuts do not act while you type in a field or when the
keyboard is in a tree or a list.

### 8.1. Customizing Shortcuts

1. Double-click on the action you want to change.
2. Press the new key combination.
3. If the combination is already assigned to another action, you are told so and
   nothing changes. Choose another one, or change that of the other action
   first.

The shortcuts of the duplicate manager and of the similar images only conflict
with those of their own category. Those of the bookmarks are assigned in their
tab (see [Bookmarks](#bookmarks)); if one is already in use, you are asked
whether to replace it.

### 8.2. Default Shortcuts

**Main window**

| Action | Shortcut |
| --- | --- |
| Quit the application | `Ctrl+Q` |
| Show/hide the main window | `Ctrl+H` |
| Close all viewers | `Shift+Q` |
| Load more images / all images | `Ctrl+D`, `Ctrl+Shift+D` |
| Save / load layout | `S`, `L` |
| Open the folder in the file manager | `Ctrl+F` |
| Move to trash / delete permanently | `Delete`, `Shift+Delete` |
| Rename | `F2` |
| Refresh content / hard refresh | `F5`, `Ctrl+F5` |
| First / last image | `Home`, `End` |
| Previous / next page | `Page Up`, `Page Down` |
| Go up folder (with the parent-directory item in the view) | `Ctrl+Shift+Up` |
| Previous / next folder (with the parent-directory item in the view) | `Ctrl+Shift+Left`, `Ctrl+Shift+Right` |
| Larger / smaller thumbnails | `+`, `-` |
| Rate from 1 to 10 / delete rating | `1`...`9`, `0` / `Ctrl+0` |
| Show faces | `F7` |
| Tags, Information, Filter, Bookmarks tabs | `Ctrl+Shift+T`, `Ctrl+Shift+I`, `Ctrl+Shift+F`, `Ctrl+Shift+B` |
| History, Regions, Layouts, Maps tabs | `Ctrl+Shift+H`, `Ctrl+Shift+R`, `Ctrl+Shift+L`, `Ctrl+Shift+M` |
| Select all / none / invert | `Ctrl+A`, `Ctrl+Shift+A`, `Ctrl+I` |

**Viewer**

| Action | Shortcut |
| --- | --- |
| Close the viewer / leave fullscreen | `Esc` |
| Next / previous image | `Space`, `Backspace` |
| Fullscreen | `F11` |
| Status bar / filmstrip | `F3`, `F4` |
| Slideshow / reverse slideshow | `F6`, `Shift+F6` |
| Show faces and other regions | `F8` |
| Detect faces / pets | `F`, `P` |
| Quick tags | `T` |
| Rate from 1 to 10 / delete rating | `1`...`9`, `0` / `Ctrl+0` |
| Rotate right / left | `Ctrl++`, `Ctrl+-` |
| Zoom in / out / 100% | `+`, `-`, `Z` |
| Zoom to highlighted region | `Shift+Z` |
| Pause/resume animation | `Shift+P` |
| Crop mode / save crop | `C`, `Ctrl+S` |
| Single view / compare 2 / compare 3 / compare 4 | `Alt+F1`, `Alt+F2`, `Alt+F3`, `Alt+F4` (or `Alt+1` to `Alt+4`) |
| Link panes | `Alt+L` |
| Rename | `F2` |
| Properties | `Alt+Enter` |
| Show/hide the main window | `Ctrl+H` |
| Copy image / copy path | Not assigned |

**Duplicate manager**

| Action | Shortcut |
| --- | --- |
| Trash left / right | `U`, `I` |
| Keep both / keep group | `O`, `G` |
| Skip | `P` |
| Overwrite | `W` |
| Undo the last action | `Backspace` |
| Zoom in / out / reset | `+`, `-`, `Z` |
| Toggle fit / 1:1 | `Ctrl+Z` |
| Swap overlay layers | `S` |
| Link panes | `L` |

The window that compares two images uses the same shortcuts, except those of Keep
both, Keep group and Skip.

In the similar images window: `+`, `-`, `Z` and `Ctrl+Z`, with the same meaning.

## 9. Command Line Usage

You can launch Bagheera Image Viewer with specific arguments:

```bash
bagheeraview                              # Go back to the last search
bagheeraview /path/to/image.jpg           # Open the image in the viewer
bagheeraview /path/to/folder              # Show the folder
bagheeraview "search:/tags=landscape"     # Run a search
bagheeraview layout:/NAME                 # Restore a saved layout
bagheeraview --x11 [...]                  # Use X11 (XWayland) in a Wayland session
bagheeraview --resolution 1920x1080 [...] # Initial window size, WIDTHxHEIGHT
bagheeraview --library NAME [...]   # Start in a library scope
bagheeraview --config-dir PATH [...] # Use another configuration folder
bagheeraview --data-dir PATH [...]   # Use another data folder
```

Paths can also be written with the `file:/` prefix.

* **`--x11`**: Not needed to save layouts on KDE Wayland, which also supports
  them.
* **`--library NAME`** (or `--library=NAME`): Starts in a library scope (see
  [Library](#76-library)). The name is matched exactly or, failing that,
  ignoring case; an empty name is the full library. It only applies to that
  run: the saved active scope does not change unless another one is chosen
  during the session. An unknown name stops with the list of the available
  scopes.
* **`--config-dir PATH`** and **`--data-dir PATH`**: Choose the folder of the
  configuration and the folder of the caches and data (thumbnails, hashes,
  regions, tag information...), so separate setups, for example one with a
  smaller library, can be kept apart. The `BAGHEERA_CONFIG_DIR` and
  `BAGHEERA_DATA_DIR` environment variables do the same; the options set them,
  so the tag alias tools of Bagheera Search follow the same folders. The
  downloaded detection models stay in the default data folder and are shared
  by all the setups.

By default the configuration is kept in
`$XDG_CONFIG_HOME/iserantes/bagheera`
(`~/.config/iserantes/bagheera`) and the data in
`$XDG_DATA_HOME/iserantes/bagheera`
(`~/.local/share/iserantes/bagheera`).
When `XDG_DATA_HOME` points elsewhere, an existing
`~/.local/share/iserantes/bagheera` folder keeps being used until the
`XDG_DATA_HOME` one exists.

All the Bagheera applications share these folders, each one with its own
configuration file. Up to version 1.5 each application had its own folder
(`bagheeraview`, `bagheeragui`...): the first application started moves their
contents to the shared ones. What already exists there is not replaced.

The command line messages are shown in the application language; those of
`--config-dir` and `--data-dir` follow `BAGHEERA_LANG` or the system language,
since they are shown before the configuration is read.

## 10. Troubleshooting

### 10.1. Random crashes after a system update

PySide6 uses private Qt interfaces, so it only works with the exact Qt version
it was built for. Rolling distributions sometimes update Qt before PySide6
(for example, Qt 6.12.1 with PySide6 6.12.0), and Bagheera then crashes at
random with a segmentation fault. Check that both versions are the same:

```bash
python3 -c "import PySide6; from PySide6.QtCore import qVersion; print('PySide6', PySide6.__version__, '- Qt', qVersion())"
```

If they differ, update the system again once the distribution publishes the
matching PySide6 (on openSUSE: `zypper se -s python313-pyside6`).

Installing PySide6 from PyPI (`pip install PySide6`) is not a solution: it
brings its own Qt, which cannot be mixed in one process with the system Qt
used by the Baloo wrapper, so the "Bagheera" search engine fails with an error
such as ``version `Qt_6.12.1_PRIVATE_API' not found``. If you must use it
meanwhile, choose the "Baloo" file search engine in Settings > Scanner. It
runs `baloosearch` in its own process, but does not support the Bagheera
query syntax (`HAVING` clauses, people aliases).
