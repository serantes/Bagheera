#
# spec file for package Bagheera Suite
#
# Copyright (c) 2026 Ignacio Serantes
# License: GPL-3.0-or-later
#

# Build only for the default Python flavor (avoid duplicate installs per Python version)
%define pythons python3
# The only compiled artifact is a helper .so; no usable debuginfo is generated
%global debug_package %{nil}
# OBS forces __debug_package when the project enables debuginfo; without a
# -debuginfo subpackage the extracted .debug file would be left unpackaged
%global __debug_install_post %{nil}

# --- BUNDLED PYTHON LIBRARIES ---
# Wheels of libraries that openSUSE lacks or ships broken, installed in a
# private folder outside site-packages: only Bagheera puts it on sys.path
# (see src/bagheeraview/vendor.py), so they never clash with system packages.
%global vendordir %{_libdir}/bagheera/vendor
%global vendor_version 1
# Never announce what the private folder holds (python3.13dist(faiss-cpu),
# libfoo.so()...): a future system package must not see it as already
# provided. Its system needs are listed by hand under Requires.
%global __provides_exclude_from ^%{vendordir}/.*$
%global __requires_exclude_from ^%{vendordir}/.*$

Name:           bagheera
Version:        2.2.0~beta1
Release:        1
Summary:        Bagheera: Search Tool and Image Viewer for KDE/Baloo
License:        GPL-3.0-or-later
URL:            https://github.com/serantes/Bagheera
Source0:        %{name}-%{version}.tar.gz
# wheels/*.whl for cp313 x86_64, built with _packages.sh
Source1:        %{name}-vendor-%{vendor_version}.tar.gz
# The bundled wheels are built for x86_64 only
ExclusiveArch:  x86_64

# --- C++ / KF6 / Qt6 BUILD DEPENDENCIES (from setup.py) ---
BuildRequires:  gcc-c++
BuildRequires:  pkgconfig
BuildRequires:  kf6-baloo-devel
BuildRequires:  kf6-kfilemetadata-devel
BuildRequires:  kf6-kcoreaddons-devel
BuildRequires:  qt6-base-devel
# BuildRequires:  pkgconfig(Qt6Core)
# BuildRequires:  pkgconfig(KF6Baloo)
# BuildRequires:  pkgconfig(KF6FileMetadata)
# BuildRequires:  pkgconfig(KF6CoreAddons)

# --- PYTHON BUILD DEPENDENCIES (from pyproject.toml) ---
BuildRequires:  python-rpm-macros
BuildRequires:  python313-base
BuildRequires:  python313-pip
BuildRequires:  python313-wheel
BuildRequires:  python313-setuptools

# --- BASE RUNTIME DEPENDENCIES (from pyproject.toml) ---
Requires:       python313-exiv2
Requires:       python313-geopy
Requires:       python313-lmdb
Requires:       python313-numpy
Requires:       python313-Pillow
Requires:       python313-psutil
Requires:       python313-pyside6
Requires:       python313-dbus-python
Requires:       python313-gobject
Requires:       python313-requests
Requires:       python313-watchdog

# -- BUNDLED PACKAGES (not in openSUSE, or broken there) ---
# python313-faiss 1.15.1 is broken (SWIG 4.5.1: size_t TypeError, segfault)
Provides:       bundled(python3dist(absl-py)) = 2.4.0
Provides:       bundled(python3dist(face-recognition)) = 1.3.0
Provides:       bundled(python3dist(face-recognition-models)) = 0.3.0
Provides:       bundled(python3dist(faiss-cpu)) = 1.14.3
Provides:       bundled(python3dist(imagehash)) = 4.3.2
Provides:       bundled(python3dist(mediapipe)) = 0.10.35
# What the bundled wheels need from the system: their automatic requires are
# filtered out above, so keep this list in step with the wheels.
# faiss-cpu (its OpenBLAS and OpenMP come inside the wheel)
Requires:       python313-packaging
# imagehash
Requires:       python313-PyWavelets
Requires:       python313-scipy
# face-recognition
Requires:       python313-click
Requires:       python313-dlib
# mediapipe (cv2 and matplotlib are imported as soon as it loads)
Requires:       python313-certifi
Requires:       python313-flatbuffers
Requires:       python313-matplotlib
Requires:       python313-opencv
Requires:       python313-sounddevice
# Shared libraries the bundled .so files link to, besides glibc
Requires:       libEGL.so.1()(64bit)
Requires:       libGLESv2.so.2()(64bit)
Requires:       libgcc_s.so.1()(64bit)
Requires:       libstdc++.so.6()(64bit)
Requires:       libz.so.1()(64bit)

# Compiles the translation catalogs (po/*/*.po -> .mo)
BuildRequires:  gettext-tools

# System and desktop integration utilities
BuildRequires:  fdupes
BuildRequires:  update-desktop-files
# Owns /usr/share/icons/hicolor/*/apps, where the icons go
BuildRequires:  hicolor-icon-theme
Requires:       hicolor-icon-theme
# kde-open, with which the KRunner plugin opens the results
Requires:       kde-cli-tools6
# Opens the full searches of the KRunner plugin by default
Recommends:     dolphin

