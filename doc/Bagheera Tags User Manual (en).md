# Bagheera Tags User Manual

## 1. Introduction

**Bagheera Tags** edits the tags of one or more files. It is the tag editor of
Bagheera Image Viewer (the **Tags** tab of its **Metadata** panel) as an
application of its own: you open it on a few files, from Dolphin or from the
command line, change their tags and close it, without opening the viewer.

The tags are written to the files themselves, in the `user.xdg.tags` extended
attribute. It is the same attribute that Dolphin, Baloo and Bagheera Image
Viewer use, so a tag added here is seen by all of them, and **Bagheera
Search** finds it once **Baloo** has indexed the change.

The window has two tabs:

* **Tags**: the tag tree, with the tags of the checked files.
* **Files**: the list of files, each one with a check box. The **Tags** tab
  works on the checked files only.

Nothing is written until you press **Apply** or **OK**.

---

## 2. Starting Bagheera Tags

### 2.1. From Dolphin

Select one or more files in Dolphin, open the context menu and choose **Edit
Tags with Bagheera**. The entry is at the top of the menu, not inside the
**Actions** submenu.

The entry comes with the suite when it is installed as a package. For an
installation in a virtual environment, copy the service menu and make it
executable (KIO only runs executable service menus outside the system
folders), and make sure that `bagheeratags` is in the `PATH`:

```bash
install -Dm755 data/servicemenus/bagheeratags.desktop \
    ~/.local/share/kio/servicemenus/bagheeratags.desktop
```

### 2.2. From the command line

```bash
bagheeratags [--config-dir DIR] [--data-dir DIR] [FILE ...]
```

* `FILE`: the files whose tags are edited, as paths (relative, absolute or
  with `~`) or `file://` URLs. A file given twice is listed once.
* `--config-dir DIR`: the configuration folder of Bagheera, when Bagheera
  Image Viewer uses another one (its own `--config-dir` option).
* `--data-dir DIR`: the data folder of Bagheera, where the tag information
  and the aliases are kept, when Bagheera Image Viewer uses another one.
* `--version`: shows the version and exits.

**Examples:**

```bash
# The photos of a folder.
bagheeratags ~/Pictures/2026/*.jpg

# Two files, one of them as a URL.
bagheeratags photo1.jpg "file:///home/user/Pictures/photo%202.jpg"
```

