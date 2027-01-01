=========
Changelog
=========

Version 2.2.0
=============

- A person and the tags linked to them have the same aliases and the same real
  name: linking a tag joins those of both, and what is added or removed later in
  one changes in the other, in Bagheera Manager, Bagheera Image Viewer and
  Bagheera Tags. Each had its own, so "tags:" did not find a tag by the aliases
  of its person. The name of the person is an alias of a tag called otherwise,
  and so are the names taken from Wikidata. Those linked before are joined the
  first time an application is opened. A tag linked to nobody still manages its
  own aliases, and so does each after unlinking them.
- Adding or removing an alias of a tag keeps those that another window changed
  meanwhile.
- The regions are written as the standard of the Metadata Working Group says, so
  other programs, such as digiKam, show them in their place. In a photo turned
  by its EXIF orientation they were relative to the image shown instead of the
  stored one, and the size of the image was missing. The regions of those photos
  are still shown where they were, and a photo is corrected when its regions are
  saved.
- The regions of bodies, objects and landmarks are written in the format of the
  IPTC standard. That of the Metadata Working Group does not allow them, and
  digiKam took them for faces. Those written before are still read, and change
  when the regions of the photo are saved. Versions before this one do not show
  the new ones.
- The regions of bodies, objects and landmarks of a photo that another program,
  such as ExifTool, has written again are shown. They disappeared, although they
  were still in the file, because its IPTC metadata had another prefix.
- Saving the regions keeps what other programs wrote in them, such as the
  description, and the circles and points, which were lost. The copy of the faces
  that digiKam keeps, and reads first, is changed too: a person renamed in
  Bagheera Image Viewer had the old name in digiKam.
- "python -m bagheeraview.fixregions" looks for the photos whose regions were
  written by older versions and tells what is wrong in them. With --apply it
  corrects them, keeping the regions of Bagheera when those of digiKam are
  different, and with --undo it puts back the metadata that they had. The
  ignored pairs of duplicates are kept, and the photos are not analyzed again.
  It also repairs the JPEG photos whose XMP metadata could not be read, neither
  by Bagheera nor by digiKam, because the declaration of the faces of digiKam
  was missing: their regions are shown again.
- Saving the regions, the properties or the location of a photo keeps its ignored
  pairs of duplicates. They were forgotten, because the contents of the file
  change, and the photo was shown again as a duplicate.
- Changing the location of a photo also changes its copy in XMP, which digiKam
  reads first and kept the old one. When the photo moves more than 100 meters,
  the altitude, the satellites and the other data about the old place are
  removed; the date, the time and the direction of the camera are kept.
- Clearing the location of a photo removes all its GPS data, in EXIF and XMP,
  whatever program wrote them. Some were left, such as the coordinates in XMP,
  the speed or the name of the area. When the photo also has the names of the
  place, such as the city and the country, it asks whether to remove them too,
  including those that some Samsung cameras note in their own data.
- A photo with its location only in XMP is shown in the map and has the location
  badge.
- The Properties dialog shows all the values of an IPTC property that has several,
  such as the keywords. It showed only the last one, and editing it deleted the
  others. In these properties and in the lists of XMP, a value that contains a
  comma goes in quotes; it was split into two when the list was edited.
- Saving in the Properties dialog writes only what was changed. The extended
  attributes that are not text, such as those of Samba, became text and were
  broken, the empty ones were deleted, and the EXIF texts that are not UTF-8 lost
  their accents. The attributes that are not text can be deleted, but not edited.
- The IPTC texts with accents are declared as UTF-8, so other programs show them
  right. Those that the photo had in the old encoding of Windows are converted.
- The Properties dialog saves the text that is still being edited when Save is
  clicked, an attribute renamed to a name that is not valid is no longer lost, and
  the tags deleted there are not shown again.
- A click on the map after going around the Earth no longer writes a longitude
  out of range.
- Rotating a photo no longer moves its regions when only its EXIF orientation
  changes, and those of a PNG image with EXIF orientation turn with it.
- Rotating or flipping a photo adds two seconds to its modification date, so other
  programs, such as digiKam, rsync or the file manager, see that it has changed.
  A JPEG photo kept the same date and the same size, and they went on showing, or
  keeping in a backup, the one before.
- Rotating or flipping a PNG or TIFF image also resets its orientation in XMP,
  which made other programs turn it again, and corrects the size noted in its
  metadata. The EXIF thumbnail, which was not turned, is removed. In a JPEG photo
  the orientation of the thumbnail changes too, and a photo with its orientation
  only in XMP can be rotated.
- Rotating or flipping a photo keeps its ignored pairs of duplicates.
- Modify Image > Export Metadata to the Images, in the menu of the selected
  thumbnails, writes the tags, the names of the people, the comment and the
  rating in the metadata of the files, where other programs read them. Until now
  they were only in the extended attributes, which are lost when an image is
  sent or kept in another disk. The people linked to Wikidata have its
  identifier. It is done only when asked for, and a tag removed later in Bagheera
  is also removed from the file the next time. What other programs wrote is kept,
  unless you choose to replace it; the places that digiKam uses are all brought up
  to date. The files keep their date and their ignored pairs, and RAW files are
  never written.
- The manuals of all the applications open with their sections in a tree at the
  left and a field that searches their text, with or without accents. Their
  pictures shrink to the width of the window instead of being cut.
- Reading several photos at the same time could give one of them without its XMP
  metadata, and writing it then erased them. They are read one at a time, and a
  photo whose XMP metadata cannot be read is not written.

Version 2.1.0
=============

- HAVING ignores the accents, as Baloo does: "author=jose" also finds "José",
  and only "==" compares the exact text. With ":" it looks for a number, not
  for its digits: "rating:1" also found the files rated 10. The saved searches
  with HAVING may give other results.
- A number with decimals finds the files that show it: "photofnumber=3.3" found
  nothing, neither in a query nor in HAVING, because the index keeps
  3.299999952316284. In a query, ">" and "<" no longer find the number itself,
  as in HAVING: "photofnumber>4" also gave the photos taken at f/4. The index
  does not keep the sign, so the negative numbers still need HAVING.
- A query with something that only HAVING knows, such as "tags!=Work",
  "width>height", "changed>=2024-01-01" or "path:beach", stops with an error
  that says how to write it. It found nothing, without telling why.
- Bagheera Search stops with an error when the limit is negative, the order is
  unknown, the date does not exist (--year 2025 --month 2 --day 30) or a double
  quote is not closed before HAVING or SUBQUERY. They were ignored, or gave
  wrong results. "--limit 0" gives no results with any order: with --sort
  filename it gave all of them.
- Bagheera Search ends with the code 130 when it is stopped with Ctrl+C,
  instead of 0, and shows no Python error when the program that reads its
  results ends before it.
- Bagheera Search, and its GUI in the status bar, warn about what finds nothing
  or gives wrong results: a name that is not a property ("artits:Queen"), a
  value that the property cannot have ("rating:high", "width>1920px",
  "modified:2025") and a folder that is not in the Baloo index. The command
  also warns about an unknown --type.
- The values can be written in single quotes in a query too: "type:'Image'",
  "width>'1920'" or "modified>'2024-06-10'" found nothing. Bagheera Image
  Viewer does the same with the Baloo engine.
- An apostrophe inside a word no longer opens a quoted text: "person:O'Brien"
  was cut there, and an apostrophe without its pair hid the HAVING and the
  SUBQUERY after it. The date expressions inside quotes ("MODIFIED TODAY") are
  looked for as texts.
- HAVING compares two properties when they have several values or are of
  different kinds: "albumartist!=artist" accepted every file and
  "modified>releaseyear" none. A file without one of them does not meet ">",
  "<", ">=" nor "<=".