%description
Bagheera Suite is an advanced collection of tools including a search tool
and an image viewer optimized for KDE and Baloo.

%prep
%autosetup -p1
# Unpacks wheels/ next to the sources
%setup -q -T -D -a 1
# Stale local build artifact (duplicate libbaloo_wrapper.so); enable if the app does not load it
# rm -rf src/bagheerasearch/tools/baloo_wrapper/build

%build
# Build Python wheel (triggers CustomBuildPy/CustomBuildExt in setup.py, compiling libbaloo_wrapper.so via g++)
%pyproject_wheel

%install
%pyproject_install

# Bundled libraries: no network in OBS, so only the shipped wheels
python3.13 -m pip install --no-index --no-deps --no-compile \
    --target %{buildroot}%{vendordir} wheels/*.whl
# Console scripts of the wheels point at the build root and are not needed
rm -rf %{buildroot}%{vendordir}/bin
# face_recognition_models finds its models with pkg_resources, which
# setuptools no longer ships: look for them next to the module instead
frm=%{buildroot}%{vendordir}/face_recognition_models/__init__.py
grep -q '^from pkg_resources import resource_filename$' $frm
sed -i 's/^from pkg_resources import resource_filename$/import os\nresource_filename = lambda package, path: os.path.join(os.path.dirname(__file__), path)/' $frm
# The test suites of the wheels are never imported (one of mediapipe's is
# not valid Python)
python3.13 -m compileall -q -j0 -x '/tests?/' -s %{buildroot} -p / %{buildroot}%{vendordir}

# Remove duplicated files using hardlinks
%fdupes %{buildroot}%{python3_sitearch}
%fdupes %{buildroot}%{vendordir}

# Register and integrate .desktop launchers in KDE/GNOME
%suse_update_desktop_file -r bagheeraview Qt KDE Graphics Photography Viewer
%suse_update_desktop_file -r bagheeragui Utility System
%suse_update_desktop_file -r bagheeratags Utility System
%suse_update_desktop_file -r bagheeramanager Utility System

%files
%doc README.MD
%license LICENSE
%{_bindir}/bagheerasearch
%{_bindir}/bagheeragui
%{_bindir}/bagheeraview
%{_bindir}/bagheeratags
%{_bindir}/bagheeramanager
%{_bindir}/bagheera-runner
%{python3_sitearch}/bagheerasearch*
%{python3_sitearch}/bagheeraview*
%{python3_sitearch}/bagheeragui*
%{python3_sitearch}/bagheeratags*
%{python3_sitearch}/bagheerainfo*
%{python3_sitearch}/bagheeramanager*
%{python3_sitearch}/bagheerarunner*
%{python3_sitearch}/bagheera_suite-*-info/
%dir %{_libdir}/bagheera
%{vendordir}
%{_datadir}/applications/bagheeraview.desktop
%{_datadir}/applications/bagheeragui.desktop
%{_datadir}/applications/bagheeratags.desktop
%{_datadir}/applications/bagheeramanager.desktop
# Owned by kf6-filesystem, which nothing here pulls in
%dir %{_datadir}/krunner
%dir %{_datadir}/krunner/dbusplugins
%{_datadir}/krunner/dbusplugins/plasma-runner-bagheera.desktop
%{_datadir}/dbus-1/services/org.kde.runners.bagheera.service
# Shared with the other applications that add Dolphin service menus
%dir %{_datadir}/kio
%dir %{_datadir}/kio/servicemenus
%{_datadir}/kio/servicemenus/bagheeratags.desktop
%{_datadir}/icons/hicolor/*/apps/bagheeraview.*
%{_datadir}/icons/hicolor/*/apps/bagheeragui.*
%{_datadir}/icons/hicolor/*/apps/bagheeratags.*
%{_datadir}/icons/hicolor/*/apps/bagheeramanager.*
# User manuals and their pictures, shown by the Help menus
%{_datadir}/bagheera

%changelog
* Wed Dec 30 2026 Ignacio Serantes <kde@aynoa.net> - 2.1.0
- HAVING ignores the accents and compares numbers and tags as Baloo does.
- Searches warn about wrong names, impossible values and bad options.
- Faster searches, with and without HAVING, that use less memory.
- Bagheera GUI shows the thumbnails of the desktop, also of videos.
- Renaming a tag also renames it in the saved searches and layouts.
- The tag editor keeps the unsaved changes; the tag tree is faster.
- Bagheera Manager starts faster and no longer loses unsaved cards.
- Clear hashes keeps the ignored pairs of the duplicate manager.
- Duplicate detection goes on when some files change or cannot be read.
- Plugins and images of any site in the information of tags and people.
- Viewers act on the image shown and follow the changes made outside.
- Two viewers open at once keep the settings and bookmarks of each other.
- Fix memory leaks of the viewers, the thumbnails, the menus and dialogs.
- Remove the dependency on pyparsing.

* Thu Dec 24 2026 Ignacio Serantes <kde@aynoa.net> - 2.0.0
- New application Bagheera Manager: people, groups, albums and tags.
- New KRunner plugin that searches with Bagheera Search.
- All the applications share one configuration and one data folder.
- Searches find people, groups and albums by any of their names.
- Much faster searches with SUBQUERY and HAVING; new search properties.
- Query suggestions in Bagheera GUI and Bagheera View.
- Baloo information of a file, and a button to index it again.
- Compare two images; duplicate pairs are also compared by their pixels.
- Bookmark folders, folder navigation and grouped quick tags in the viewer.
- Smaller and faster thumbnail cache; faster load of known folders.
- The viewer keeps the changes made by other windows and programs.
- Backups of the names, bookmarks and settings in Bagheera Manager.
- Help menus with the user manuals, installed in share/bagheera/doc.
- Remove the X11 launcher and the option --subquery-indent.

* Thu Dec 10 2026 Ignacio Serantes <kde@aynoa.net> - 1.5.0
- New application Bagheera Tags, with a Dolphin service menu.
- The HAVING property "created" is now "changed", with no alias.
- Faster viewer with large folders: sorting, filtering and thumbnails.
- The tag editor keeps tags saved meanwhile and reports failed files.
- Folder watches and GPS checks no longer block the window.
- Bagheera GUI shows the results before loading their thumbnails.
- Galician viewer manual; Bagheera Search and Bagheera Tags manuals.

* Tue Dec 8 2026 Ignacio Serantes <kde@aynoa.net> - 1.4.2
- Install only some components with BAGHEERA_COMPONENTS.
- Fix the viewer freezing while it loads the thumbnails of a folder.
- Undo the last action in the duplicates window.
- Faster HAVING: read only what the expression uses from Baloo.
- Fix HAVING precedence, repeated clauses and numbers like "rating=05".
- Stop queries with NOT, which Baloo has not; show search errors.
- Send quoted texts to Baloo as phrases, also in single quotes.
- Expand "~" in --directory; document the limits of Baloo.
- Require hicolor-icon-theme, which owns the icon directories.

* Sat Dec 5 2026 Ignacio Serantes <kde@aynoa.net> - 1.4.1
- Faster region browser: tag clicks and grouped views.
- Faster Bagheera Search; HAVING conditions are also sent to Baloo.
- Read tags, ratings and comments right from Baloo's compressed terms.
- Viewer searches no longer check every result on disk or sort them.
- Date expressions also in Galician and Spanish.
- Fix "!=" and "!:" on tags, number words and MODIFIED THIS/LAST DAY.
- Batch regions stores the faces of an image in one database write.
- Fix legacy library subquery offsets and tags with an apostrophe on rename.

* Fri Dec 4 2026 Ignacio Serantes <kde@aynoa.net> - 1.4.0
- Add library scopes, the Library settings tab and the --library option.
- Add aliases for any tag, also applied to its subtags.
- Send reverse image searches straight to each engine.
- Add --config-dir and --data-dir; the data folder follows XDG_DATA_HOME.
- Faster region browser with large libraries.
- Bundle faiss, mediapipe and the other libraries openSUSE lacks.
- Keep shortcut keys in tree views and in the viewer with the filmstrip.
- Closing a region context menu without a choice no longer reports an error.

* Thu Dec 3 2026 Ignacio Serantes <kde@aynoa.net> - 1.3.2
- Report errors in searches, scans and metadata edits instead of hiding them.
- Never wait for blocked files or threads when closing or cancelling.
- Virtualized filmstrip with bounded thumbnail memory.
- Faster scans, similar-image searches and filmstrip navigation.

* Wed Dec 2 2026 Ignacio Serantes <kde@aynoa.net> - 1.3.1
- Require Python 3.13.
- Keep the duplicate cache up to date when files are renamed or deleted.
- Fix crashes and freezes when clearing the cache or stopping scans.
- Faster thumbnail views, scans, viewer and duplicate manager.

* Tue Dec 1 2026 Ignacio Serantes <kde@aynoa.net> - 1.3.0
- Add the region browser and grouping by region tags or by a chosen tag.
- Restore grouping, sort order and filters when navigating searches.
- Migrate translations to the KDE gettext standard.
- Never block the interface while listing the library folders.
- Add person aliases and a real name, also used by the searches.
- Add person recognition maintenance and keep reference faces up to date.
- Run cache and hashes maintenance in the background, sparing unmounted drives.

* Sat Nov 21 2026 Ignacio Serantes <kde@aynoa.net> - 1.2.0
- Add search navigation with history and Baloo tag selection.
- Add batch face and pet detection and region data removal.
- Add similar-image search and AI vector similarity for duplicate detection.
- Improve thumbnail, image loading and startup performance.

* Sat Nov 14 2026 Ignacio Serantes <kde@aynoa.net> - 1.1.0
- Add HAVING and SUBQUERY syntax and update the graphical applications.
- Improve desktop integration and GPU availability checks.

* Sun Nov 1 2026 Ignacio Serantes <kde@aynoa.net> - 1.0.0
- Initial release.