Files that do not exist are not added: they are printed on the terminal and
listed in the **Files Not Found** dialog. Started without files, the window
opens empty and you can add them with **Add Files…** (see
[Files Tab](#4-files-tab)).

With many files on a slow disk, the window does not wait for all of them: it
first shows the tags that the **Baloo** index has for each file, and corrects
them while the files are read. The busy cursor shows that this is still going
on. You can already work: the changes are always made to the tags that each
file has when they are applied.

The **…** button, at the right of the tabs, opens **Bagheera Tags Handbook**
(**F1**), this manual in the language of the application, and **About Bagheera
Tags**, which shows its version. The sections of the manual are in a tree at the
left, and the field at the top searches its text, even if you type it without
accents: **Enter** or **F3** goes to the next match and **Shift+F3** to the
previous one.

---

## 3. Tags Tab

![Bagheera Tags - Tags tab](./BagheeraTags%20-%20tags%20(en).png)

In the screenshot, five of the seven files of the list are checked. All of
them are tagged `Travel/Portugal/…`, but only some are tagged `Lisbon`,
`Sintra`, `Architecture`, `Family`, `Food` or `Sunset`, so those are shown
in *italic*. `Friends` has just been checked: it is shown in blue because it
has not been written yet, and **Apply** or **OK** will add it to the five
files.

### 3.1. The Tag Tree

The tree shows each tag as a path of levels: `Travel/Portugal/Lisbon` is shown
as **Travel** > **Portugal** > **Lisbon**. It has two branches:

* **⭐ USED TAGS**: the tags of the checked files.
* **📂 ALL TAGS**: every tag in your **Baloo** index, plus the tags of the
  checked files. It can be limited with the visible tag regular expressions
  of the active library scope of Bagheera Image Viewer.

The check box of a tag says whether the checked files have it, and its font
says more:

* **Normal font, checked**: every checked file has the tag.
* ***Italic* font, checked**: only some of the checked files have it.
* **Blue text**: the tag has been changed and the change has not been written
  yet.
* **Underlined text**: the tag has information (see
  [Tag Information](#35-tag-information)).

### 3.2. Changing the Tags

* **Click a tag that is not checked** to add it to all the checked files.
* **Click a checked tag** to remove it from all the checked files, also when
  only some of them have it.
* **Click it again** to undo the change: the tag goes back to how it was, and
  it is no longer blue.
* **Ctrl+click** forces a change. Use it to add a tag in *italic* to every
  checked file: a normal click would only remove it.

A change in one branch is shown in the other one too.

### 3.3. Search Bar and Buttons

* **Search tags...**: shows only the tags that contain the text. It ignores
  case, accents (*Kono* finds *Kōno*) and katakana versus hiragana, and finds
  tags by their aliases too.
* **`+` (Create a new tag)**: asks for the name of a new tag and checks it
  for all the checked files. Use `/` to create a tag inside another one, for
  example `Nature/Beach`; when a tag is highlighted in the tree, its path is
  already written, so you only type the new level. A tag cannot contain a
  comma.
* **Refresh (Refresh available tags from Baloo database)**: reads again the
  tags of the **Baloo** index. The changes not applied yet are kept.

### 3.4. Context Menu of a Tag

Right-click a tag to open its context menu:

* **Rename tag in all files**: renames the tag in every file of the **Baloo**
  index that has it, not only in the files of the list.
* **Rename tag in selected files only**: renames it only in the checked files.
* **Add alias...**: gives the tag another name (see
  [Aliases](#36-aliases)).
* **Mark as real name**: shown when the tag has aliases; marks its own name as
  the real one.
* **Convert into alias of...**: merges the tag into another one and keeps its
  name as an alias of that tag.
* **Edit tag information**: opens the tag information editor.
* **Show in Bagheera Manager**: opens Bagheera Manager at the person linked to
  the tag or, if there is none, at the tag.

The **Rename Tag** dialog shows how many files have the tag and offers **Keep
the old name as an alias**. Renaming onto a tag that already exists merges
both tags; when both have different information, you choose which one to keep
or join them. A rename is written as soon as you accept the dialog, without
**Apply**, and the tags of the list are read again; the other changes not
applied yet are kept. If the tag cannot be renamed in some file, a warning
lists it. When the files with the tag cannot be searched, for example because
the **Baloo** index cannot be read, the dialog says so and the tag cannot be
renamed. The searches saved in the bookmarks, the history and the layouts of
Bagheera Image Viewer, and those that Bagheera Search remembers, get the new name
too.

The actions of the viewer that need its window (searching by a tag, grouping
by a tag and the quick tags) are not offered in Bagheera Tags.

### 3.5. Tag Information

A tag can have a text: a description, a biography, links… It is kept by
Bagheera, not written to the files, and it is the same information that
Bagheera Image Viewer shows and edits.

Open it with **Edit tag information** in the context menu, or double-click a
tag that already has information (its name is underlined).

Its **Wikipedia** button copies the summary of an article, and the arrow of the
button opens a list with your plugins, programs of your own that look for the
name in other places. The
[Bagheera Image Viewer manual](Bagheera%20Image%20Viewer%20User%20Manual%20(en).md#plugins-of-the-tag-information)
explains how to make them.

### 3.6. Aliases

Any tag can have other names: a nickname, a former name, a name in another
script, synonyms… They are aliases of the tag. Bagheera keeps them; they are
not written to the files.

* They are shown under their tag, after **↪** and in a dimmed italic font.
  **★** marks the name chosen as the real name. Checking an alias checks its
  tag.
* The context menu of an alias offers **Rename alias...**, **Delete alias**,
  **Mark as real name**, **Use as tag name...** (renames the tag to the alias
  and keeps the old name as an alias) and **Edit tag information**.
* Bagheera Search and Bagheera Image Viewer find a tag by any of its aliases.
* When the tag is linked to a person in Bagheera Manager, both have the same
  aliases: those you add or delete here change in the person too.

The aliases and the tag information are shared with Bagheera Image Viewer:
both applications read them from the same data folder.

---

## 4. Files Tab

![Bagheera Tags - Files tab](./BagheeraTags%20-%20files%20(en).png)

The tab title shows the number of checked files and the number of files in
the list: **Files (5/7)** in the screenshot.

The list is always sorted by path. Its columns are the check box, the path of
the file and its tags, as they are in the file. Long paths and tag lists are
shortened in the middle; hover over them to read them whole, or widen the
**Tags** column.

### 4.1. Checking Files

All the files are checked when they are added. The **Tags** tab shows and
changes the tags of the checked files only, and follows the checks as soon as
they change.

* **Check box**: checks or unchecks a file.
* **Double-click a row**: does the same.
* **Space**: checks or unchecks the highlighted rows. Click, Shift+click and
  Ctrl+click highlight several rows.
* **Select All**, **Select None** and **Invert Selection** (the buttons on
  the left) check all the files, none of them, or the unchecked ones only.

**Changes not applied are kept** when the checked files change, and apply to
the files checked at that moment. For example, check `Friends` with the
photos of the first day checked, then also check the photos of the second
day: **Apply** adds `Friends` to all of them.

### 4.2. Adding and Removing Files

* **Add Files…** (the `+` button on the right): opens a dialog to choose one
  or more files. It opens the folder of the last files added. Files already in
  the list are not added again.
* **Drag and drop**: files dragged from Dolphin or another application and
  dropped on the list are added to it, checked. Files already in the list are
  not added again and keep their check as it was. Folders are ignored.
* **Remove** (the button on the right, or the **Delete** key): takes the
  highlighted files out of the list. It does not delete them or change their
  tags.

---

## 5. Applying the Changes

The buttons at the bottom of the window act on the checked files:

* **Apply**: writes the changes to the checked files and leaves the window
  open. The **Tags** column of the **Files** tab shows the new tags.
* **OK**: writes the changes and closes the window.
* **Cancel**, **Escape** or closing the window: closes it without writing the
  changes not applied yet. There is no confirmation.

**Apply** is disabled when no file is checked, and **OK** warns you if there
are changes to apply. The text on the left says how many files are checked:
*5 of 7 files selected*.

Only the tags that were changed are written: a file keeps the tags you did
not touch, also those that the other files do not have.

When a file cannot be written (it is read-only, or its file system does not
support extended attributes), a warning lists it and the window stays open,
so you can try again.

---

## 6. Settings

Bagheera Tags has no settings of its own:

* **Language**: the language chosen in Bagheera Image Viewer, or the language
  of the system. The `BAGHEERA_LANG` environment variable chooses another one
  (`en`, `es` or `gl`).
* **Tags of ALL TAGS**: the visible tag regular expressions of the active
  library scope of Bagheera Image Viewer.
* **Window**: its size and position, and the folder of **Add Files…**, are
  kept in `~/.config/iserantes/bagheera/bagheeratagsrc`, or in
  `bagheeratagsrc` in the folder of `--config-dir` when it is given.

---

## 7. Keyboard Shortcuts

| Key | Where | Action |
| --- | --- | --- |
| F1 | Anywhere | Opens this manual. |
| Escape | Anywhere | Closes the window without writing the changes not applied. |
| Ctrl+click | Tag tree | Forces the change of a tag. |
| Double-click | Tag tree | Opens the information of a tag that has information. |
| Space | Files tab | Checks or unchecks the highlighted files. |
| Delete | Files tab | Takes the highlighted files out of the list. |
| Double-click | Files tab | Checks or unchecks a file. |

---

## 8. Troubleshooting

### Dolphin does not show *Edit Tags with Bagheera*

Check that the service menu is installed (see [From Dolphin](#21-from-dolphin)),
that it is executable when it is outside the system folders, and that the
`bagheeratags` command works in a terminal. Restart Dolphin after installing
it.

### ALL TAGS is empty or does not have a tag

**ALL TAGS** shows the tags of the **Baloo** index. Check that **Baloo** is
enabled and has finished indexing (`balooctl6 status`), then press the
refresh button. The tags of the checked files are always in **USED TAGS**,
indexed or not.

### The tags are not saved

The file must be writable and its file system must support extended
attributes. Most Linux file systems do; FAT and exFAT drives, and some network
shares, do not.
