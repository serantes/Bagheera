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
* **Advanced Filtering**: Filter images by filename, tags (including hierarchical
  tags), and file extension.
* **Baloo Integration**: Leverage Baloo's indexing for quick tag management and
  metadata retrieval.
* **Duplicate Detection**: Find and manage duplicate images using various methods.
* **Customizable Layouts**: Save and restore your window and viewer arrangements.
* **Image Viewer**: A dedicated viewer with navigation, zoom, slideshow, and
  image manipulation tools.
* **Region Detection**: Automatically detects and tags faces and pets. Users can
  also manually add custom regions (e.g., bodies, objects, landmarks) to
  enhance categorization.
* **Person Recognition**: Identifies people in photos using facial-recognition
  embeddings and provides face-tagging tools.
* **Keyboard Shortcuts**: Fully customizable shortcuts for efficient workflow.
* **File System Watcher**: Automatically updates the view when files are added,
  modified, or deleted externally.

## 2. Main Interface Overview

The main window of Bagheera Image Viewer consists of several key areas:

When the application starts directly with an image, it selects the Information
tab and flat view, and sorts images by name in ascending order, regardless of
the saved selection, grouping and sort order.

### 2.1. Search Bar

Located at the top of the window, the search bar allows you to:

* **Enter Search Queries**: Type keywords, tags (e.g., `tags=landscape`), or
  specific Bagheera queries.
* **Enter File Paths**: Directly type a directory path to scan, or a file path to
  open it in the viewer.
* **Browse Button**: Opens a file dialog to select an image to scan.
* **Previous / Next**: Navigate searches, paths and layouts visited in the
  current session. Consecutive repetitions are combined; starting a new
  search after going back discards the forward navigation entries. Navigating
  does not reorder the search bar history.
* **Refresh**: Run the current search or scan again without changing history.

Entering an image or directory path in the search bar, selecting one with
Browse, or passing one as a command-line argument initially selects **Flat**
grouping. You can change the grouping afterwards. Searches and layouts are not
affected by this default.

With the Bagheera search engine, queries support `HAVING` and `SUBQUERY`
clauses, including `AND`, `AND NOT`, `OR`, `OR NOT` and `OR EXCLUSIVE`
between subqueries. For example:
`tags=album HAVING rating=5 SUBQUERY tags=cat OR SUBQUERY tags=dog --type image`.
An empty `SUBQUERY` searches the contents of the selected folders; an empty
`HAVING` is ignored. With subqueries, `--type`, `--year`, `--month` and `--day`
filter only the items found inside those folders. See the [Bagheera Search manual](Bagheera%20Search%20User%20Manual%20(en).md)
for the complete syntax and operator precedence. These clauses require the
Bagheera engine; the external Baloo engine uses its own query syntax.
The view sorts the results itself, so Baloo only sorts them when the search
has `--sort`, `--limit` or `--offset`: with a limit or an offset, its order
chooses which images are shown.

