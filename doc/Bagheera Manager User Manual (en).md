# Bagheera Manager User Manual

## 1. Introduction

**Bagheera Manager** shows the people, groups and albums that appear in the
metadata of your files (the authors of the books, the composers of the
music…), and your tags. With it you can:

* See who appears in your files, in how many, and which files they are.
* Join the spellings of one person, such as *H. G. Wells* and *Wells, H. G.*
* Give a name other names (aliases), a kind, an information card and links.
* Link a person to their tag, so that their books and their photos are found
  together.

**Bagheera Search** uses what you do here: `author:"Julio Verne"` finds the
books of *Jules Verne* once the first name is an alias of the second.

**Your files are not modified.** Aliases, links and cards are kept by Bagheera.
The only exception is renaming a tag, which writes the new tag to the files.

The names come from the **Baloo** index, so a file appears only when **Baloo**
has indexed it and it has metadata.

---

## 2. Starting Bagheera Manager

Open **Bagheera Manager** from the application menu, or from the command line:

```bash
bagheeramanager [--config-dir DIR] [--data-dir DIR] [--no-read] [--tag TAG]
```

* `--config-dir DIR`: the configuration folder of Bagheera, when Bagheera
  Image Viewer uses another one (its own `--config-dir` option).
* `--data-dir DIR`: the data folder of Bagheera, where the names, the aliases
  and the cards are kept, when Bagheera Image Viewer uses another one.
* `--no-read`: does not read the names of the files at start.
* `--tag TAG`: shows the person linked to this tag or, if there is none, the
  tag. The menu of a tag in Bagheera Image Viewer and Bagheera Tags uses it.
* `--version`: shows the version and exits.

While it starts, a splash screen shows what is being done, and stays until the
window is shown with all its data. The first time, the names are read from the
whole index, which can take several seconds in a large library. The result is
kept, and the next starts read the index again only if it has changed. To read
it at any moment, press **F5** or choose **File > Read the Names of the Files
Again**; the window can be used meanwhile.

**Help > Bagheera Manager Handbook** (**F1**) opens this manual in the language
of the application, and **Help > About Bagheera Manager** shows its version. The
sections of the manual are in a tree at the left, and the field at the top
searches its text, even if you type it without accents: **Enter** or **F3** goes
to the next match and **Shift+F3** to the previous one.

---

## 3. The Window

![Bagheera Manager - Persons tab](BagheeraManager%20-%20persons%20(en).png)

On the left, the names, in five tabs. On the right, what is known about the
selected name: its **Information** and its **Files**.

In the screenshot, *Jules Verne* is the author of 34 files, and 4 more have
the tag `People/Writers/Jules Verne`, which is linked to him: 38 in total.

### 3.1. The Tabs