- HAVING finds a whole type ("mimetype=image/jpeg") and any level of a tag with
  several words: "tags='New York'" finds the files tagged Travel/New York, and
  "tags!='New York'" leaves them out. "tags=Model" finds the tag Model, also in
  the photos with a camera model.
- HAVING takes most symbols without quotes (AT&T, O'Brien, C#), which were a
  syntax error, and "kind", "mtime" and "tag" as other names of "type",
  "modified" and "tags", as Baloo does.
- HAVING also looks for a person in the tags linked to them in Bagheera
  Manager: "HAVING person=X" left out the files that only have the tag. The
  names of Bagheera Manager are found in the files indexed after they were
  read, too.
- "MODIFIED LAST 1500 YEARS" found nothing, and with 3000 years the search
  stopped with an error. A SUBQUERY without a main query also gives the files
  that are directly in a mount point or in the root of what Baloo indexes.
- Every search is faster. In a library of 490,000 images, a word takes 0.07 s
  instead of 0.15, or instead of 0.26 in a folder; "person:Verne", 0.07 s
  instead of 0.8; the 100 newest images, 0.08 s instead of 0.26; and the list
  of all the images, 1 s instead of 1.7. A search with many results uses about
  a third less memory.
- The searches with HAVING are faster too, because Baloo looks for more of
  their conditions and the rest is evaluated once for each different value. In
  the same library, HAVING "width>=1000" takes 0.7 s instead of 5;
  "model='NIKON D90'", less than 0.1 s instead of 4; "tags='New York'", 0.13 s
  instead of 3.7; and "width>height", 3.4 s instead of 5.5.
- pyparsing is no longer required.
- Bagheera Search GUI shows the thumbnails of the desktop, shared with Dolphin
  and other programs, for videos and documents too. When that of an image is
  missing, it is made once and added to them, instead of being read from the
  image in every search. Those of encrypted volumes are not kept.
- Bagheera Search GUI: a search opened from Bagheera Manager or KRunner no
  longer uses the filters of the last session, which left out some files, and
  can start with a hyphen. "photoGpsLongitude < -8" and "Simon - Garfunkel" are
  no longer rejected.
- Bagheera Search GUI: changing the folder, the type or the date goes back to
  the first page, the arrows of the pages wait for the next search, and the
  status tells the page that was searched. Enter searches from every field, not
  only from the search bar.
- Bagheera Search GUI: Clear stops the search that is going on, whose results
  appeared afterwards. A date that does not exist is told instead of ignored.
- Bagheera Search GUI: the menu of a result opens when its file is missing, an
  export to CSV that fails keeps the previous file, damaged settings no longer
  keep the window from opening, and showing 10,000 results freezes it for 0.3 s
  instead of 2.
- Renaming a tag, in any of the applications, also renames it in the saved
  searches of Bagheera Image Viewer (bookmarks, history, layouts and search
  bar), in the grouping of the thumbnails by a tag and in the fields and
  history of Bagheera Search GUI. They kept the old name and found nothing. The
  viewer and Bagheera Search GUI also follow the rename while they are open;
  the viewer wrote the old name again in its quick tags and root tags.
- Renaming a tag lists the files that could not be changed, which were only
  written to the log, and changes nothing when its files cannot be searched.
  Only the regions of the files with the tag are renamed: others can have
  somebody else with the same name.
- The tag editor of Bagheera Tags, Bagheera Image Viewer and Bagheera Manager
  keeps the changes not applied yet when the tags are refreshed, a tag is
  renamed, the same files are shown again or a file cannot be saved. A tag
  added to some files is no longer forgotten when a file that already has it is
  selected too.
- In the tag editor, a tag that is only the parent of others can be checked and
  unchecked: it looked checked, but was not saved. A tag cannot have a comma,
  which wrote two tags, nor empty levels.
- The tag tree is filled several times faster: with 2,000 tags, 0.05 s instead
  of 0.3, and selecting another image takes a tenth of the time.
- Bagheera Tags no longer waits for the files of a slow disk to show its
  window: it shows the tags of the Baloo index and corrects those that differ
  when the files are read. Saving always reads the files first. It also starts
  sooner.
- Bagheera Tags: OK without any file checked gives a warning instead of closing
  and losing the changes, and the files whose names are not valid UTF-8 are
  opened, as well as the addresses with "#", "?" or ";".
- Bagheera Manager reads the names ten times faster: 0.6 s instead of 5.6 with
  half a million files. The window does not stop while it starts, and selecting
  hundreds of names no longer does either: the files of more than 200 names are
  searched when you ask for them.
- Bagheera Manager asks before losing the changes of a card that are not saved,
  whatever the action. The answer of Wikidata and a new reading of the index no
  longer change the card being written.
- Bagheera Manager: saving or removing a card and undoing an action only change
  their own names. They also undid what had been changed in other windows.
  Importing names keeps the cards written after the export.
- Bagheera Manager keeps the names expanded, the place in the list, the
  selection and the search after an action or after reading the index again,
  and showing a name removes the filters that hide it. An empty list of files
  tells why, and "5000+" that there are more.
- Bagheera Manager: values of more than 511 bytes can be split or ignored, a
  damaged file of exported names is explained, and opening Bagheera Tags no
  longer makes it forget its undo history. Its dialogs and menus free their
  memory when they are closed.
- Hashes maintenance removes the ignored pairs with an image that no longer
  exists without asking. It did not find those whose image had left its place
  in the disk (its inode) to a new one, nor those with "|" in a path. The pairs
  of images moved with another program and already detected in their new folder
  get the new paths, so they are listed again in Review ignored pairs.
- Clear hashes keeps the ignored pairs. It deleted them too, without saying so.
- An ignored pair is no longer detected again when the system gives another
  number to the disk of its images, as it may do when it is connected again,
  when an image is replaced with an identical copy or when it is moved to
  another disk with Bagheera Image Viewer. Neither is it lost when its disk is
  not connected and another one gets its number.
- Duplicate detection also compares the images with "|" in their path, and
  their pending and ignored pairs are no longer lost nor left out of the list,
  the maintenance and the backup.
- Changing the tags, the rating or the permissions of an image no longer makes
  the next AI comparison read it again.
- Hashes maintenance makes the duplicate database smaller when most of its file
  is free space, which a big detection may leave.
- Settings showed 90% as the AI similarity threshold until they were saved,
  but the detection used 80%. Both use 80% now.
- Similar images window: Rescan searches for the image selected in the main
  window when the selection has changed since the last search.
- Bagheera Image Viewer: a double click on an image with its regions shown did
  nothing. It zooms to the region clicked or, outside of them, changes to full
  screen.
- Bagheera Image Viewer no longer crashes when it is closed just as it starts
  to read a folder.
- The information of tags and people shows the images of any site, not only
  those of Wikimedia, which were the only ones downloaded. An image that fails
  is told below the text, and tried again the next time it is shown.
- The Wikipedia button of that information has a list with plugins: programs in
  any language that get the name and write the text to add. They are the files
  that can be run in ~/.local/share/iserantes/bagheera/plugins; the manual of
  Bagheera Image Viewer explains how to make them, with a template in Python and
  another one in Bash. The backups of Bagheera Manager have them, and only
  restore them if they are checked.
- Bagheera Image Viewer: Delete and Shift+Delete in a viewer delete the image it
  shows. They deleted those selected in the main window, which may be others.
  With the focus on the history or on the tags of the Filter tab, or in a window
  that is not a viewer, such as an information card, they no longer delete the
  selected images.
- Bagheera Image Viewer: a filter that hides the image of a viewer opened from
  Dolphin or by a layout no longer makes rating, renaming or deleting act on
  another image. Deleting an image that goes before the one shown no longer
  makes the viewer go to the next one.
- The slideshow waits while a menu or a dialog is open. The tag chosen, or the
  region being named, was saved in the image shown at that moment.
- Duplicate manager: in Overlay, with Toggle, Delete and Overwrite act on the
  image shown, not on that of the active pane of Side by Side. The question
  before moving an image to the trash tells which one it is.
- With Bagheera Image Viewer open twice, as when several images are opened from
  Dolphin, the settings, the bookmarks and the history changed in a window are
  no longer lost when the other one saves its own.
- A file whose name is not valid UTF-8 no longer makes the duplicate detection
  and the search for similar images fail: it is left out, and the log says so.
  Bagheera Image Viewer does not show it either, as it could not open, tag or
  delete it, and the status bar tells how many there are.
- Tagging, rating, editing, moving or deleting an image during the AI comparison
  no longer discards the whole duplicate detection or search for similar images.
  Only the images whose file has changed are read again.
- Bagheera Image Viewer frees the memory of the viewers closed (100 MB for a
  photo of 24 megapixels), the thumbnails and the list of images of the previous
  searches, the windows of duplicates, similar images and settings, and the
  menus. Making the thumbnails larger works after closing any viewer: some of
  them left the grid as it was.
- With thumbnails of more than 128 pixels, rotating or flipping an image from
  the main window no longer leaves its thumbnail blurred, and neither that nor
  the filmstrip keeps a processor busy.
- Bagheera Image Viewer tells why an image cannot be rated, shows the images
  whose tags, rating or comment are not valid UTF-8, and keeps the marks of the
  comments that look like HTML, such as "<i>", when they are edited.
- Deleting in Bagheera Image Viewer one of the names of an image that has
  several (hard or symbolic links) no longer forgets its ignored pairs, and its
  pending pairs are still shown when that name is deleted with another program.
- An image sent to the trash from the windows of duplicates, ignored pairs or
  comparison is still ignored with the same images when it is restored, with
  Undo or with another program. Undo in the window of ignored pairs made them
  pending. The pairs of an image deleted from the thumbnails show up again, as
  before.
- The desktop shows the names of the applications in the Spanish of any country,
  not only of Spain, and that of Bagheera Image Viewer in Galician.
- Bagheera Image Viewer: an image moved to another folder that is shown too goes
  on in the main window, in its new folder. It disappeared until the images were
  loaded again, also when it was moved to its own folder. Moving a symbolic link
  to the folder of its image, with the same name, no longer replaces the image.
- Bagheera Image Viewer no longer shows the images that other programs create in
  hidden folders, such as the trash of a disk, or in subfolders deeper than
  those loaded. They disappeared when the images were loaded again.
- Bagheera Image Viewer shows what other programs do to an image in the 10
  seconds after changing it there, and the date assigned in its properties. They
  were not seen until the images were loaded again.
- Bagheera Image Viewer follows the changes of a folder opened by a symbolic
  link when the subfolders are not loaded.
- The viewers follow what other programs do to their images, also when the main
  window has gone to another folder and with the images of a search: those
  deleted or moved to the trash give way to the next one, and the renamed,
  edited or tagged ones are updated. All the images of a comparison do it, not
  only the active one.
- A viewer opened from the region browser goes on with its regions when the main
  window loads its images again or opens another folder. It went on with the
  images of the folder, with regions of other images marked in them.
- Renaming or deleting an image during the hashes maintenance no longer freezes
  the window (6 seconds with 145,000 hashes), and the maintenance rebuilds the
  index of the hashes six times faster.
- The Persons tab of Bagheera Manager shows all the names at start, also the
  groups and organizations. It started with "Persons and untyped".

Version 2.0.0
=============

- All the applications share the same folders, ~/.config/iserantes/bagheera
  and ~/.local/share/iserantes/bagheera, instead of one folder for each
  application. The names of the files do not change. The first application
  started moves there the contents of the old folders; what already exists in
  the new ones is not replaced. Version 1.5 does not find them there: to go
  back to it, move the files to the old folders.
- Bagheera GUI and Bagheera Search also follow BAGHEERA_CONFIG_DIR.
- The option -n/--subquery-indent of Bagheera Search, which did nothing, has
  been removed: a script that uses it now stops with an error.
- Programs that use the search library have to pass "subqueries" in the
  search options. The old "subquery", "subquery_having" and "type" options
  and BagheeraSearcher.search_subquery have been removed: a program that
  still passes "subquery" gets no error, only the results of the main query.
- The folders selected by the main query of a search with SUBQUERY are no
  longer results, only what they hold: "Asimov SUBQUERY" also listed the
  folders with "Asimov" in their names. A selected folder inside another one
  is still a result.
- The results of a search with SUBQUERY are sorted by modification date,
  newest first. Each folder was sorted on its own, so --limit gave the first
  files of the first folders instead of the newest ones. With --sort none
  they keep the order in which the searches found them.
- The errors and warnings of Bagheera Search go to the standard error output
  instead of being mixed with the results.
- New application, Bagheera Manager (bagheeramanager): the people, groups
  and albums found in the metadata of the files indexed by Baloo, and the
  tags. The Persons, Authors, Musicians, Albums and Tags tabs list the names
  with their numbers of files (in Authors, also by kind of file), and each
  name has an information card and the list of its files, which can be
  opened in Bagheera GUI. The names are read in the background, again
  only when the index has changed. The files are not modified, except when a
  tag is renamed.
- In Bagheera Manager, the spellings of a name can be joined, with a
  suggestion of those that may be the same, and a name can have aliases, a
  kind (person, group or organization) and linked tags. A value that credits
  several names can be split, and a name can be identified in Wikidata,
  which adds its other names, its kind and its links; only the name looked
  for or the item chosen is sent. Persons can also be created by hand, from a
  tag or from all the subtags of a tag, and a filter shows the person tags
  linked to nobody. These changes can be undone, and the names can be
  exported to a JSON file and imported from it.
- In Bagheera Manager, the original name of a split value is removed when no
  file uses it and it only had a kind, and Edit > Ignored Values shows the
  values that credit nobody, to change how they are split.
- Bagheera Manager checks the names after every change: a name that several
  people have, the same Wikidata item twice, aliases of values that are split,
  splits that contradict each other or may be misspelled, links to missing
  tags, lost cards and damaged records. The status bar tells how many problems
  there are, and Edit > Check Names lists them with their possible fixes, which
  can be undone, or dismisses them.
- Bagheera Manager makes backups (File > Make Backup) of everything that reading
  the files again would not recover: names, aliases, links, splits, cards and
  templates, and also the bookmarks, layouts, history, ignored pairs, reference
  faces and settings. The .tar.gz file has JSON and Markdown files that can be
  read and changed. File > Restore Backup puts it back, after making another
  backup of what there is, and a log tells what was restored, what was not and
  why, and what no file indexed by Baloo has.
- Identifying a person in Wikidata no longer turns them into an album when an
  album is chosen, and choosing another item removes the links and the
  description of the previous one.
- Bagheera Search, its GUI and Bagheera View find people, groups and albums
  by any of the names they have in Bagheera Manager: author:, artist:,
  composer: and the other properties of people, and album:. HAVING also
  compares the names of people and groups. --no-aliases of Bagheera Search
  searches the names as written.
- New search properties: musician: looks in every music property (artist,
  album artist, composer, lyricist, performer, ensemble, arranger and
  conductor), and person: in those, in the author and in the tags linked to
  the person. HAVING has them too, without the linked tags.
- Baloo 6.32 and later do not find a phrase in a property with several
  values, such as the artists of a duet. This also affects the names of
  Bagheera Manager, which are searched as phrases. The manuals of Bagheera
  Search explain how to find those files.
- New option -0/--null of Bagheera Search: each result ends with a null
  character instead of a new line and is written as soon as it is found, for
  programs that read the results, such as xargs -0. The manuals include a
  script that uses it to make the Dolphin search of file contents search
  with Bagheera Search.
- Bagheera GUI: "Baloo Information..." in the context menu of a result shows
  what the Baloo index knows about the file, as balooshow -x does: its
  document ID, dates, MIME type, properties and terms. Bagheera Manager has it
  too, in the list of files of a name.
- The Reindex button of that window makes Baloo read the file again and
  replace all its information. It does the same as "balooctl clear" and
  "balooctl index", but the file stays in the index meanwhile. Baloo has to
  be running and to index the folder. The file is not modified, but its
  change date ("changed") is updated.
- Searches with SUBQUERY are much faster when the main query selects many
  folders: each subquery is asked once instead of once per folder. In a
  library of 4,000 folders, searches that took from 2 to 5 s take from 0.03
  to 0.2 s. A subquery that finds too many files is still asked folder by
  folder.
- The other searches with SUBQUERY are faster too, and use less memory: the
  HAVING expression of a subquery is evaluated only on the files that can
  still be results, a file is checked on disk only when it is shown, the same
  subquery is searched once, and an empty main query no longer reads every
  folder of --directory.
- Every search starts faster: the names of people are read only when the
  search looks for them, which saves a quarter of a second in Bagheera Search,
  its GUI, Bagheera View and KRunner.
- Searches with HAVING and a limit read only the files they need, and
  HAVING "width>100", which most images pass, no longer takes longer than the
  search without it: in a library of 490,000 images, the first ten images of
  "type:image HAVING width>100" take 0.4 s instead of 8 s. HAVING
  "mimetype=png" takes 0.1 s instead of 6 s.
- HAVING conditions joined by OR are also sent to Baloo when it can look for
  all of them: in the same library, "type:image HAVING width<200 OR height=77"
  takes less than 0.1 s instead of 6 s. Such a HAVING without a query before
  it, which found nothing, now finds its files, as with AND.
- HAVING conditions on any part of a tag, as "tags:paris", are evaluated on
  the tags of the index and Baloo looks for those found: in the same library,
  less than 0.1 s instead of 5 s. A HAVING that only uses tags, rating and
  usercomment is evaluated once for the files with the same values: "NOT
  rating>=1" takes about a third less time.
- Sorting many files by name or by size (--sort filename or size) takes about
  half the time.
- Cancelling a search with HAVING or SUBQUERY in Bagheera GUI, or stopping it
  in the viewer, takes effect at the next query or file instead of at the
  first result; closing the window of Bagheera GUI could wait 5 s for it.
  Programs that use the library can pass a "cancelled" function in the
  search options.
- A wrong HAVING expression in a subquery is always an error, also when the
  main query finds no folder, and a file that cannot be checked (no
  permission, or a mount that fails) no longer stops a search with SUBQUERY.
- A search in the root folder (--directory /) finds every indexed file, and
  --directory accepts relative folders and folders with "..". Before, these
  searches found nothing.
- The applications keep reading the Baloo index when it grows while they are
  open. Before, they could stop showing the properties, dates and tags of the
  files until they were started again.
- The bookmarks of Bagheera Image Viewer can be grouped in folders, also inside
  other folders, by dragging them. The folders are included in the backups.
- Bagheera Image Viewer: "Next folder" (Ctrl+Shift+Right) and "Previous folder"
  (Ctrl+Shift+Left), in the context menu of the parent folder thumbnail, open
  the folders next to the current one, and "Go up folder" (Ctrl+Shift+Up), the
  parent folder, with the folder you come from selected. The shortcuts only
  work while that thumbnail is in the view.
- The tags can be read with a light theme in the tag trees of Bagheera Image
  Viewer and Bagheera Tags: their names were always white.
- Bagheera Image Viewer shows the folders with the image chosen as their icon
  in Dolphin (the Icon entry of the .directory file), if the file exists.
- The viewer shows 1, 2, 3 or 4 images at once with Alt+F1 to Alt+F4: the
  selected one and the next ones or, when there are not enough, the previous
  ones. Alt+1 to Alt+4 also work, for desktops that use those keys. The added
  panes were empty until the zoom changed, an image could appear twice and the
  window shrank; now all the panes have the same size and fit their images.
- The viewer no longer crashes when moving through the images after changing
  the number of images shown at once, with the Tags tab in use.
- The aliases of a tag are separated with semicolons instead of commas in the
  tag information, as those of people, and cannot contain a semicolon.
- Bagheera Tags shows its version in the title of the window, as the other
  applications do.
- In Bagheera Tags, files can be dragged from other applications and dropped on
  the list of the Files tab, which adds them checked.
- New window to compare two images, with the views and actions of the
  duplicates window: "Compare", in the context menu of the thumbnails when two
  images are selected, and in that of the similar images window, which
  compares the result with the image searched for.
- The duplicates window fits the images of the first pair when it opens, and
  stops its threads when it is closed with Escape.
- Duplicates window: when no pair is left in the list, or the filter hides all
  of them, the last images are no longer shown, and a pair hidden by the
  filter is no longer selected after an action.
- Duplicate detection: adding or removing files no longer makes the next
  detection analyze again most of the unchanged images of the library. It
  happened when images outside the library had been analyzed before. The first
  detection with this version still analyzes them once more.
- Duplicate detection: the pairs found by the hash are also compared by their
  pixels, which lowers the similarity of images that only look alike at a
  small size, such as two photos of a burst or of the same session. They were
  shown as 100% equal; now 100% is left for copies, even resized or
  recompressed, and most of those photos fall below the threshold. A copy
  with a watermark or a small change is still found, below 100%.
- Hashes maintenance calculates again the similarity of the pairs stored as
  100% by earlier versions. The pending pairs that would no longer be
  detected are removed, and the ignored ones only if you confirm it; an
  ignored pair that the AI search still finds is kept, with its AI
  similarity. The copies that stay at 100% are remembered, and checked again
  only when one of their files changes.
- Duplicate detection: the AI search only looks for the images added or
  changed since the last one, also when images outside the library had been
  analyzed or a threshold has changed. It searched again a large part of the
  library. The first detection with this version searches all of them.
- Similar images window: the progress is shown during the whole search, while
  the images are listed and checked, the vectors are loaded and the results
  are verified, not only while new vectors are generated.
- Similar images window: the last image is no longer shown when a new search
  finds nothing, when the last result is deleted or when the file of a result
  does not exist.
- The similar images window and the duplicate detection tell when the AI model
  is being downloaded, which happens the first time it is needed.
- New components for BAGHEERA_COMPONENTS: "manager", with Bagheera Manager
  (it requires "view" and "gui"), and "info", with the tag information,
  aliases and names that the other components share, which is added when they
  need it.
- Galician and Spanish translations of Bagheera Manager, and its user manual
  in the three languages.
- The manuals of Bagheera Search have a new section on Bagheera Search GUI,
  with screenshots.
- The orders Modified, Filename and Size of Bagheera Search GUI did nothing.
  Filename and Size now sort all the results, before the limit and the offset,
  and Modified is the opposite of Auto: the oldest first. They are also new values
  of --sort: modified, filename and size.
- New search properties, also in HAVING and SUBQUERY: folder:Photos finds the
  folders with that word in their names, and resolution>=1920x1080 compares
  the width and the height.
- Bagheera GUI and Bagheera Image Viewer (the search bar and the query of a
  bookmark) suggest what can be written at the cursor, with a short
  description: properties, comparison operators, AND, OR, HAVING, SUBQUERY,
  the file types and the date expressions (MODIFIED TODAY). A query only
  offers the operators of Baloo, and a HAVING expression also NOT, "!=", "!:"
  and "changed". Ctrl+Space opens the suggestions. Previous searches are on
  the same list and replace the whole text; they are no longer written by
  themselves after the cursor, and Enter on a suggestion no longer starts the
  search too. In the viewer, the clauses and the properties of Bagheera Search
  are not offered with the Baloo engine.
- Enter in the search bar of Bagheera Image Viewer started the search twice.
- New KRunner plugin: Plasma's KRunner searches with Bagheera Search, with
  HAVING, SUBQUERY, dates and the aliases of tags and people, and opens the
  full search in Dolphin or in Bagheera GUI. "search help" shows its help,
  and the shortcuts of the old runner remain, but not its files
  ~/.config/bagheera/aliases and bagheerarc, which are not read. It has to be
  enabled in the settings of KRunner; outside the system package, "bagheera-runner
  --install" registers it first. Its service stops after two minutes without
  use, to free its memory, and starts again with the next search.
- The KRunner plugin is the new component "runner" of BAGHEERA_COMPONENTS (it
  requires "gui"). It needs dbus-python and PyGObject, now required to
  install the complete suite.
- The manuals of Bagheera Image Viewer have been reviewed against the
  application: wrong descriptions are corrected, and the comparison of
  images, the search for similar images, quick tags, ratings from the
  keyboard, regions drawn by hand, the remaining settings and the default
  shortcuts are now described. They have new screenshots, in the language of
  each manual.
- The manuals of Bagheera Search have been reviewed against the application.
  They describe the search of people, groups and albums by any of their names,
  musician: and person:, and every option of the command line. The examples
  that the shell did not understand, the names of the camera properties
  (Manufacturer and Model) and other mistakes are corrected.
- HAVING compares every type of a file, not only the first one: "HAVING
  type=Spreadsheet" found nothing, because a spreadsheet is a document too.
  "HAVING type!=Spreadsheet" did not leave it out either.
- Bagheera Search with only --year (and --month and --day) finds the files
  modified then; it showed the help.
- The suggestions, the help and KRunner offer the camera properties by the
  names Baloo knows, Manufacturer and Model: ImageMake and ImageModel found
  nothing. AssistiveDescription is also named as in Baloo, in HAVING too.
- The context menu of the viewer names "Open location with Dolphin" the entry
  that opens the folder of the image in Dolphin; it was called "Open and search
  location". Some missing or wrong Spanish and Galician translations have been
  corrected.
- The stars of the Information tab are shown with any icon theme. With the
  themes that do not have them, such as Breeze, they were invisible.
- Bagheera Image Viewer no longer undoes changes made elsewhere. Adding a tag
  from the viewer, or going back to the previous image, could bring back the
  tags that the image had when it was opened, and drawing, moving or deleting
  a region restored the regions renamed or deleted in the meantime in the
  Regions tab, in another viewer or in another program. Changing the rating in
  one window and the tags in another could also show the old value again the
  next time the folder was opened.
- An open viewer shows the image again when its file is rotated or flipped
  from the main window or changed by another program, in all its panes.
- The regions of an image are moved when it is rotated or flipped from the main
  window. They stayed where they were, on other parts of the image.
- An animated image can be renamed from the viewer.
- When the thumbnail cache reaches its maximum size, thumbnails are discarded
  to make room. Nothing else was stored from then on, not even the tags and the
  ratings, and the same thumbnails were generated again in every session.
- Clearing the thumbnail cache deletes its file and creates a new one, instead
  of deleting what it held: it takes no time and the disk space is recovered at
  once, not on the next start. While the cache is being used, also by another
  window of the application, a message asks to wait.
- Some thumbnails were not stored when they were written while others were
  read, and a file whose name is not valid UTF-8 prevented storing the ones
  processed with it and could stop the listing of its folder.
- The viewer could stop responding when it looked for thumbnails of a drive, or
  of a size, not seen before while others were being stored.
- The thumbnails are stored as high quality JPEG, not PNG, except those with
  transparency. They take less than half the space, and those of the regions
  a seventh, and are read and written several times faster. The stored ones are
  still used.
- A folder already seen before is loaded in about half the time. The scan no
  longer stops while other programs use every core, and an unexpected error in
  it does not leave the window loading forever.
- Changing the tags or the rating of images with another program, or writing
  other files in their folder, no longer loads the whole folder again nor
  regenerates thumbnails.
- The viewer starts a little faster and with less memory.
- Accepting an article of Wikipedia before it is shown no longer closes the
  dialog without it, or with nothing when it could not be read, and the error
  of a failed search is shown.
- Closing a program while it reads Wikipedia, or just after a search is
  canceled, no longer makes it crash, and Bagheera Manager does not wait for
  Wikidata to close.
- The buttons of the card editor are translated.
- Bagheera Search GUI tells when the results cannot be exported or a program
  cannot be started, and opens the folder of a file if Dolphin is not
  installed. Bagheera Manager tells when Bagheera Search cannot be started.
- The settings, history, bookmarks, layouts, cards saved to a file and
  exported aliases are no longer lost if the disk fills up or the program ends
  while they are written.
- Bagheera Manager shows the result of each action about three times faster,
  and an action that fails halfway changes nothing. Joining two names keeps the
  real name and the description of the one joined.
- Bagheera Tags opens thousands of files at once instead of in seconds.
- Folders given as a ``file://`` address with encoded characters, such as
  spaces, are opened.
- Deleting an image also removes its thumbnails, cached tags and rating,
  regions and similarity vector, which stayed on disk until the next
  maintenance. The same is done, also with its duplicate hash, when another
  program deletes an image that is shown; its reference faces and ignored pairs
  are then kept, as the file may come back.
- Hashes maintenance also removes the pending pairs and similarity vectors of
  images that no longer exist and, if confirmed, their ignored pairs.
- The cache and hashes maintenance also remove the data of the images of a
  folder deleted or emptied with another program, which was kept as if its
  drive were not connected. It is still kept when the drive is not mounted or
  that cannot be known. The mount points seen are recorded for this in
  mount_points.json, in the data folder.
- The menu of a tag, in Bagheera Image Viewer and Bagheera Tags, opens Bagheera
  Manager at the person linked to the tag or, if there is none, at the tag
  (bagheeramanager --tag).
- The button of the Files tab of Bagheera Manager that opens the search in
  Bagheera Search has a menu to open it also in Bagheera View, which shows the
  images found.
- Bagheera Manager shows a splash screen with the progress of the start, which
  closes when the window is shown with all its data, the Baloo index read
  again if it changed.
- Bagheera Manager shows its names several times faster: the columns of counts
  measured a thousand rows each at every start, sort and search (11 s to show
  7,000 names, now under 2 s).
- Help menus: Bagheera Manager has a Help menu with its manual (F1) and an
  About window; the main menu of Bagheera Image Viewer opens its manual; and
  the export button of Bagheera Search GUI becomes a "…" menu with the CSV
  export, the manual (F1) and an About window. Bagheera Tags gets a "…"
  button, at the right of its tabs, with its manual (F1) and an About window.
  The manual is shown in the language of the application, or in English when
  there is none. The packages install the manuals and their pictures in
  share/bagheera/doc. The About windows of the four applications have new
  texts.
- Bagheera Search GUI shows its icon in its window and in the task manager:
  its window looked for an icon that does not exist, and its launcher claimed
  the windows of Bagheera Image Viewer (StartupWMClass=bagheeraview).
- Bagheera Search GUI: only the list of results grows when the window is made
  taller; the filters keep their height.
- The "Bagheera Image Viewer (X11)" launcher and its icon are no longer
  installed. The --x11 option of bagheeraview is kept, for the command line.
- The context menu of the tags in the Filter tab of Bagheera Image Viewer adds
  the tag to all the files shown, or only to the selected ones, or removes it
  from them. It asks before changing all the files shown.
- The quick tags menus of Bagheera Image Viewer can group the tags that the
  image does not have in submenus by their levels, after the five latest ones,
  which the keys 1 to 5 choose. It is off by default: uncheck "Plain tags" in
  the Quick tags tab of the settings to use it.
- Bagheera Image Viewer no longer crashes when an entry of the menu of a tag or
  of a thumbnail is chosen after the list has changed with the menu open.

Version 1.5.0
=============

- The "created" property of HAVING is now called "changed", with no alias:
  it was never the creation date, which Baloo does not keep, but the day
  of the last change of the file or of its attributes (its ctime: contents,
  name, permissions or tags). A search that still uses "created" finds
  nothing, without an error: write "changed" instead, also in the saved
  searches of the viewer and of Bagheera GUI.
- The help and the manuals of Bagheera Search now describe the dates as
  Baloo and HAVING compare them. In a Baloo query '==' is the same as '='
  (with "modified", '=' already finds the whole day), and a date is
  compared with the start of its day, so '>' also finds that day and '<='
  leaves it out. The dates of the metadata (ImageDateTime,
  PhotoDateTimeOriginal, CreationDate) have a time too, so '=' with a day
  never finds them: use '>=' and '<', or ':' in HAVING. --year, --month and
  --day filter by the modification date.
- New application, Bagheera Tags (bagheeratags): the tag editor of the
  viewer for the files given on the command line (paths or file:// URLs).
  The Tags tab edits the tags of the checked files and keeps the changes
  not applied yet; the Files tab lists the files, with check boxes, Select
  All/None, Invert Selection, Add Files... and Remove. Apply writes the
  changes, OK writes them and closes, and Cancel or Escape close without
  writing. It is the "tags" component (it requires "view"), with its
  desktop file, icon, Galician and Spanish translations and a Dolphin
  service menu: Edit Tags with Bagheera, at the top of the context menu.
- The tag tree of the viewer searches the tags in double quotes, keeping
  their spaces ('tags="Science Fiction"'), instead of changing the spaces
  to underscores.
- Bagheera Image Viewer is faster with large folders. The flat view sorts
  by keys that Qt compares itself: sorting or filtering 10,000 images takes
  0.06 s instead of 2.75 s, also on every change of the name filter or of
  the checked tags. The visible thumbnails are found from the first visible
  row instead of probing the whole view. With 10,000 images the longest
  freeze while the folder opens goes from more than 5 s to less than 1 s,
  and the scan takes about half the time.
- Faster thumbnails: new ones are encoded in the worker threads instead of
  one by one in the thread that writes the cache, cached ones are decoded
  with Pillow, which lets the window and the other threads run meanwhile,
  and the orientation of a PNG is read without decoding the image. All the
  thumbnails of a 10,000-image folder: 22 s instead of 30 s with an empty
  cache, and 15 s instead of 24 s with a full one.
- Tag editor of the viewer and of Bagheera Tags: the changes are applied to
  the tags each file has when it is saved, so the tags another program
  saved meanwhile are kept, and a file whose tags cannot be read is left
  as it is. Files whose tags do not change are not written, so their
  change date, their Baloo index and their "changed" day stay as they
  were. The files that could not be saved are listed in a message.
- The memory cache of thumbnails, when full, drops the thumbnails of the
  oldest image instead of a hundred of them, which then had to be read
  again from the disk cache.
- The folder watches are set up in a background thread: watching the
  subfolders of a slow or lost mount no longer freezes the window. The GPS
  indicator no longer checks the files from the window's thread either.
- Library searches find again the files whose names start or end with a
  space: the results lost those spaces.
- When Baloo is not available, saving tags logs one warning instead of
  printing one per file.
- The missing images of a layout are listed in a single warning, shown
  above the thumbnails window. When none is found, the last search that is
  not a layout opens instead.
- The region name dialog keeps in its history the tags created during the
  session, which Baloo indexes some time later.
- Bagheera Search spends less time on queries with many results: a result
  becomes a dictionary only when it is read, and the tags and comment
  words of a file are found without looking at all its terms.
- Bagheera GUI shows the results at once and then loads, in the
  background, the thumbnails of the rows on screen as the table scrolls,
  instead of reading the thumbnail of every result before showing any: 300
  results appear in 0.2 s instead of 2 to 5 s.
- Galician manual of the viewer and Spanish and Galician manuals of
  Bagheera Search. The Spanish manual of the viewer is now named with the
  "(español)" suffix.
- Manuals of Bagheera Tags in English, Spanish and Galician, with
  screenshots.
- Galician translation: "ficheiros" instead of "arquivos" in the menus and
  messages of the viewer that still used it.

Version 1.4.2
=============

- Bagheera Image Viewer no longer freezes while it loads the thumbnails of
  a folder: two threads reading images could block each other inside Qt,
  which with PySide6 6.12.1 happened on almost every start. Thumbnails are
  read by path, and the embedded preview of RAW files is decoded with
  Pillow.
- The suite can be installed in parts: BAGHEERA_COMPONENTS lists the
  components to install (search, gui, view), and the ones they need are
  added, for example "BAGHEERA_COMPONENTS=search,gui pip install ." for
  Bagheera Search and its GUI without the viewer. Without it every
  component is installed, as before. Bagheera Search no longer needs the
  viewer to find the aliases.
- Duplicates window: the Skip button has a drop-down menu with Undo
  (Backspace), which reverts the last action and can be repeated: a
  skipped pair is listed again, Keep Both and Keep Group stop ignoring the
  pairs, a trashed image is restored from the trash to its folder, an
  overwrite gets the renamed image its name back and restores the replaced
  one, and in review mode Remove from ignored ignores the pair again.
  Shift+click on Keep Both undoes any action. The window no longer
  closes when the last pair is resolved, so that action can be undone too.
- Bagheera Search reads only what a HAVING expression uses from the Baloo
  index, and the reads of a thread share a transaction: over 490,000
  images, "HAVING width>height" takes 6.5 s instead of 9.4 s.
- Search logic checked against a reference model of the documented rules,
  which found and fixed several errors: a property compared with another
  one whose value is 0 was taken as empty; repeated HAVING clauses are
  joined as wholes ("HAVING a OR b HAVING c" is "(a OR b) AND (c)"), also
  the HAVING of the search bar and the HAVING field of Bagheera GUI;
  conditions written one after another have the precedence of AND; an
  uppercase AND, OR or NOT out of place is a syntax error.
- '=' and '!=' compare numbers when both values are numbers, and a number
  sent to Baloo is written as Baloo reads it: "HAVING rating=05" finds the
  files rated 5.
- Baloo has no NOT: it looked for the word "not" instead of leaving files
  out. A query or subquery with NOT now stops with an error that suggests
  HAVING or AND NOT SUBQUERY, and Bagheera Image Viewer shows the errors of
  a search in a window and in the status bar instead of only in the
  terminal.
- Quoted texts are sent to Baloo as phrases, joined with "_", whatever the
  quotes: Baloo does not know single quotes ("generator:'Adobe Photoshop'"
  found nothing) and the search bar of the viewer lost the quotes with the
  Baloo search engine.
- A --directory written with "~" (quoted in a shell, or typed in a
  graphical interface) is expanded.
- The manuals explain the limits of Baloo and how HAVING and SUBQUERY get
  past them, and how to write phrases in a terminal and in the search bar.
  The help no longer says that quoted phrases do not work in user
  comments, and explains that HAVING compares tags by full path and words.
- The RPM requires hicolor-icon-theme, which owns the icon directories: the
  1.4.1 build failed on the Open Build Service without it.

Version 1.4.1
=============

- Region browser: a click on a tag of the tree only looks at the images
  with regions of that tag, instead of every image shown: with 40,000
  images, a click takes a few milliseconds instead of a quarter of a
  second (the first click builds the tag index and takes as long as
  before). The tag index follows the changes even while the region
  thumbnails are hidden.
- Region browser: grouped region views lay out their thumbnails in about
  60% of the time they took (about 0.7 s instead of 1.2 s for 80,000
  regions), and while the library is listed the regions found are added
  less often when laying them out takes long, so the interface stays
  responsive.
- Bagheera Search is faster: a search over 490,000 images takes about half
  the time, with or without HAVING (for example 7 s instead of 15 s for
  "type:Image HAVING tags:AI"). The Baloo wrapper returns its results
  without JSON and is built with optimizations, HAVING expressions are
  compiled once and compare faster, the index is read with direct lookups
  and the tags of the files are expanded once per set of tags. Combined
  subqueries no longer search a folder inside another selected folder
  again (0.4 s instead of 3.8 s in one search) and no longer parse
  HAVING once per folder. Searches without HAVING no longer build the
  HAVING grammar, which took most of a second.
- HAVING conditions that Baloo can look for itself are also sent to Baloo,
  so the expression is evaluated on far fewer files: a single tag word
  ("tags=AI"), and comparisons of rating, width and height with a number
  or of modified with a date, joined by AND. Over 490,000 images,
  "type:Image HAVING rating>=3" takes 0.1 s instead of 5.4 s and
  "HAVING tags=AI" 1 s instead of 7 s. Tags that are words of an alias,
  OR and NOT are still filtered only by Bagheera Search. An unquoted number
  or date in a HAVING clause is always a value, never the name of a
  property.
- Batch regions stores the recognized faces of an image in a single write
  of the recognition database, so it waits for the disk once per image
  instead of once per face.
- Searches in the viewer no longer check that every result exists before
  listing it. On slow mounts each check took about 4 ms: over 30 minutes
  for the 490,000 results of "type:Image". The scanner already skips the
  files that are gone when it opens them. Baloo no longer sorts the
  results by date either, unless the search asks for it with --sort or
  has a limit or an offset: the view sorts the images itself (a sixth of
  the time of the search).
- HAVING: "!=" and "!:" on tags match when no tag matches: "tags!=Urgent"
  used to keep the files tagged Urgent that had any other tag. Quoted
  values are always texts: 'tags="Location"' looks for that tag instead of
  comparing the tags with the Location property of the file (unquoted
  names still compare two properties, as in "width > height"). A full tag
  can be written with underscores instead of spaces, as the help says
  ("tags=Person/María_Callas"). A HAVING clause with a syntax error stops
  the search with an error instead of printing it among the results and
  finding nothing.
- Bagheera Search reads the tags, the rating and the comments of the files
  correctly from the Baloo index. When a tag or comment word was the
  beginning of the next one ("Juan" and "Juanito"), the index stores only
  the rest of the second, and the first was lost: the rating of every file
  with a comment was ignored ("HAVING rating>=3" found 183 of 2,679
  images in one index), some tags were missing (985 of 157,000 files) and
  the comment words came merged. The type of some files was also misread.
  HAVING clauses that do not use usercomment no longer split the comment
  words, so reading the tags and rating also takes less time.
- The date expressions can also be written in Galician and Spanish, in
  any language of the system: "MODIFICADO HOY", "MODIFICADO HAI 3 DÍAS",
  "MODIFICADO LA SEMANA PASADA", "MODIFICADO OS ÚLTIMOS SETE DÍAS"...
  Accents and articles are optional. The help in Galician and Spanish
  lists the expressions of each language.
- Number words (ONE to TWENTY) become numbers only inside a date
  expression: "One Direction MODIFIED TODAY" used to search for
  "1 Direction", and "tags=Ten MODIFIED LAST TWO DAYS" for the tag "10".
- "MODIFIED THIS DAY" and "MODIFIED LAST DAY", listed in the help, are
  understood instead of being searched as plain words.
- Search: the offset of a legacy library subquery applies to the whole
  search instead of to each folder, a search no longer changes the limit
  in the options it was given, and options without a limit return every
  result instead of none.
- Tag rename dialog: the search for the files of a tag works with tags
  that have an apostrophe, and it no longer slows down with many files.

Version 1.4.0
=============

- First release with an RPM package, built on build.opensuse.org for
  openSUSE Tumbleweed (x86_64). The libraries that openSUSE lacks or ships
  broken (faiss, mediapipe, face-recognition, imagehash) come inside the
  package, in a private folder that only Bagheera uses, so they never
  clash with the system packages of the same name.
- Aliases are not only for people: any tag can have them, such as the
  official and common names of a place (Kinkaku-ji and Rokuon-ji). The
  aliases of a level also apply to its subtags in HAVING clauses, as they
  already did in the queries sent to Baloo: if "Travel/Xapón" has the alias
  "Nihon", "tags=Nihon" finds the images tagged "Travel/Xapón/Kyoto". An
  alias still replaces a whole name, not a level of a path:
  'tags:"Travel/Nihon/Kyoto"' does not find them.
- Reverse image search no longer uploads the image to uguu.se: it failed
  for every engine whenever that host was down, and it left the image at a
  public address. The image now goes straight to each engine: Bing, TinEye
  and Yandex receive it from Bagheera, and Google Lens from the browser,
  through a local page that submits it. When some engines fail, the others
  still open and a message tells which ones failed.
- Library scopes: besides the full library, the settings can keep named
  scopes, each one with its own whitelist and blacklist. The
  active scope replaces the full library in duplicate detection, region
  scans, the region browser and similar image searches, so the work can be
  limited to a part of the images. The new "Library Scope" submenu of the
  main menu switches scopes at once, without restarting; work already
  running keeps the library it started with. The caches are shared by all
  the scopes. The manuals describe the library and the new options.
- The new Library tab of the settings gathers the library: its scopes,
  their folders and their visible tags (moved from the Duplicates and Tags
  tabs). Each scope decides the tags shown in the tag editor: it uses the
  filters of the full library (by default), adds its own to them, or uses
  only its own. Switching scopes updates the tag editor at once.
- The library settings are stored in a new layout ("library" and
  "library_scopes", with the folders as lists instead of comma separated
  text, so a folder name can hold a comma). The settings of older versions
  are migrated when loaded and their keys removed: older versions will not
  find the library folders nor the visible tags. Going back to an older
  version is not supported: if it is used to change the folders or the
  visible tags, those changes are discarded when this version is started
  again, which keeps the settings it had saved.
- The region browser no longer freezes the interface while a large library
  is listed (for example after switching scopes) with regions shown. Each
  batch of the walk rebuilt every row, so each one cost more than the
  previous; now the batches are added together and only their files are
  matched. The region view lays out its rows in batches and sizes them
  without reading each row, so tens of thousands of grouped regions no
  longer block it for seconds on every update.
- The region browser is faster with large libraries. Choosing a tag in the
  tree reuses the tags already resolved for the tree and no longer parses
  the region root settings for each region (about three times faster); the
  batches of a library being listed are merged without going through every
  row (four times faster at the end of a 40,000 image library). Accepting
  the settings only rebuilds the rows when the region root tags or the
  library change, changing the filters of the thumbnails no longer copies
  the library list, and renaming many files no longer searches the list
  once per file.
- New ``--library NAME`` option to start in a library scope (the name is
  matched ignoring case; an empty name is the full library). It only
  applies to that run: the saved active scope does not change unless
  another one is chosen during the session.
- The command line messages are translated. Those of ``--config-dir`` and
  ``--data-dir`` follow ``BAGHEERA_LANG`` or the system language, since
  they are shown before the configuration is read. ``--resolution``
  without a value reports the error instead of failing with an exception.
- New ``--config-dir`` and ``--data-dir`` options, and the matching
  ``BAGHEERA_CONFIG_DIR`` and ``BAGHEERA_DATA_DIR`` environment variables,
  choose the folders of the configuration and of the caches and data, so
  separate setups (for example with a smaller library) can be kept apart.
  The downloaded detection models stay in the default data folder and are
  shared. The tag alias tools of Bagheera Search follow the data folder too.
- The data folder follows ``XDG_DATA_HOME``. An existing
  ``~/.local/share/iserantes/bagheeraview`` folder keeps being used until
  the ``XDG_DATA_HOME`` one exists.
- Installed launchers must be reinstalled to use the new entry point
  (``bagheeraview.cli``); older ones still accept the options by starting
  the application again through it.
- Global shortcuts on a bare key, such as S to save the layout, no longer
  run while a tree view (such as the tag tree) has the focus: typing
  searches its rows and Home, End, the page keys and Delete move through
  it. Function keys and combinations with Ctrl, Alt or Meta still work.
- Clicking the filmstrip of the viewer no longer takes the keyboard focus,
  so the viewer keeps answering its shortcuts while the filmstrip is shown.
- Closing the context menu of a region that is not a face, without
  choosing an option, no longer reports that the region has no person
  recognition data.

Version 1.3.2
=============

- Search reports invalid Baloo responses and handles concurrent searches
  and disappearing files safely. The native wrapper also serializes its
  Baloo and metadata calls made directly from multiple threads.
- Library scans report inaccessible folders instead of presenting incomplete
  results as complete. GPS reads discard outdated results, and filesystem
  monitoring retains existing watches when a new watch cannot be added.
- Metadata editing reports read and write errors rather than silently saving
  partial changes; GPS removal also reports errors instead of claiming
  success. Exiv2 edits are prepared and checked on a temporary copy before
  updating the original inode, preserving hard links. The final in-place write
  is not atomic. Saving the metadata tab of the properties dialog only
  rewrites the values that were changed: XMP arrays such as keywords are no
  longer duplicated on every save, and empty values are no longer removed.
  MediaPipe models use pinned versions and SHA-256 checks;
  invalid existing models must be downloaded again.
- Cancelling a model download, or closing its settings dialog during a
  blocked network read or model validation, no longer waits for that operation.
  Abandoned reads cannot publish a model or hold its download lock.
  The settings dialog checks the installed models in the background, so
  opening it no longer waits for a model on slow storage.
- Similar-image searches preserve embeddings on unavailable storage, load
  only vectors in scope, and do not truncate large GPU result sets. An
  invalidated embedding cannot be replaced by an older in-flight inference.
  Existing vectors without a file-identity stamp, or with an outdated stamp,
  are regenerated on demand when needed; metadata changes can trigger this.
  Large similarity searches use the CPU directly rather than constructing
  and immediately discarding a GPU index.
  Repeated similar-image searches over an unchanged scope reuse their
  index instead of reading and indexing every vector again.
- Closing a properties dialog, image preloader, region index or map reader no
  longer waits for blocked image metadata reads; filmstrip file checks are
  also stoppable. Batch region detection can be cancelled during the initial
  and detector model validation, XMP reads and image reads for
  detection and face encodings, without waiting for a blocked file.
  Duplicate detection can stop during path resolution, file checks, hashing
  and color comparisons without committing partial results.
  Thumbnail workers can stop while opening or statting an image, and the
  filmstrip no longer repeatedly sorts all pending thumbnails on navigation.
  The filmstrip is virtualized: opening a folder of 100,000 images builds it
  in about a tenth of a second instead of several seconds.
  It loads the thumbnails near the current or visible image and keeps at
  most 96 MiB of them, instead of eventually holding every thumbnail.
  Checking pending and ignored pairs no longer holds the duplicate-cache lock
  during filesystem reads, and can be cancelled. Embedding cache invalidation
  no longer holds the duplicate-cache lock and can be cancelled while waiting
  for SQLite locks. Similarity searches can cancel blocked initial path and
  embedding-cache cleanup checks, file-identity checks, image reads and waits
  for SQLite locks; interrupted cache writes are rolled back.
  Abandoned filesystem calls and library walks are bounded; when the
  limit is reached, background tasks wait for a free slot and can still be
  cancelled, instead of failing. These stoppable calls reuse their threads,
  and scans open the images ahead of their workers, so scans of cached
  thumbnails are as fast as before and the viewer does not use more memory.
  Stepping through images with the filmstrip no longer starts a thread for
  every step, nor looks again for thumbnails not generated yet.
- Closing windows and dialogs, cancelling duplicate detection and quitting
  no longer wait indefinitely for background threads. A thread that does not
  stop within two seconds finishes on its own. If threads are still running
  ten seconds after quitting starts, the application exits without closing
  the databases they may be using; committed data is kept.
  Thumbnail generation and the filmstrip no longer start another thread
  while four earlier ones are still blocked on storage; they resume when
  one finishes.

Version 1.3.1
=============

- Bagheera now requires Python 3.13.
- Bagheera Image Viewer starts in sessions without ``XDG_CONFIG_HOME``.
- The duplicate manager follows the images renamed, moved or deleted in the
  application: their pending and ignored pairs keep the new paths, and those
  of deleted images are removed. Renaming many files at once with another
  program is much faster.
- Batch region detection shows the face to name in the right orientation in
  rotated photos.
- Clearing the thumbnail cache no longer crashes the application while
  regions or scans are being read.
- Changing folder or closing the application no longer freezes while a file
  is stuck on a slow or disconnected mount.
- Fixed a possible hang when the tag information was first read from two
  places at once.
- Maintenance removes the stale hashes from memory too.
- The screen saver stays inhibited while any viewer needs it.
- Faster thumbnail views with many rows or date groups, scans, file lists
  of open viewers, region browsing and batch region detection; the viewer
  reads the regions of the next image in the background, and Keep Group,
  Keep All and reviewing the ignored pairs in the duplicate manager no
  longer block the interface.
- The remaining interface texts are translated into Spanish and Galician.

Version 1.3.0
=============

- Added a Regions tab to the Browse sidebar that shows the regions stored in
  the images as thumbnails, by region type and tag, for the displayed images
  or the whole library; the region tree can be browsed with the keyboard.
- Added grouping of the thumbnails by region tags (Separate by Person, Pet,
  Body, Object or Landmark) and by the tags below any tag chosen in the tag
  tree (Separate by this tag).
- Added person aliases: other names of a person (a nickname, a former or
  stage name, the name in another script), with one of the names marked as
  the real name. Bagheera keeps them; they are not written to the images.
  They appear under their tag in the tag tree and the region browser, whose
  filters find any name ignoring case, accents and katakana versus hiragana;
  they can be used to name faces, and are edited from the tag menu and the
  tag information editor. Renaming a tag can keep the old name as an alias,
  and renaming onto an existing tag merges both.
- Added Person recognition maintenance to the Regions menu: it deletes, after
  confirmation, the reference faces whose image no longer exists. Renaming,
  moving or deleting images in the application keeps their reference faces
  up to date.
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
- Cache maintenance and hashes maintenance run in the background, with their
  progress in the status bar; they keep the entries of drives that are not
  mounted instead of deleting them, and no longer delay closing the
  application.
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
- BagheeraSearch and BagheeraGui find a person by any of their names: a
  ``tags`` term with an alias also searches the tags with that alias, and
  ``HAVING`` sees the aliases of the tags of each file. ``--no-aliases``
  searches the tags as written, and ``-v`` shows the expanded query.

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