While you write, the search bar suggests what can come next: properties, comparison
operators, `AND`, `OR`, the clauses, file types, date expressions such as
`MODIFIED TODAY` and previous searches. Choose a
suggestion with the arrows and **Enter**, or with the mouse; **Tab** completes the word
with the first one. With none selected, **Enter** searches. **Ctrl+Space** opens the
suggestions and **Esc** closes them. The query of a bookmark has them too when it is
edited. With the Baloo engine, `HAVING`, `SUBQUERY`, the date expressions and the properties that only
Bagheera has (`folder`, `resolution`, `person` and `musician`) are not suggested. The
[Bagheera Search manual](Bagheera%20Search%20User%20Manual%20(en).md#suggestions-while-writing)
explains them.

Some searches cannot be written in the Baloo syntax, but can with the
Bagheera clauses. Type them in the search bar as shown, without extra quotes:

* **Leave out a tag**: Baloo has no `NOT` (it would look for the word "not" in
  `type:Image NOT tags:Work` instead of leaving files out, so Bagheera stops
  the search and shows the error in a window and in the status bar). Use
  `type:Image HAVING tags!=Work`, `type:Image HAVING NOT tags=Work` or
  `SUBQUERY type:Image AND NOT SUBQUERY tags:Work`.
* **An exact tag**: a tag search also finds the longer tags that contain it.
  Baloo keeps the words of the tags (`person`, `julia`, `roberts`), not the
  whole tags, so `tags="Person/Julia"` also finds `Person/Julia Roberts`. Add
  `HAVING tags="Person/Julia"` to keep only that tag.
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
  The search bar is not a shell: type `tags="Iori Io"` as is, without the
  outer quotes a terminal needs (`bagheerasearch tags='"Iori Io"'`). It
  removes the quotes of a whole quoted word, as the shell does: for a phrase
  without a property write `perfect_face`.
* **AND and OR**: Baloo goes from left to right (`a OR b AND c` is
  `(a OR b) AND c`), while `HAVING` gives `AND` precedence. Write parentheses
  when you mix them.

The [Bagheera Search manual](Bagheera%20Search%20User%20Manual%20(en).md#11-baloo-limitations-and-how-to-overcome-them)
explains every limitation of Baloo with more examples.

### 2.2. Thumbnail Grid

The central area displays your images as thumbnails. This view is virtualized,
meaning it can handle thousands of images without performance degradation.

* **Selection**: Click on a thumbnail to select it. Use `Ctrl+Click` for
  multiple selections, and `Shift+Click` for range selection.
* **Double-Click**: Double-clicking a thumbnail opens it in the dedicated Image
  Viewer, optimizing the display for full-size viewing.
* **Directory Navigation**: When `Scan Max Level` in configuration is set to `0`,
  a directory search in Flat mode shows its immediate subdirectories alongside
  the images in the current directory; images inside those subdirectories are
  not scanned.
  The parent-directory item navigates upward; directory items are unaffected by
  image filters and are hidden in grouped view modes. Double-click or Enter
  opens the selected directory in the same search flow. Grouped views retain
  their normal image-scanning behavior; switching between Flat and grouped
  views refreshes the current directory accordingly.
* **RAW Thumbnails**: For supported RAW formats with an embedded JPEG preview,
  Bagheera uses that preview to generate thumbnails before falling back to
  decoding the full RAW image.
* **Context Menu**: Right-clicking on a thumbnail or a group header brings up a
  context menu with various actions (see Section 5).

### 2.3. Status Bar

At the bottom of the window, the status bar provides feedback on application
activity:

* **Status Label**: Displays messages like "Ready", "Loading...", "Done", or
  error messages.
* **Progress Bar**: Shows the progress of ongoing operations like scanning or
  duplicate detection, including AI vector generation and similarity search
  when enabled. Cached vectors are reused without regenerating them.
* **File System Watcher Indicator**: A small icon (e.g., folder-open) indicates
  if the file system watcher is actively monitoring directories.
* **Filtered Count**: Shows how many images are currently visible after applying
  filters.

### 2.4. Bottom Controls

Next to the status bar, you'll find controls for managing the thumbnail view:

* **Cancel Duplicates Button**: (Only visible during duplicate detection) Stops
  the ongoing duplicate detection process.
* **View Mode Dropdown**: Changes how images are grouped in the grid:
  * **Flat**: No grouping, all images displayed in a single list.
  * **Separate by Folder**: Groups images by their parent directory.
  * **Separate by Day/Week/Month/Year**: Groups images by their modification date.
  * **Separate by Rating**: Groups images by their star rating.
* **Sort Dropdown**: Changes the sorting order of images:
  * **Name ↑ / Name ↓**: Sorts alphabetically by filename (ascending/descending).
  * **Date ↑ / Date ↓**: Sorts by modification date (oldest first / newest
    first). In date-grouped views, **Date ↑** orders groups from oldest to
    newest; all other sort choices keep date groups newest-first.
* **Thumbnail Size Slider**: Adjusts the size of the thumbnails in the grid.
* **Size Label**: Displays the current thumbnail size in pixels.

## 3. Sidebar Docks

The main window features a dockable sidebar (initially hidden) that provides
access to various tools and information. You can toggle its visibility via the
main menu or keyboard shortcut.

The sidebar tabs are ordered as follows: **Metadata** (Tags, Information),
**Browse** (Filter, Bookmarks, History), **Layouts**, and **Maps**. Layouts can
be saved and restored on X11 or KDE Wayland, but they are not interchangeable.
The configurable shortcuts for these sub-tabs are Ctrl+Shift+T (Tags), Ctrl+Shift+I
(Information), Ctrl+Shift+F (Filter), Ctrl+Shift+B (Bookmarks), Ctrl+Shift+H
(History), Ctrl+Shift+L (Layouts), and Ctrl+Shift+M (Maps).

### 3.1. Metadata Tab

The Metadata tab contains Tags and Information, in that order.

#### Tags

This tab allows you to view and edit tags associated with the currently
selected images.

![Bagheera Image Viewer - Tags Tab Overview](./BagheeraView%20-%20tags.png)

* **Visual Overview**: The screenshot above shows the **Tags** tab in action under
  the **Metadata** dock panel. In the central grid, multiple images are selected
  across a search (`tags=Travel AND tags=Xapón`). On the right, the hierarchical
  tag tree displays parent tags (e.g., `Travel > Xapón > Kyoto`) with checked
  boxes indicating applied tags. Partially applied tags across multiple selected
  files are shown in *italic text* (e.g., *Fushimi Inari* and *Kynkakuji*).
  Clicking "Apply Changes" at the bottom commits any tag modifications.

* **Tag Tree View**: Displays a hierarchical list of tags.
  * **⭐ USED TAGS**: Shows tags currently applied to the selected images.
  * **📂 ALL TAGS**: Shows available tags from your Baloo index, optionally
    filtered by the visible tag regular expressions of the active library
    scope (see [Library](#77-library)). A hidden parent also hides its
    descendants. Switching scopes updates the tree at once.
* **Search Bar**: Filters the tags displayed in the tree view.
* **Add Tag Button (`+`)**: Opens a dialog to create a new tag. You can use `/`
  to create hierarchical tags (e.g., `Nature/Animals`).
* **Refresh Tags Button**: Reloads the list of available tags from the Baloo
  database.
* **Apply Changes Button**: Saves any changes made to the tags of the selected
  images.
* **Ctrl+Click on Tag**: Forcefully toggles the check state of a tag, allowing
  you to mark it as added or removed even if it's already in that state for
  some files.
* **Tag Context Menu**: Right-click on a tag in the tree view for options:
  * **Search by this tag**: Performs a search for images with this specific tag.
  * **Add AND this tag to search**: Adds the tag to your current search query
    using an `AND` operator.
  * **Add OR this tag to search**: Adds the tag to your current search query
    using an `OR` operator.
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
  * Tag context menu: **Add alias...**, **Mark as real name** (when the tag
    has aliases) and **Convert into alias of...**, which merges the tag into
    another one and keeps its name as an alias. Alias context menu: **Rename
    alias...**, **Delete alias**, **Mark as real name** and **Use as tag
    name...**, which renames the tag to the alias and keeps the old name as an
    alias.
  * Renaming a tag offers **Keep the old name as an alias**. Renaming onto an
    existing tag merges both tags; when both have different information, you
    choose which one to keep or join them.
  * **Edit tag information** shows the aliases, separated by semicolons, and the
    real name above the text. The web and Wikipedia searches can use any of
    the names.
  * When naming a face, typing an alias gives its tag, and the list offers
    *alias → name*. The **Regions** tab and Bagheera Search find tags by their
    aliases too.
  * In searches, the aliases of a tag also apply to its subtags: if
    `Travel/Xapón` has the alias `Nihon`, `tags=Nihon` finds the images tagged
    `Travel/Xapón/Kyoto`. An alias stands for a whole name, not for a level of
    a path: `tags:"Travel/Nihon/Kyoto"` does not find them.

#### Information

This tab displays and allows editing of general information for the selected
images.

* **Rating**: Assign a star rating (0-5 stars) to your images. Click on a star to
  cycle its state (Off -> Full -> Half -> Off).
* **Comment**: Add or edit a user comment for the selected images.
* **Apply Changes Button**: Saves any changes made to the rating or comment. This
  button is hidden if there are no changes.

### 3.2. Browse Tab

The Browse tab contains Filter, Bookmarks, History, and Regions, in that order.

#### Filter

This tab helps you filter the images displayed in the thumbnail grid.

![Bagheera Image Viewer - Filter Tab Overview](./BagheeraView%20-%20filter.png)

* **Visual Overview**: The screenshot above shows the **Filter** tab inside the
  **Browse** dock panel. In the file extension filter panel, `.jpg`, `.nef`, and
  `.nrw` formats are toggleable. In the tag list below, specific tags
  (`Travel/Xapón/Kyoto/Fushimi Inari` and `Travel/Xapón/Kyoto/Kynkakuji`) are
  selected, dynamically updating the thumbnail view to display 324 matching items
  out of 5,767 total images, as shown in the bottom status summary ("5474 items
  hidden, 324 items shown").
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
* **Invert Button**: Inverts the selection of included tags in the list below.
* **Clear Button**: Clears tag selections and restores all file extensions.
* **Filter Stats Label**: Shows how many items are hidden by the current filters.
* **Tags List**: A table listing all unique tags found in your collection.
  * **Tag Column**: Check the box to include images with this tag.
  * **NOT Column**: Check the box to exclude images with this tag. (Checking one
    will uncheck the other in the same row).
  * **Right-click a region tag** (a tag below the root tags of a region type,
    such as `Person/John`) and choose **Show Regions of '...'** to open the
    region thumbnails of that tag.

#### Bookmarks

Save and manage your frequently used search queries.

* **Search Bar**: Filters your list of bookmarked queries.
* **Bookmarks Table**: Lists your saved queries with a comment, the query itself,
  an optional keyboard shortcut, grouping and sort order.
* **Load Button**: Executes the selected bookmarked query.
* **Add Button**: Adds the current search bar content as a new bookmark. You'll
  be prompted for a comment; the current grouping and sort order are saved.
* **Overwrite Button**: Replaces the selected bookmark's query, grouping and
  sort order with the current settings.
* **Edit Button**: Edits the comment, query, grouping and sort order. Set either
  option to **Keep current** to leave that setting unchanged when the bookmark
  is loaded. Existing bookmarks without these options behave the same way.
* **Shortcut Button**: Assigns a global keyboard shortcut to the selected
  bookmarked query.
* **Delete Button**: Removes the selected bookmark.
* **Move Up/Down Buttons**: Reorders your bookmarked queries in the list.

#### History

Keeps a record of your past searches and opened files/directories.

* **History Table**: Lists your browsing history with the query/path and the date
  it was accessed.
* **Double-Click**: Re-executes the selected history entry.
* **Clear All Button**: Clears the entire history.
* **Delete Selected Button**: Removes the selected entry from history.
* **Delete Older Button**: Removes the selected entry and all older entries from
  history.

#### Regions

Shows the regions (faces, pets, bodies, objects and landmarks) stored in the
images of the current folder or search as thumbnails, instead of the image
thumbnails. Only the images that pass the current filters are used.

* **Only in displayed images**: Checked by default, the regions come from the
  images of the current folder or search, as described above. When unchecked,
  the regions of all the images of the library are shown: the images of its
  active scope (see [Library](#77-library)), including hidden files and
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

Layouts can be saved, edited, and restored on X11 or KDE Wayland. On Wayland,
KWin provides the actual frame geometry when saving and KWin scripting applies
it when restoring the main window and image viewers. Coordinates saved under
different display-server or monitor configurations may need manual adjustment.

* **Layouts Table**: Lists your saved layouts with their names and last modified
  dates.
* **Load Button**: Restores the selected layout.
* **Create Button**: Saves the current window arrangement as a new layout. You'll
  be prompted for a name.
* **Save Button**: Overwrites the selected layout with the current window
  arrangement.
* **Rename Button**: Renames the selected layout.
* **Copy Button**: Creates a copy of the selected layout with a new name.
* **Delete Button**: Deletes the selected layout file.

### 3.4. Maps Tab

The Maps tab displays GPS locations for the currently selected images. It
requires QtWebEngine and an internet connection to load the map.

![Bagheera Image Viewer - Maps tab and main interface overview](./BagheeraView%20-%20maps.png)

* **Visual Overview**: The screenshot above demonstrates Bagheera Image Viewer in
  action. At the top, the search bar displays an active filter (`tags=Travel
  tags=Xapón`). The central grid shows images grouped by date (e.g., `2018-08-30`),
  displaying thumbnails complete with star ratings and tag names. On the
  right sidebar, the **Maps** tab is active with "Kinkakuji" entered in the
  search field, highlighting its matching blue location marker on the
  interactive map below. Red markers highlight the selected picture locations.
  The status bar at the bottom reflects the total processed image count and
  filtered items.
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
* **Set / edit location**: Enables map-click assignment of the clicked
  coordinates to all selected images. This action is available when images are
  selected and the required metadata support is installed.
* **Copy location**: Copies a location from a selected image or a temporary
  marker to the selected images. When locations differ, choose which location
  to copy; then choose all selected images or only those without a location.
  Cancel leaves the images unchanged.
* **Clear GPS location**: Removes GPS coordinates from the selected image.

When a temporary marker exists, it can also be used as the source for copying
coordinates, including when only one image is selected. Searching recenters the
map and zooms to approximately a one-kilometre radius only when the current
view is wider; it does not zoom in further when the map is already closer.
Assigning GPS coordinates preserves the current map view.

## 4. Image Viewer

The Image Viewer is a separate window that opens when you double-click a
thumbnail or open a single image file.

### 4.1. Navigation

* **Next/Previous Image**: Use the arrow keys, mouse wheel, or dedicated
  buttons/shortcuts to move through images in the current list.
* **First/Last Image**: Jump to the beginning or end of the image list.

### 4.2. Zooming

* **Zoom In/Out**: Use `+`/`-` keys, mouse wheel (with `Ctrl`), or menu
  options.
* **Reset Zoom**: Resets the image to 100% or fits it to the screen.

### 4.3. Fullscreen Mode

Toggle fullscreen mode to view images without distractions.

### 4.4. Slideshow

* **Start/Stop Slideshow**: Automatically cycles through images at a configurable
  interval.
* **Reverse Slideshow**: Cycles through images in reverse order.
* **Set Interval**: Configure the delay between images in the slideshow.

### 4.5. Filmstrip

A small strip of thumbnails at the bottom, left, top, or right of the viewer,
showing nearby images in the list. When an image is opened directly, the strip
fills with the other images in its directory. Cached thumbnails are loaded and
missing ones are generated in the background, prioritizing those currently visible.

* **Toggle Filmstrip**: Show or hide the filmstrip.
* **Filmstrip Position**: Configure its position in the Settings.

### 4.6. Region Detection

Bagheera can detect and tag specific areas within your images.

* **Detect Faces/Pets**: Automatically identifies these features.
* **Add Face/Pet/Body/Object/Landmark**: Manually define and name an area.
* **Show Faces & other areas**: Toggles the visibility of bounding boxes around
  detected regions.
* **Rename Region**: Rename an existing detected region.
* **Delete Region**: Remove a detected region.
* **Show All Regions of '...'**: Opens the region thumbnails of the region's
  tag in the main window (see [Regions](#regions)).
* **Zoom to Highlighted Region** (Shift+Z): When the viewer was opened from the
  region thumbnails, zooms and centers the view on the highlighted region.

### 4.7. Image Manipulation

* **Rotate Right/Left**: Rotates the displayed image by 90 degrees clockwise or
  counter-clockwise without modifying the image file.
* **Flip Horizontal/Vertical**: Flips the image along its horizontal or vertical
  axis.
* **Crop Mode**: Enter cropping mode to select a region of the image. Use Shift +
  mouse to maintain selection aspect ratio.
* **Save Cropped Image**: Saves the selected cropped region as a new image.
* **Find similar images**: In the selection's context menu, searches using only
  the selected region. Its search vector is calculated each time and is not saved.

### 4.8. File Operations

* **Rename**: Renames the currently viewed image.
* **Move to Trash**: Moves the image to the system trash.
* **Delete Permanently**: Deletes the image permanently (bypassing trash).
* **Copy Image to Clipboard**: Copies the image data to the clipboard.
* **Copy File Path**: Copies the full path of the image to the clipboard.
* **Open with other application**: Opens a submenu to choose an external
  application to open the image.

### 4.9. Properties Dialog

Opens a dialog displaying detailed information about the image, including
general file properties, metadata, and EXIF data. You can also add/edit
extended attributes here.

On the **General** tab, if the file modification time differs from the EXIF
capture time, you can adjust the date and time and select **Assign exiv date**
to apply it to the file.

## 5. Context Menus

### 5.1. Thumbnail Grid Context Menu (Right-click on a thumbnail)

* **View**: Opens the selected image in the Image Viewer.
* **Selection Submenu**:
  * **Select All**: Selects all visible thumbnails.
  * **Select None**: Clears the current selection.
  * **Invert Selection**: Inverts the current selection.
* **Open Submenu**:
  * **Open in Fullscreen Viewer**: Opens the image in the viewer in fullscreen.
  * **Open with other application...**: Provides a list of applications
    associated with the image's MIME type.
* **Open and search location**: Scans the directory containing the image and
  applies it as the current search.
* **Open location with Dolphin**: Opens the image's directory in the file
  manager.
* **Reverse Image Search**: Sends the selected image straight to all
  available engines or to Bing, Google, TinEye, or Yandex, and opens their
  results in the browser. No intermediate image host is used. Google Lens
  receives the image from the browser itself, through a small local page.
  This option is available in both the thumbnail and image viewer context
  menus.
* **Rename...**: Renames the selected image.
* **Move to...**: Moves the selected image to a new location.
* **Copy to...**: Copies the selected image to a new location.
* **Rotate Submenu**:
  * **Left**: Rotates the image file 90 degrees counter-clockwise.
  * **Right**: Rotates the image file 90 degrees clockwise.
* **Move to Trash**: Moves the image to the system trash.
* **Delete**: Deletes the image permanently.
* **Clipboard Submenu**:
  * **Copy Image to Clipboard**: Copies the image data.
  * **Copy File Path**: Copies the full path of the image.
  * **Copy Directory Path**: Copies the path of the image's directory.
* **Regenerate Thumbnail**: Forces the regeneration of the thumbnail for the
  selected image.
* **Properties**: Opens the Properties dialog for the selected image.

### 5.2. Group Header Context Menu (Right-click on a group header)

* **Collapse/Expand Group**: Toggles the visibility of images within that group.
* **Select All**: Selects all images in the group without changing the selection
  in other groups.
* **Select None**: Deselects images in the group without changing the selection
  in other groups.
* **Invert Selection**: Inverts the selection of images in the group without
  changing the selection in other groups.

## 6. Main Menu Options

The main menu is accessed via the application menu button (usually a  three
points icon or similar) in the top bar.

### 6.1. Cache Management

* **Clear cache (X items, Y MB, Z MB on disk)**: Clears the entire in-memory and
  on-disk thumbnail cache. This action is irreversible.
* **Cache maintenance**: Removes cache entries for files that no longer exist,
  along with outdated metadata and directory entries. It runs in the
  background, with its progress in the status bar. The entries of files in
  folders that are not available, such as a disconnected drive, are kept.

### 6.2. Duplicate Detection

(Requires `imagehash` library to be installed)

* **Detect in current search**: Finds duplicate images only among the images
  currently displayed in the thumbnail grid.
* **Force full analysis**: Forces a complete re-analysis of hashes for the
  current search, even if cached data exists.
* **Detect all**: Scans the images of the library (its active scope, see
  [Library](#77-library)) for duplicates.
* **Force full all analysis**: Forces a complete re-analysis of hashes for all
  the images of the library.
* **Review ignored**: Opens a dialog to review and manage previously ignored
  duplicate pairs.
* **Hashes maintenance**: Removes stale hash entries from the duplicate database
  and rebuilds the internal index (BK-Tree) used for duplicate detection. It
  runs in the background, with its progress in the status bar. The entries of
  files in folders that are not available, such as a disconnected drive, are
  kept.
* **Clear hashes (X items, Y MB on disk)**: Deletes the entire duplicate hash
  database. This action is irreversible.

### 6.2.1. Duplicate Manager dialog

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

Overlay navigation:

* **Mouse wheel / drag**: moves both layers together.
* **Shift + wheel / drag**: only the top layer.
* **Ctrl + wheel / drag**: only the bottom layer.
* **Double click**: toggles between fit-to-window and 1:1 (real pixels).
* **Z**: resets the view (+ re-centers the splitter or sets the opacity to 50 %
  in the corresponding sub-mode); S swaps the layers.

Bottom action bar (always visible):

* **Trash Left / Trash Right** (U / I): sends the image of the pane to trash.
* **Overwrite** (W): renames the selected image to the name of the other one,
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
    Section 7.6).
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
  * **Remove from ignored** (Review ignored mode): the pair is ignored again.

  Shift + click on Keep Both also undoes the last action. The window stays
  open when the last pair is resolved, so that action can be undone too.
* In **Review ignored** mode, the Skip button becomes **Remove from ignored**.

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

* **Scan for persons & pets**: Opens the batch detection dialog, which detects
  face and pet regions in several images at once: those displayed or, with
  **Search only in displayed images** unchecked, those of the library (its
  active scope).
* **Person recognition maintenance**: Checks the reference faces of person
  recognition (the named faces used to recognize people) and offers to delete
  the ones whose image no longer exists, for example because it was deleted or
  moved with another program. Faces of images in folders that are not
  available, such as a disconnected drive, are reported apart and kept unless
  you choose to delete them too. The check runs in the background and nothing
  is deleted without confirmation. Renaming, moving or deleting images from
  Bagheera keeps their reference faces up to date on its own.

### 6.4. Library Scope

Chooses the active library scope (see [Library](#77-library)): **Full
library** or one of the named scopes. The change applies at once, without
restarting: duplicate detection, region scans, the region browser and
similar image searches use the new scope, and the tag editor shows its
visible tags. Work already running keeps the library it started with.
**Edit Library Scopes...** opens the Settings on the Library tab.

### 6.5. Settings

Opens the Settings dialog (see Section 7).

### 6.6. Language

Allows you to change the application's display language. A restart is required
for changes to take full effect.

### 6.7. About

Displays information about the Bagheera Image Viewer, including its version and
author.

## 7. Settings

The Settings dialog (accessible via the main menu) allows you to customize
various aspects of Bagheera's behavior.

### 7.1. Scanner

* **Scan Max Level**: Maximum directory depth to scan recursively.
* **Scan Batch Size**: Number of images to load in each batch during scanning.
* The scan adds placeholders for all discovered images before generating their
  thumbnails. Visible thumbnails take priority, and generation continues in
  the background when they are ready.
* **Generation Threads**: Maximum number of simultaneous threads to generate
  thumbnails.
* **Scan hidden directories / files**: Include directories or files whose names
  begin with a dot when enabled.
* **File search engine**: Engine to use for finding files. 'Bagheera' uses the
  BagheeraSearch library. 'Baloo' uses the 'baloosearch' command.

### 7.2. Tags

Configures the quick tags (the recently used tags). The visible tags of the
**ALL TAGS** tree are set for each library scope in the
[Library](#77-library) tab.

### 7.3. Regions

Configure settings related to face, pet, body, object, and landmark detection.

* **[Region Name] tags**: Default tags to apply for detected regions (e.g.,
  `Person` for faces).
* **[Region Name] Detection Engine**: Library used for detection (e.g.,
  MediaPipe for faces).
* **[Region Name] box color**: Color of the bounding box drawn around detected
  regions.
* **Max [Region Name] history**: Maximum number of recently used names to
  remember for autocompletion.
* **Use last name by default**: Automatically fill the assignment window with the
  last used name.
* **Reset to 'Face' after selection**: Automatically switch back to 'Face' mode
  after adding a different region type (Pet, Body, etc.).
* **Region thumbnail margin**: Space added around each region in the thumbnails
  of the Regions tab, as a percentage of the region size (0% by default).
  Changing it creates the region thumbnails again.
* **Download Model**: Button to download required models for MediaPipe detection.

### 7.4. Thumbnails

* **Thumbs refresh interval (ms)**: Delay before refreshing thumbnails after
  resizing.
* **Thumbnails background color**: Background color of the thumbnail grid view.
* **Thumbnails filename color**: Font color for filenames in thumbnails.
* **Thumbnails tags color**: Font color for tags in thumbnails.
* **Thumbnails rating color**: Color for rating stars in thumbnails.
* **Thumbnails filename font size**: Font size for filenames in thumbnails.
* **Thumbnails tags font size**: Font size for tags in thumbnails.
* **Filename lines**: Number of lines for the filename text under the thumbnail.
* **Tag lines**: Number of lines for the tags text under the thumbnail.
* **Tooltip background color**: Background color for tooltips on thumbnails.
* **Tooltip text color**: Text color for tooltips on thumbnails.
* **Show filename/rating/tags**: Toggle visibility of these elements under
  thumbnails.

### 7.5. Image Viewer

* **Viewer mouse wheel speed**: Adjusts how fast scrolling the mouse wheel
  changes images in the viewer.
* **Auto resize window on zoom**: Automatically resize the window when zooming or
  changing images, fitting to the content.
* **Filmstrip Position**: Sets the default position of the filmstrip in new
  viewer windows (Bottom, Left, Top, Right).

### 7.6. Duplicates

* **Method**: Choose **Histogram + Hashing** or **ResNet (AI Based)**. ResNet is
  disabled unless its required libraries are installed.
* **Similarity Threshold**: Set the perceptual-hash similarity threshold
  (50-100%). Higher values require images to be more similar to be considered
  duplicates.
* **Use AI similarity (FAISS/MediaPipe) for duplicate detection**: Enables the
  optional AI-based comparison when its required libraries are available.
* **AI similarity threshold**: Set the AI similarity threshold (70-100%),
  independently of the hash threshold.
* **Confirm before deleting duplicates**: Show a confirmation dialog before
  moving a duplicate image to the trash.
* **Deduce ignored pairs**: When A-B and B-C are kept, also ignore A-C unless it
  is more similar than them or an exact duplicate (enabled by default).
* **Delete button sends to trash by default**: If checked, pressing the Delete
  key will move files to the trash. If unchecked, it will permanently delete
  them.

The folders used by **Detect all** are those of the library (see
[Library](#77-library)).

### 7.7. Library

The library is the set of folders used by duplicate detection ('Detect all'),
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

## 8. Keyboard Shortcuts

Bagheera Image Viewer provides extensive keyboard shortcuts for efficient
navigation and operation. You can view and customize these shortcuts via the
main menu: `Menu Button > Configure Keyboard Shortcuts...`.

The shortcuts are categorized into "Global" (affecting the main window) and
"Viewer" (affecting the image viewer).

### 8.1. Customizing Shortcuts

In the "Keyboard Shortcuts" dialog:

1. Double-click on an action's shortcut to edit it.
2. Press the desired key combination.
3. If a conflict is detected, you will be warned and can choose to override
    the existing shortcut.

## 9. Command Line Usage

You can launch Bagheera Image Viewer with specific arguments:

```bash
bagheeraview [file:/path_to_file | file:/directory | search:/query]
bagheeraview --x11 [file:/path_to_file | file:/directory | search:/query] # Force X11 platform (for layouts)
bagheeraview --resolution 1920x1080 [file:/path_to_file | file:/directory | search:/query] # Force window resolution
bagheeraview --library NAME [...]   # Start in a library scope
bagheeraview --config-dir PATH [...] # Use another configuration folder
bagheeraview --data-dir PATH [...]   # Use another data folder
```

* **`--library NAME`** (or `--library=NAME`): Starts in a library scope (see
  [Library](#77-library)). The name is matched exactly or, failing that,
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

By default the configuration is kept in `$XDG_CONFIG_HOME/iserantes/bagheeraview`
(`~/.config/iserantes/bagheeraview`) and the data in
`$XDG_DATA_HOME/iserantes/bagheeraview` (`~/.local/share/iserantes/bagheeraview`).
When `XDG_DATA_HOME` points elsewhere, an existing
`~/.local/share/iserantes/bagheeraview` folder keeps being used until the
`XDG_DATA_HOME` one exists.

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