| Tab | What it lists | Columns |
| --- | --- | --- |
| **Persons** | Everyone, whatever they do, with their linked tags | As author, As musician, Tagged, Total files |
| **Authors** | The authors | One for each kind of file (audio, documents, videos…), Files |
| **Musicians** | Artists, composers, lyricists, conductors… | One for each property found, Files |
| **Albums** | The albums | Album artist, Year, Tracks |
| **Tags** | The tag tree (see [Tags Tab](#8-tags-tab)) | |

* A person is the same one in every tab: an alias added in **Authors** is also
  used in **Musicians** and **Persons**.
* In **Total files**, a file is counted once, even if the person is its author
  and it also has their tag.
* Two albums with the same title and different artists are two albums. Without
  an artist, the folder of the files tells them apart, and its name is shown
  dimmed instead of the artist.
* Click a column title to sort by it. Right-click the titles to show or hide
  columns.

### 3.2. The Names Below a Name

Expand a name to see its other names:

* **↪ in a dimmed italic font**: an alias, or a name taken from Wikidata.
* **Normal font, with a number**: another spelling found in the files.
* **A path such as `People/Writers/Jules Verne`**: a linked tag.

**★** marks the real name. An underlined name has an information card.
**💡** marks a name that may be the same as another one (see
[Joining Names](#5-joining-names)).

### 3.3. Finding a Name

* **Filter…** shows the names that contain the text. It looks in all the names
  of each person, and ignores case and accents.
* **The list of kinds**, in **Persons**, chooses what is shown. At start it is
  **All**. **Persons and untyped** leaves out the groups and organizations, and
  **Person tags linked to nobody** shows tags instead of names (see
  [Persons and Tags](#7-persons-and-tags)).
* **💡** shows only the names that may be the same as another one.

---

## 4. Information and Files

### 4.1. Information Tab

It starts with a summary: the name, the real name if it is another one, the
kind, where it appears, its linked tags and its links to Wikipedia, Wikidata
and other sites. Below it:

* **Aliases**: the other names, separated by semicolons.
* **Real name**: which of the names is the real one.
* **The card**: a free text in Markdown, with whatever you want to write.

The buttons at the top are those of the tag information in Bagheera Image
Viewer:

* **New**: empties the card, or starts it from a template.
* **Save** (Ctrl+S): saves the card, the aliases and the real name. Its menu
  saves the text as a template.
* **Delete**: deletes the card. Its menu deletes templates.
* **Find**: uses the card of a tag that already has one.
* **Edit** (the pencil): changes between reading the card and writing it.
* **Web Search**: searches the web for the name; its menu chooses the search
  engine and which of the names to search for.
* **Wikipedia**: searches Wikipedia and copies the summary of an article to
  the card. Its arrow opens a list with your plugins, programs of your own that
  look for the name in other places: the
  [Bagheera Image Viewer manual](Bagheera%20Image%20Viewer%20User%20Manual%20(en).md#plugins-of-the-tag-information)
  explains how to make them.

If you select another name or change the names without saving, Bagheera Manager
asks what to do with the changes to the card.

### 4.2. Files Tab

![Bagheera Manager - Files tab](BagheeraManager%20-%20files%20(en).png)

It lists the files of the selected name **in the tab on the left**. In the
screenshot, **Musicians** shows the 27 files composed by *Richard Wagner*. The
book he wrote is in **Authors**, and **Persons** shows all of them.

* The search starts when you open this tab. The line at the top is the query,
  which you can copy to use it in Bagheera Search.
* **Open in Bagheera Search** opens the same search in Bagheera Search GUI,
  where you can add more conditions. The arrow of the button also has **Open in
  Bagheera View**, which opens it in Bagheera Image Viewer: only the images are
  shown.
* Double-click a file to open it.
* The context menu has **Open**, **Open Containing Folder**, **Baloo
  Information…** (what the index knows about the file, with a button to index
  it again) and **Copy Path**.
* It lists 5000 files at most; the title of the tab is then **Files (5000+)**.
  **Open** opens the first 20 files selected.

Select several names, with Ctrl or Shift, to list the files of any of them. With
more than 200 names, the search starts when you press **Search Their Files**.

---

## 5. Joining Names

The files come from many places, and the same person may be written in several
ways. Names that only differ in case, accents or letters such as *ł* and *l*
are already one. The others are joined by you.

![Bagheera Manager - Names that may be the same](BagheeraManager%20-%20suggestions%20(en).png)

1. Press **💡** to see only the names that may be the same as another one:
   inverted (*Wells, H. G.*), or with and without initials. Hover over a name
   to see which one it resembles.
2. Select the names with Ctrl+click.
3. Press **Join as the Same Entity…**, on the right or in the context menu.
4. Choose the name to keep. The others become its aliases.

![Bagheera Manager - Choosing the name](BagheeraManager%20-%20join%20(en).png)

The suggestions are only suggestions: nothing is joined without you. You can
also join names that are not suggested, for example a pseudonym.

To join a single name into another one, use **Is Alias of…** in its context
menu and choose the other one from the list.

Albums cannot be joined.

---

## 6. Other Actions on a Name

Right-click a name:

* **Add Alias…**: adds another name.
* **Kind**: person, group, organization or no kind. The list of kinds of
  **Persons** filters by it.
* **Link Tag…** and **Unlink Tag**: see [Persons and Tags](#7-persons-and-tags).
* **Split Credits…**: see below.
* **Identify in Wikidata…**: see below.
* **Forget Aliases and Links…**: deletes everything Bagheera keeps about the
  name, after asking. The names found in the files appear separately again.
  The linked tags keep their aliases, except those taken from Wikidata.

In the menu of an alias or a spelling, below a name, there are also:

* **Use as Name**: it becomes the main name, and the previous one an alias.
* **Mark as Real Name**: marks it with **★**.
* **Remove Alias**: only for the aliases you added.

These changes are saved at once, and can be undone with **Ctrl+Z** (see
[Undoing, Exporting and Importing](#9-undoing-exporting-and-importing)).

### 6.1. Splitting Credits

A single value may credit several people. Bagheera Manager splits them by
itself in the usual cases:

* **Authors**: by ` & ` and `;`. *Jacob Grimm & Wilhelm Grimm* are two people.
* **Musicians**: by `;`, *feat.*, *ft.* and *featuring*. The ` & ` is not split,
  because it is usually part of the name of a group.

When the result is wrong, use **Split Credits…**: choose the value, write the
names separated by semicolons and accept. **Ignore** makes the value credit
nobody, as *Various artists* already does, and **Default** goes back to the
automatic split. The files keep the value as it is.

The files of the value are added to the names it is split into; those that did
not exist appear in the lists. The original name, when no file uses it any more,
disappears, even if you had given it a kind. If it has aliases, tags, a card or
Wikidata data it is kept, without files, and the status bar says so.

Forgetting one of those names does not undo the split. To undo it later, open
**Split Credits…** from any of them, choose the value and press **Default**.

The ignored values are in no list: **Edit > Ignored Values…** shows them, also
the ones ignored automatically, to change how they are split.

### 6.2. Identifying a Name in Wikidata

![Bagheera Manager - Identify in Wikidata](BagheeraManager%20-%20wikidata%20(en).png)

**Identify in Wikidata…** searches for the name in
[Wikidata](https://www.wikidata.org) and shows what it finds. Choose the right
one, with the help of its description or of **Open in Browser**, and accept.
Bagheera adds to the name:

* Its other names, which Bagheera Search also uses. They are also aliases of its
  linked tags.
* Its kind, if it had none, and a short description.
* Its links: Wikipedia, Wikidata and other sites.

Your aliases and your card are not changed.

**Privacy:** this needs an Internet connection. The name is sent to Wikidata
as soon as the dialog opens, and then the item you choose. Nothing about your
files is sent.

### 6.3. Checking the Names

Aliases, splits and the names from Wikidata can contradict each other, and then
files are credited to the wrong name, or to two. Bagheera Manager checks them
after every change. When it finds something, a button such as **3 problems**
appears in the status bar; it opens the same list as **Edit > Check Names…**.

The most serious problems come first. Some of them:

* **Same name in several entities**: two people have the same alias, or Wikidata
  gave one of them a name of the other. The files are counted for both.
* **Identified as the same Wikidata item**: they are the same one, or one is
  identified wrongly.
* **Names that are split or ignored**: an alias, or an old name, equal to a value
  that now credits other names. It finds no files.
* **Splits into names that are split too**, and **into unrelated names**.
* **Names with one different letter**: a name written in a split is almost the
  same as another one. It may be misspelled.
* **Doubtful names from Wikidata**: files with a name of one word, such as
  *Asimov*, are credited only because Wikidata gives that name.
* Links to tags that no longer exist, cards that are missing or that nobody uses,
  and damaged records.

Select a problem to read what it means:

* **Show** selects the name in the window.
* **Fix** lists the possible solutions: joining the names, removing an alias,
  unlinking a tag, changing a split… Nothing is changed until you choose one, and
  it can be undone as the other actions. Several problems of the same kind can be
  fixed at once. Damaged records and cards of nobody are only reported.
* **Dismiss** hides a problem that is correct as it is. **Show the dismissed ones**
  brings it back.

The problems marked as information are harmless and are not counted in the status
bar. The check sends nothing to Wikidata, so it cannot tell whether the item you
chose is the right one.

---

## 7. Persons and Tags

Many people appear only in tags: the family and friends of your photos. Others
appear in both places, as a writer whose portrait you have tagged. When a tag
is **linked** to a person:

* Searching for the person with `person:` in Bagheera Search also finds the
  files with the tag.
* Both share the information card.
* Both have the same aliases and the same real name (see
  [Shared Aliases](#74-shared-aliases)).

### 7.1. Linking One Tag

* From the person: **Link Tag…** in the context menu.
* From the tag, in the **Tags** tab: **Link to Person…**.

If the tag and the person have different cards, you choose which one to keep,
or join both.

### 7.2. Creating Persons from Tags

![Bagheera Manager - Create Persons from Tags](BagheeraManager%20-%20create%20persons%20(en).png)

To create many at once, choose **Person tags linked to nobody** in the list of
kinds of **Persons**, select the tags and press **Create Persons for the
Tags…**. Or, in the **Tags** tab, right-click a tag such as `People/Family` and
choose **Create Persons for the Subtags…**.

The dialog says what will be done with each tag:

* **New person**: nobody has that name yet.
* **Link to…**: someone is already called that, and the tag is linked to them.
* **Several people are called…**: it cannot be checked. Link that tag by hand.

Uncheck the ones you do not want, and press **Create**.

The person tags are those inside the **Person tags** of the settings of Bagheera
Image Viewer (**Regions** tab), and inside the usual ones, such as `People` or
`Person`. Only the last level is a person: in `People/Family/Ana`, *Ana* is.

### 7.3. Creating a Person by Hand

**Edit > New Person…** (Ctrl+N), or the button with a person and a `+`, creates
a person who is in no file yet.

Two different people with the same name cannot be told apart: if the name
already exists, Bagheera Manager offers to show that person.

### 7.4. Shared Aliases

While a tag is linked to nobody, its aliases are only its own. Linking it joins
them with those of the person, and from then on what you add to one, or remove
from it, changes in the other too, in any Bagheera application:

* If each had a different real name, the one of the person stays.
* If the person is not called like the tag, their name becomes an alias of the
  tag. You can remove it from the tag; the person keeps the name.
* The names with `/`, `,` or `;` stay only in the person: a tag cannot have them
  as aliases.
* The names taken from Wikidata are aliases of the tag too. Identifying the
  person again changes them in both. Removing one from the tag also removes it
  from the person.
* After unlinking them, each keeps the aliases they shared and manages its own
  again. Those from Wikidata stay only in the person.
* A tag linked to several people does not share its aliases, so as not to mix
  the names of one with those of another.

---

## 8. Tags Tab

It is the tag tree of Bagheera Image Viewer and Bagheera Tags, without check
boxes: select a tag to see its information and its files.

Right-click a tag for:

* **Rename tag in all files**: writes the new name to **all the files** with the
  tag.
* **Convert into alias of…**: merges the tag into another one, whose name is
  written to the files, and keeps the old name as an alias.
* **Add alias…** and **Mark as real name**: do not change the files.
* **Edit tag information**: opens its card in the **Information** tab.
* **Create Person from Tag**, **Create Persons for the Subtags…** and **Link to
  Person…**: see [Persons and Tags](#7-persons-and-tags).
* **Unlink from…** and **Show…**, when it is linked to someone.

**Renaming changes your files, and Undo does not undo it.** Besides the first two
actions, **Use as tag name…**, in the menu of an alias, also renames.

The [Bagheera Tags manual](Bagheera%20Tags%20User%20Manual%20(en).md#36-aliases)
explains the aliases of the tags.

---

## 9. Undoing, Exporting and Importing

* **Edit > Undo** (Ctrl+Z) and **Redo** (Ctrl+Shift+Z) work on the changes made
  to the names since the window was opened.
* **These cannot be undone**, and they also clear the list of changes to undo:
  saving a card, renaming a tag, and joining, linking or forgetting names when
  their cards are affected. The list is also cleared when another Bagheera
  application changes the names.
* Undoing only puts back the names that the change affected. If another window has
  changed them since, Bagheera Manager says so and leaves them as they are.
* **File > Export Names…** writes the names, aliases, links and splits to a JSON
  file, as a backup or to take them to another computer. **The cards are not
  included.**
* **File > Import Names…** adds the names of one of those files to yours. A name
  that came from the same export is replaced, but it keeps its card and the
  aliases of its tags.

### Backups

**File > Make Backup…** writes to a `.tar.gz` file everything that would be lost
because reading the files again does not recover it:

* the names, with their aliases, links, splits and data from Wikidata;
* the aliases, real names and cards of the tags, and the templates of the cards;
* the dismissed problems of **Check Names**;
* from Bagheera Image Viewer: bookmarks, layouts, history, ignored pairs of
  duplicates and the reference faces it uses to recognize people;
* the settings of the applications;
* the plugins of the cards, with the other files of their folder.

What Baloo knows (the files, their tags and their metadata), the thumbnails, the
hashes and the other caches are not included.

Inside there are text files: lists in JSON and each card in its own Markdown file.
They can be read and changed: extract the file, edit what you want and compress the
folder again with `tar czf backup.tar.gz bagheera-backup`. Its `README.txt` explains
what each file has. The settings and the paths of your images are in it too: keep that
in mind before giving it to somebody.

**File > Restore Backup…** asks what to restore:

* What the backup has replaces what there is now. What was added later is kept,
  unless you check **Remove what the backup does not have**.
* Another backup of what there is now is made first, in
  `~/.local/share/iserantes/bagheera/backups`: restoring cannot be undone with
  **Undo**, but that backup can be restored. These files are never deleted on their own.
* The plugins are programs, so they are only restored if you check them.
* **Close the other Bagheera applications first.** When they close, they replace the
  settings and the history.

At the end a log tells what was done with each record, and why when something could
not be restored. It is also kept next to that backup. Besides what was **not restored**,
it lists what was **restored, but not in the files indexed by Baloo**: names, tags or
splits that no file has now. They are stored, and are used again if the files come
back. An ignored pair is only restored if its two images are in the same place and have
the same size; the next search for duplicates reads those images once.

---

## 10. Searching for the Names in Bagheera Search

```bash
# By any of the names of the person.
bagheerasearch 'author:"Julio Verne"'

# In any music property: artist, composer, conductor…
bagheerasearch 'musician:"Richard Wagner"'

# As author, as musician or in the linked tags.
bagheerasearch 'person:"Jules Verne"'

# The name exactly as written, without its aliases.
bagheerasearch --no-aliases 'author:"Julio Verne"'
```

They work the same in Bagheera Search GUI and in KRunner.

---

## 11. Settings

Bagheera Manager has no settings of its own:

* **Language**: the one chosen in Bagheera Image Viewer, or that of the system.
  The `BAGHEERA_LANG` environment variable chooses another one (`en`, `es` or
  `gl`).
* **Window**: its size and columns are kept in
  `~/.config/iserantes/bagheera/bagheeramanagerrc`, or in
  `bagheeramanagerrc` in the folder of `--config-dir` when it is given.

---

## 12. Keyboard Shortcuts

| Key | Action |
| --- | --- |
| F1 | Opens this manual. |
| F5 | Reads the names of the files again. |
| Ctrl+N | Creates a person. |
| Ctrl+S | Saves the card, the aliases and the real name. |
| Ctrl+Z | Undoes the last change of the names. |
| Ctrl+Shift+Z | Does it again. |
| Ctrl+Q | Quits. |
| Ctrl+click, Shift+click | Selects several names. |

---

## 13. Troubleshooting

### There are no names, or some are missing

The names come from the **Baloo** index. Check that **Baloo** is enabled and has
finished indexing (`balooctl6 status`), and press **F5**. If a file is missing,
check that its metadata has the name: **Baloo Information…** shows what the
index knows about it.

If a name is missing only in **Persons**, check that **All** is chosen in the
list of kinds.

### The Files tab lists fewer files than the number of the name

**Baloo** 6.32 and later do not find a phrase in a property with several values,
such as the artists of a duet. The files are counted, but the search does not
find them. The
[Bagheera Search manual](Bagheera%20Search%20User%20Manual%20(en).md#a-phrase-is-not-found-in-a-property-with-several-values)
explains how to look for them.

Files modified after the names were read also make a difference: press **F5**.

### Wikidata could not be read

Check the Internet connection and try again. Everything else works without it.
