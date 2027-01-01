"""OpenStreetMap widget for viewing and editing photo locations.

This module owns the map tab UI, Leaflet page, and Qt WebEngine integration.
Coordinate parsing and online place-name lookup live in :mod:`geolocation`,
while reading and writing image GPS metadata remains in :mod:`metadatamanager`.
WebEngine is imported lazily when the map tab is activated to avoid starting
Chromium during application initialization.

When the map is clicked outside location-edit mode, the widget shows a
temporary location marker that can be copied to the selected photos. Clicking
that marker removes it without changing image metadata. Search and placeholder
navigation zoom to the one-kilometer radius only when the current view is
wider; GPS metadata updates preserve the current map view.
"""
import json
import logging
import os
import threading

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QInputDialog,
    QDialog, QDialogButtonBox, QListWidget, QLabel, QMessageBox, QRadioButton,
    QApplication
)
from PySide6.QtGui import QIcon, QDesktopServices
from PySide6.QtCore import (
    Signal, Slot, Qt, QTimer, QObject, QUrl, QFile, QIODevice, QEvent, QThread
)

from .metadatamanager import MetadataManager, HAVE_EXIV2
from .i18n import i18nc, i18ncp
from .utils import call_abandonable, stop_thread

logger = logging.getLogger(__name__)


class CoordinateSearchInput(QLineEdit):
    """Line edit that consumes Enter and requests a coordinate search."""

    search_requested = Signal()

    def event(self, event):
        if (event.type() == QEvent.Type.ShortcutOverride and
                event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            self.search_requested.emit()
            return
        super().keyPressEvent(event)


# ---------------------------------------------------------------------------
# GeoMapWidget
# ---------------------------------------------------------------------------

# WebEngine imports are deferred until the map tab is activated to avoid
# initializing Chromium during application startup.
# Do NOT import QWebEngineView at module level.
_HAVE_WEBENGINE = None  # None = not yet checked; True/False after first check
_QWebEngineView = None
_QWebChannel = None
_QWebEngineSettings = None


def _init_webengine():
    """Lazily import WebEngine modules. Safe to call multiple times."""
    global _HAVE_WEBENGINE, _QWebEngineView, _QWebChannel, _QWebEngineSettings
    if _HAVE_WEBENGINE is not None:
        return _HAVE_WEBENGINE
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView as _WEV
        from PySide6.QtWebChannel import QWebChannel as _WC
        from PySide6.QtWebEngineCore import QWebEngineSettings as _WES
        _QWebEngineView = _WEV
        _QWebChannel = _WC
        _QWebEngineSettings = _WES
        _HAVE_WEBENGINE = True
    except Exception:
        _HAVE_WEBENGINE = False
    return _HAVE_WEBENGINE


def _webchannel_script():
    """Read Qt's WebChannel client script for inline use in the map page."""
    resource = QFile(":/qtwebchannel/qwebchannel.js")
    if not resource.open(QIODevice.OpenModeFlag.ReadOnly):
        raise RuntimeError(
            "Could not read Qt WebChannel client script: "
            f"{resource.errorString()}")
    try:
        return bytes(resource.readAll()).decode("utf-8")
    finally:
        resource.close()


# Leaflet map HTML/JS template.  All external resources are loaded from CDN.
# Communication with Python uses Qt WebChannel (qt.webChannelTransport).
_MAP_HTML = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>Map</title>
<link rel="stylesheet"
      href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<style>
  html,body,#map{height:100%;margin:0;padding:0;background:#1a1a2e;}
  .leaflet-popup-content-wrapper{background:#2a2a4a;color:#e0e0ff;border:1px solid #4a4aaa;}
  .leaflet-popup-tip{background:#2a2a4a;}
  .leaflet-popup-content a{color:#88aaff;}
</style>
</head>
<body>
<div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"
        onerror='document.getElementById("map").textContent=__MAP_LOAD_FAILED__'></script>
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>
<script>
// worldCopyJump: the markers stay in sight when the map goes around the Earth.
var map = L.map('map', {zoomControl:true, attributionControl:true,
                        worldCopyJump:true})
           .setView([20,0], 2);

L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  maxZoom: 19
}).addTo(map);

var markers = [];
var editMode = false;
var bridge = null;

// Marker icons
var blueIcon = L.icon({
  iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png',
  iconRetinaUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png',
  shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
  iconSize:[25,41], iconAnchor:[12,41], popupAnchor:[1,-34], shadowSize:[41,41]
});

var redIcon = L.icon({
  iconUrl: 'https://raw.githubusercontent.com/pointhi/leaflet-color-markers/master/img/marker-icon-2x-red.png',
  shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
  iconSize:[25,41], iconAnchor:[12,41], popupAnchor:[1,-34], shadowSize:[41,41]
});

new QWebChannel(qt.webChannelTransport, function(channel) {
  bridge = channel.objects.bridge;
});

function clearMarkers() {
  markers.forEach(function(m){ map.removeLayer(m); });
  markers = [];
}

function showMarkers(data, preserveView) {
  // data: array of {path, name, lat, lon, selected}
  clearMarkers();
  var bounds = [];
  data.forEach(function(item) {
    var icon = item.selected ? redIcon : blueIcon;
    var title = item.datetime ? item.name + ' - ' + item.datetime : item.name;
    var m = L.marker([item.lat, item.lon], {icon: icon, title: title});
    var popup = document.createElement('b');
    popup.textContent = item.name;  // never parse file names as HTML
    m.bindPopup(popup);
    m.on('click', function() {
      if(bridge) bridge.markerClicked(item.path);
    });
    m.addTo(map);
    markers.push(m);
    bounds.push([item.lat, item.lon]);
  });
  if(preserveView) {
    return;
  }
  if(bounds.length === 1) {
    map.setView(bounds[0], Math.max(map.getZoom(), 13));
  } else if(bounds.length > 1) {
    map.fitBounds(bounds, {padding:[30,30], maxZoom:15});
  }
}

var searchMarker = null;
var searchCircle = null;
function clearPlaceholder(notifyBridge) {
  if(searchMarker) map.removeLayer(searchMarker);
  if(searchCircle) map.removeLayer(searchCircle);
  searchMarker = null;
  searchCircle = null;
  if(notifyBridge && bridge) bridge.placeholderCleared();
}

// Past the 180th meridian the map gives longitudes such as 190.
function wrapLongitude(lon) {
  return Math.abs(lon) > 180 ? ((lon + 180) % 360 + 360) % 360 - 180 : lon;
}

function showPlaceholder(lat, lon, notifyBridge) {
  clearPlaceholder(false);
  var location = [lat, lon];
  searchMarker = L.marker(location, {icon: blueIcon}).addTo(map);
  searchCircle = L.circle(location, {
    radius: 1000,
    color: '#ffcc33',
    fillColor: '#ffcc33',
    fillOpacity: 0.12,
    bubblingMouseEvents: false
  }).addTo(map);
  searchMarker.on('click', function() {
    clearPlaceholder(true);
  });
  searchCircle.on('click', function() {
    clearPlaceholder(true);
  });
  if(notifyBridge && bridge) bridge.placeholderSet(lat, wrapLongitude(lon));
  var currentBounds = map.getBounds();
  var visibleDiameter = currentBounds.getNorthEast().distanceTo(
    currentBounds.getSouthWest());
  var placeholderBounds = searchCircle.getBounds();
  var placeholderDiameter = placeholderBounds.getNorthEast().distanceTo(
    placeholderBounds.getSouthWest());
  if(visibleDiameter > placeholderDiameter) {
    map.fitBounds(placeholderBounds);
  } else {
    map.panTo(location);
  }
}

function showSearchResult(lat, lon) {
  showPlaceholder(lat, lon, false);
}

function showMapPlaceholder(lat, lon) {
  showPlaceholder(lat, lon, true);
}

function setEditMode(enabled) {
  editMode = enabled;
  map.getContainer().style.cursor = enabled ? 'crosshair' : '';
}

map.on('click', function(e) {
  if(editMode && bridge) {
    bridge.mapClicked(e.latlng.lat, wrapLongitude(e.latlng.lng));
    setEditMode(false);
  } else {
    showMapPlaceholder(e.latlng.lat, e.latlng.lng);
  }
});

map.on('contextmenu', function(e) {
  if(editMode) {
    setEditMode(false);
    if(bridge) bridge.editCancelled();
  }
});

window.addEventListener('resize', function() {
  map.invalidateSize({pan:false});
});
</script>
</body>
</html>
"""


class _MapBridge(QObject):
    """Qt/JS bridge object exposed via QWebChannel.

    Signals from JS to Python are handled here.
    """
    marker_clicked = Signal(str)   # path
    map_clicked = Signal(float, float)  # lat, lon
    edit_cancelled = Signal()
    placeholder_set = Signal(float, float)
    placeholder_cleared = Signal()

    @Slot(str)
    def markerClicked(self, path):
        self.marker_clicked.emit(path)

    @Slot(float, float)
    def mapClicked(self, lat, lon):
        self.map_clicked.emit(lat, lon)

    @Slot()
    def editCancelled(self):
        self.edit_cancelled.emit()

    @Slot(float, float)
    def placeholderSet(self, lat, lon):
        self.placeholder_set.emit(lat, lon)

    @Slot()
    def placeholderCleared(self):
        self.placeholder_cleared.emit()


def _gps_file_stamp(path):
    try:
        stat = os.stat(path)
        return stat.st_mtime_ns, stat.st_ctime_ns
    except OSError:
        return None


class _GpsReader(QThread):
    """Reads GPS coordinates and capture dates in the background."""
    # request id, preserve map view, {path: (coordinates, date, file stamp)}
    results_ready = Signal(int, bool, dict)
    read_failed = Signal(int, str)

    def __init__(self, paths, request, preserve_map_view):
        # No parent: deleting the widget must not destroy a running thread.
        super().__init__()
        self._paths = list(paths)
        self._request = request
        self._preserve = preserve_map_view
        self._cancelled = threading.Event()
        self._stop_event = threading.Event()

    def cancel(self):
        self._cancelled.set()

    def request_stop(self):
        self.cancel()
        self._stop_event.set()

    def stop(self):
        stop_thread(self)

    def run(self):
        paths = self._paths
        cancelled = self._cancelled

        def read(stopped, _progress):
            results = {}
            for path in paths:
                if stopped() or cancelled.is_set():
                    break
                stamp = _gps_file_stamp(path)
                coords, date = MetadataManager.read_gps_and_datetime(path)
                if stamp == _gps_file_stamp(path):
                    results[path] = (coords, date, stamp)
            return results

        try:
            completed, results = call_abandonable(
                read, self._stop_event.is_set, name="GpsMetadata")
            if completed and not self._cancelled.is_set():
                self.results_ready.emit(self._request, self._preserve, results)
        except Exception as error:
            logger.exception("Could not read GPS metadata")
            if not self._cancelled.is_set():
                self.read_failed.emit(self._request, str(error))


class GeoMapWidget(QWidget):
    """Sidebar tab widget that displays selected photos on an OpenStreetMap.

    Features:
    - Shows geolocated photos as Leaflet markers (free OpenStreetMap tiles).
    - Clicking a marker updates thumbnail selection in the main window.
    - "Open in Google Maps" button (free, no API key required).
    - Allows setting/editing GPS coordinates for non-geolocated photos.
    - Allows temporary map locations to be copied to selected photos.
    - Lazy refresh: only updates when the tab is active.

    Signals:
        selection_requested (list[str]): Emitted when the user clicks a marker
            on the map; carries a list of file paths to select.
    """

    selection_requested = Signal(list)
    geolocation_changed = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_active = False
        self._current_paths = []
        self._edit_paths = []    # paths being geolocated in edit mode
        self._gps_cache = {}     # path -> (lat, lon) or None, per refresh
        self._datetime_cache = {}  # path -> capture datetime or None
        self._cache_mtime = {}     # path -> (mtime, ctime) the caches belong to
        self._gps_reader = None
        self._gps_readers = set()  # running readers, kept alive until done
        self._gps_request = 0      # drops results of superseded reads
        self._gps_pending = None
        self._gps_rescan = None
        self.web_view = None     # set below if WebEngine is available
        self._bridge = None
        self._channel = None
        self._map_initialized = False
        self._map_loaded = False
        self._pending_coordinates = None
        self._search_result_coordinates = None
        self._geocoding_thread = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # ---- Toolbar ----
        tb = QHBoxLayout()
        tb.setSpacing(4)

        self.btn_googlemaps = QPushButton()
        self.btn_googlemaps.setIcon(QIcon.fromTheme("internet-web-browser"))
        self.btn_googlemaps.setToolTip(i18nc("@info:tooltip", "Open in Google Maps"))
        self.btn_googlemaps.setEnabled(False)
        self.btn_googlemaps.clicked.connect(self._open_google_maps)
        tb.addWidget(self.btn_googlemaps)

        self.btn_edit = QPushButton()
        self.btn_edit.setIcon(QIcon.fromTheme("document-edit"))
        self.btn_edit.setToolTip(i18nc("@info:tooltip", "Set / edit location"))
        self.btn_edit.setEnabled(False)
        self.btn_edit.clicked.connect(self._start_editing)
        tb.addWidget(self.btn_edit)

        self.btn_copy_location = QPushButton()
        self.btn_copy_location.setIcon(QIcon.fromTheme("edit-copy"))
        self.btn_copy_location.setToolTip(
            i18nc("@info:tooltip", "Copy a selected location to other photos"))
        self.btn_copy_location.setEnabled(False)
        self.btn_copy_location.clicked.connect(
            self._copy_location_to_selected)
        tb.addWidget(self.btn_copy_location)

        self.btn_clear = QPushButton()
        self.btn_clear.setIcon(QIcon.fromTheme("edit-delete"))
        self.btn_clear.setToolTip(i18nc("@info:tooltip", "Clear GPS location"))
        self.btn_clear.setEnabled(False)
        self.btn_clear.clicked.connect(self._clear_gps_location)
        tb.addWidget(self.btn_clear)

        layout.addLayout(tb)

        coordinate_row = QHBoxLayout()
        self.coordinate_input = CoordinateSearchInput(self)
        self.coordinate_input.setPlaceholderText(
            i18nc("@info:placeholder", "Coordinates, Plus Code, or place name"))
        self.coordinate_input.search_requested.connect(
            self._go_to_coordinates)
        coordinate_row.addWidget(self.coordinate_input, stretch=1)

        self.btn_go_to_coordinates = QPushButton(self)
        self.btn_go_to_coordinates.setIcon(
            QIcon.fromTheme("mark-location", QIcon.fromTheme("map-marker")))
        self.btn_go_to_coordinates.setToolTip(
            i18nc("@info:tooltip", "Center the map on these coordinates"))
        self.btn_go_to_coordinates.clicked.connect(self._go_to_coordinates)
        coordinate_row.addWidget(self.btn_go_to_coordinates)
        layout.addLayout(coordinate_row)

        # ---- Status label ----
        self.status_lbl = QLabel(i18nc("@label", "No photo selected."))
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: gray; font-style: italic; font-size: 11px;")
        layout.addWidget(self.status_lbl)

        # Keep the map area empty until the user opens this tab. QtWebEngine
        # starts Chromium during widget construction, which can crash startup
        # on some Linux systems even when the containing dock is hidden.
        self._map_layout = QVBoxLayout()
        self._map_layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self._map_layout, stretch=1)

        # ---- Ungeolocated list ----
        self.ungeo_lbl = QLabel()
        self.ungeo_lbl.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        self.ungeo_lbl.setWordWrap(True)
        self.ungeo_lbl.hide()
        layout.addWidget(self.ungeo_lbl)

    def _go_to_coordinates(self):
        """Find coordinates directly or resolve a place name with Nominatim."""
        from .geolocation import parse_coordinates, search_nominatim_async

        query = self.coordinate_input.text().strip()
        coordinates = parse_coordinates(query)
        if coordinates is None:
            if not query:
                self._show_geocoding_error(i18nc("@label", "No coordinates or place name found."))
                return
            if self._geocoding_thread is not None:
                return
            self.status_lbl.setText(i18nc("@label", "Searching for location…"))
            self.status_lbl.setStyleSheet(
                "color: gray; font-style: italic;")
            self.btn_go_to_coordinates.setEnabled(False)
            self._geocoding_thread = search_nominatim_async(
                query, self._on_nominatim_search_finished)
            return

        if self.web_view is None:
            return

        self._search_result_coordinates = coordinates
        self._update_buttons(
            sum(1 for _path, _coords in self._get_geolocated_paths()),
            len(self._current_paths))
        if not self._map_loaded:
            self._pending_coordinates = coordinates
            return

        self._center_map_at(*coordinates)
        self.status_lbl.setStyleSheet(
            "color: gray; font-style: italic; font-size: 11px;")

    def _on_nominatim_search_finished(self, query, coordinates, error):
        self._geocoding_thread = None
        self.btn_go_to_coordinates.setEnabled(True)

        if error:
            self._show_geocoding_error(
                i18nc("@info", "Location search failed: %1", error))
            return
        if coordinates is None:
            self._show_geocoding_error(i18nc("@info", "No matching location found."))
            return
        if self.web_view is None:
            return

        self._search_result_coordinates = coordinates
        self._update_buttons(
            sum(1 for _path, _coords in self._get_geolocated_paths()),
            len(self._current_paths))
        self.status_lbl.setText(query)
        self.status_lbl.setStyleSheet(
            "color: gray; font-style: italic; font-size: 11px;")
        if not self._map_loaded:
            self._pending_coordinates = coordinates
            return
        self._center_map_at(*coordinates)

    def _show_geocoding_error(self, message):
        self.status_lbl.setText(message)
        self.status_lbl.setStyleSheet(
            "color: #cc4444; font-style: italic;")

    def _center_map_at(self, lat, lon):
        if self.web_view is None or not self._map_loaded:
            return
        self._pending_coordinates = None
        self.web_view.page().runJavaScript(
            f"showSearchResult({lat}, {lon});")

    def _initialize_map(self):
        """Create the WebEngine view only when the map tab is first opened."""
        if self._map_initialized:
            return
        self._map_initialized = True

        if _init_webengine():
            self.web_view = _QWebEngineView()
            self.web_view.settings().setAttribute(
                _QWebEngineSettings.WebAttribute.JavascriptEnabled, True)

            self._channel = _QWebChannel(self.web_view.page())
            self._bridge = _MapBridge(self)
            self._channel.registerObject("bridge", self._bridge)
            self.web_view.page().setWebChannel(self._channel)

            webchannel_tag = (
                '<script src="qrc:///qtwebchannel/qwebchannel.js"></script>')
            if webchannel_tag not in _MAP_HTML:
                raise RuntimeError(
                    "Map HTML is missing the Qt WebChannel script tag.")
            html = _MAP_HTML.replace(
                webchannel_tag, f"<script>{_webchannel_script()}</script>")
            html = html.replace(
                "__MAP_LOAD_FAILED__", json.dumps(i18nc(
                    "@info",
                    "Map library could not be loaded. Check your internet connection.")))
            self.web_view.loadFinished.connect(self._on_map_load_finished)
            self.web_view.setHtml(html)
            self._map_layout.addWidget(self.web_view)
            # The page must be deleted before the WebEngine profile is
            # released at exit, otherwise Chromium may crash.
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self._teardown_web_view)

            self._bridge.marker_clicked.connect(self._on_marker_clicked)
            self._bridge.map_clicked.connect(self._on_map_clicked)
            self._bridge.edit_cancelled.connect(self._cancel_editing)
            self._bridge.placeholder_set.connect(
                self._on_placeholder_set)
            self._bridge.placeholder_cleared.connect(
                self._on_placeholder_cleared)
        else:
            fallback = QLabel(i18nc("@label", "Map requires PySide6-WebEngine (QtWebEngineWidgets)."))
            fallback.setAlignment(Qt.AlignCenter)
            fallback.setWordWrap(True)
            fallback.setStyleSheet("color: #cc8800; font-size: 13px; padding: 20px;")
            self._map_layout.addWidget(fallback)

    def _on_map_load_finished(self, success):
        self._map_loaded = success
        if success and self._pending_coordinates is not None:
            self._center_map_at(*self._pending_coordinates)
        if success and self._is_active:
            self._invalidate_map_size()
            self._do_refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self._invalidate_map_size()

    def _invalidate_map_size(self):
        if self.web_view is not None and self._map_loaded:
            QTimer.singleShot(0, self._run_invalidate_size)

    def _run_invalidate_size(self):
        if self.web_view is not None and self._map_loaded:
            self.web_view.page().runJavaScript(
                "map.invalidateSize({pan:false});")

    def _teardown_web_view(self):
        """Deletes the web view and its page before the profile goes away."""
        view = self.web_view
        if view is None:
            return
        self.web_view = None
        self._map_loaded = False
        try:
            view.stop()
            self._map_layout.removeWidget(view)
            view.deleteLater()  # also deletes its default page (a child)
        except RuntimeError:  # already deleted by Qt
            pass
        self._channel = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def is_active(self) -> bool:
        return self._is_active

    def set_active(self, active: bool):
        """Called by the main window when this tab is shown or hidden."""
        self._is_active = active
        if active:
            self.initialize_if_ready()

    def initialize_if_ready(self):
        """Initialize the map when the main window is ready and not scanning."""
        if not self._is_active:
            return

        parent = self.parentWidget()
        while parent is not None:
            if not getattr(parent, "_map_startup_ready", True):
                return
            if getattr(parent, "_is_loading", False):
                return
            parent = parent.parentWidget()

        self._initialize_map()
        self.refresh(self._current_paths)

    def refresh(self, selected_paths: list):
        """Refreshes the map with the given list of selected file paths.

        This is a no-op if the tab is not currently active.
        """
        paths = list(selected_paths)
        if paths != self._current_paths:
            self._gps_request += 1
            if self._gps_reader is not None:
                self._gps_reader.cancel()
        self._current_paths = paths
        if not self._is_active:
            return
        self._do_refresh()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _do_refresh(self, preserve_map_view=False):
        """Actually performs the map refresh (reads GPS, updates JS markers)."""
        paths = self._current_paths
        if not paths:
            self._gps_rescan = None
            self.status_lbl.setText(i18nc("@label", "No photo selected."))
            self._update_buttons(geolocated_count=0, total=0)
            self.ungeo_lbl.hide()
            if self.web_view is not None and self._map_loaded:
                self.web_view.page().runJavaScript("clearMarkers();")
            return

        # Drop cache entries of files changed since they were read
        changed = False
        for path in paths:
            mtime = _gps_file_stamp(path)
            if path not in self._cache_mtime:
                self._cache_mtime[path] = mtime
            elif self._cache_mtime[path] != mtime:
                self._gps_cache.pop(path, None)
                self._datetime_cache.pop(path, None)
                self._cache_mtime[path] = mtime
                changed = True
        if changed:
            self._gps_request += 1

        # EXIF reads are slow for big selections: do them off the GUI thread
        missing = [path for path in paths if path not in self._gps_cache]
        if missing:
            if self._gps_reader is not None:
                if self._gps_pending != (self._gps_request, tuple(missing)):
                    self._gps_reader.cancel()
                    self._gps_rescan = bool(preserve_map_view)
                return
            self._gps_request += 1
            request = self._gps_request
            self._gps_pending = (request, tuple(missing))
            reader = _GpsReader(missing, request, bool(preserve_map_view))
            self._gps_reader = reader
            reader.results_ready.connect(self._on_gps_read)
            reader.read_failed.connect(self._on_gps_read_failed)
            self._gps_readers.add(reader)
            reader.finished.connect(self._on_gps_reader_finished)
            reader.finished.connect(reader.deleteLater)
            self.status_lbl.setText(i18nc("@label", "Reading GPS data…"))
            reader.start()
            return
        self._gps_rescan = None
        self._render_markers(paths, preserve_map_view)

    def _remember_written_gps(self, path, coords):
        """Caches coordinates we just wrote, so no re-read is needed."""
        self._gps_request += 1
        if self._gps_reader is not None:
            self._gps_reader.cancel()
        self._gps_cache[path] = coords
        self._cache_mtime[path] = _gps_file_stamp(path)

    def _on_gps_read(self, request, preserve_map_view, results):
        if self._gps_pending is not None and self._gps_pending[0] == request:
            self._gps_pending = None
        if request != self._gps_request:
            return  # a newer selection is being read
        for path, (coords, dt, stamp) in results.items():
            if _gps_file_stamp(path) == stamp:
                self._gps_cache[path] = coords
                self._datetime_cache[path] = dt
                self._cache_mtime[path] = stamp
        paths = self._current_paths
        if all(path in self._gps_cache for path in paths):
            self._render_markers(paths, preserve_map_view)
        else:
            self._do_refresh(preserve_map_view)

    def _on_gps_read_failed(self, request, error):
        if self._gps_pending is not None and self._gps_pending[0] == request:
            self._gps_pending = None
        if request == self._gps_request:
            self.status_lbl.setText(i18nc("@info:status", "Could not read GPS data: %1", error))

    @Slot()
    def _on_gps_reader_finished(self):
        reader = self.sender()
        self._gps_readers.discard(reader)
        if reader is not self._gps_reader:
            return
        self._gps_reader = None
        self._gps_pending = None
        rescan, self._gps_rescan = self._gps_rescan, None
        if rescan is not None and self._is_active:
            self._do_refresh(rescan)

    def stop(self):
        """Stop the GPS reader without waiting for blocked filesystem I/O."""
        self._is_active = False
        self._gps_request += 1
        self._gps_rescan = None
        if self._gps_reader is not None:
            self._gps_reader.stop()

    def _render_markers(self, paths, preserve_map_view):
        """Updates labels, buttons and JS markers from the caches."""
        gps_data = []
        ungeolocated = []
        for path in paths:
            coords = self._gps_cache.get(path)
            if coords:
                if path not in self._datetime_cache:
                    # Coordinates cached by other code paths (e.g. edits)
                    self._datetime_cache[path] = MetadataManager.read_datetime(
                        path)
                gps_data.append({
                    "path": path,
                    "name": os.path.basename(path),
                    "datetime": self._datetime_cache[path],
                    "lat": coords[0],
                    "lon": coords[1],
                    "selected": True,
                })
            else:
                ungeolocated.append(os.path.basename(path))

        geolocated_count = len(gps_data)
        self._update_buttons(geolocated_count, len(paths))

        if geolocated_count == 0:
            self.status_lbl.setText(i18nc("@label", "No selected photo has GPS data."))
        else:
            self.status_lbl.setText(i18ncp(
                "@label %1 photos with GPS data out of %2",
                "%1 of %2 photo has GPS data.",
                "%1 of %2 photos have GPS data.", geolocated_count, len(paths)))

        # Show ungeolocated names
        if ungeolocated:
            self.ungeo_lbl.setText(
                i18nc("@label", "Photos without GPS (%1):", len(ungeolocated)) +
                " " + ", ".join(ungeolocated[:8]) +
                (" …" if len(ungeolocated) > 8 else ""))
            self.ungeo_lbl.show()
        else:
            self.ungeo_lbl.hide()

        # Update JS map
        if self.web_view is not None and self._map_loaded:
            import json as _json
            js_data = _json.dumps(gps_data)
            preserve_view = "true" if preserve_map_view else "false"
            self.web_view.page().runJavaScript(
                f"showMarkers({js_data}, {preserve_view});")

    def _update_buttons(self, geolocated_count: int, total: int):
        """Enables/disables toolbar buttons based on current selection."""
        has_geo = geolocated_count > 0
        has_selection = total > 0

        # A temporary map placeholder can also be opened in Google Maps.
        has_google_maps_source = (
            has_geo or self._search_result_coordinates is not None)
        self.btn_googlemaps.setEnabled(has_google_maps_source)
        # Edit: a map click assigns the point to every selected photo.
        self.btn_edit.setEnabled(has_selection and HAVE_EXIV2)
        has_copy_source = (
            has_geo or self._search_result_coordinates is not None)
        self.btn_copy_location.setEnabled(
            has_selection and has_copy_source and HAVE_EXIV2 and
            (total > 1 or self._search_result_coordinates is not None))
        # Clear: enabled for single geolocated photo
        self.btn_clear.setEnabled(total == 1 and geolocated_count == 1
                                  and HAVE_EXIV2)

    def _open_google_maps(self):
        """Open a photo location or temporary map placeholder in Google Maps."""
        locations = self._get_geolocated_paths()
        if self._search_result_coordinates is not None:
            locations.insert(0, (None, self._search_result_coordinates))
        if not locations:
            return

        distinct_coordinates = {tuple(coords) for _path, coords in locations}
        location_index = 0
        if len(distinct_coordinates) > 1:
            choices = []
            for path, (lat, lon) in locations:
                if path is None:
                    label = i18nc("@label", "Searched coordinates — %1, %2", format(lat, ".6f"), format(lon, ".6f"))
                else:
                    label = (
                        f"{os.path.basename(path)} — {lat:.6f}, {lon:.6f}")
                choices.append(label)
            selected, accepted = QInputDialog.getItem(
                self, i18nc("@title:window", "Choose location"),
                i18nc("@label:listbox", "Choose the photo location to open in Google Maps:"), choices,
                0, False)
            if not accepted:
                return
            location_index = choices.index(selected)

        lat, lon = locations[location_index][1]
        url = QUrl(f"https://maps.google.com/?q={lat},{lon}")
        QDesktopServices.openUrl(url)

    def _get_geolocated_paths(self):
        """Returns selected paths with known GPS coordinates, reading cache misses."""
        locations = []
        for path in self._current_paths:
            if path not in self._gps_cache:
                self._gps_cache[path] = MetadataManager.read_gps(path)
            coords = self._gps_cache[path]
            if coords:
                locations.append((path, coords))
        return locations

    def _choose_copy_location(self, locations, ungeolocated_count):
        """Shows source-location and target-scope choices before copying."""
        dialog = QDialog(self)
        dialog.setWindowTitle(i18nc("@title:window", "Copy location"))
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(i18nc("@label", "Choose the location to copy:"), dialog))

        distinct_coordinates = {tuple(coords) for _path, coords in locations}
        location_list = None
        if len(distinct_coordinates) > 1:
            location_list = QListWidget(dialog)
            for path, (lat, lon) in locations:
                if path is None:
                    label = i18nc("@label", "Searched coordinates — %1, %2", format(lat, ".6f"), format(lon, ".6f"))
                else:
                    label = (
                        f"{os.path.basename(path)} — {lat:.6f}, {lon:.6f}")
                location_list.addItem(label)
            location_list.setCurrentRow(0)
            layout.addWidget(location_list)

        all_radio = QRadioButton(
            i18nc("@option:radio", "All selected photos (%1)", len(self._current_paths)),
            dialog)
        ungeolocated_radio = QRadioButton(
            i18nc("@option:radio", "Only photos without a location (%1)", ungeolocated_count), dialog)
        ungeolocated_radio.setEnabled(ungeolocated_count > 0)
        if ungeolocated_count:
            ungeolocated_radio.setChecked(True)
        else:
            all_radio.setChecked(True)
        layout.addWidget(all_radio)
        layout.addWidget(ungeolocated_radio)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel, parent=dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None

        location_index = location_list.currentRow() if location_list else 0
        if location_index < 0:
            return None
        return locations[location_index][1], all_radio.isChecked()

    def _copy_location_to_selected(self):
        """Copies one selected GPS location to all or ungeolocated selections."""
        locations = self._get_geolocated_paths()
        if self._search_result_coordinates is not None:
            locations.insert(0, (None, self._search_result_coordinates))
        if not locations or not HAVE_EXIV2:
            return

        ungeolocated = [
            path for path in self._current_paths
            if self._gps_cache.get(path) is None
        ]
        choice = self._choose_copy_location(locations, len(ungeolocated))
        if choice is None:
            return
        coords, copy_to_all = choice
        targets = self._current_paths if copy_to_all else ungeolocated

        errors = []
        copied_count = 0
        updated_paths = []
        for path in targets:
            try:
                MetadataManager.write_gps(path, *coords)
            except Exception as exc:
                errors.append((path, exc))
            else:
                self._remember_written_gps(path, tuple(coords))
                copied_count += 1
                updated_paths.append(path)

        if updated_paths:
            self.geolocation_changed.emit(updated_paths)
        self._do_refresh(preserve_map_view=True)
        if errors:
            path, error = errors[0]
            self.status_lbl.setText(
                i18nc("@info", "Could not write GPS data: %1", f"{os.path.basename(path)}: {error}"))
            self.status_lbl.setStyleSheet(
                "color: #cc4444; font-style: italic;")
        else:
            self.status_lbl.setText(
                i18nc("@info:status", "Location copied to %1 photo(s).", copied_count))
            self.status_lbl.setStyleSheet(
                "color: gray; font-style: italic; font-size: 11px;")

    @Slot(float, float)
    def _on_placeholder_set(self, lat: float, lon: float):
        """Store a temporary map location for copying to selected photos."""
        self._search_result_coordinates = (lat, lon)
        self._update_buttons(
            sum(1 for _path, _coords in self._get_geolocated_paths()),
            len(self._current_paths))

    @Slot()
    def _on_placeholder_cleared(self):
        """Forget a temporary map location and update the copy control."""
        self._search_result_coordinates = None
        self._update_buttons(
            sum(1 for _path, _coords in self._get_geolocated_paths()),
            len(self._current_paths))

    def _start_editing(self):
        """Enters editing mode: the next map click sets the GPS location."""
        if not self._current_paths:
            return
        self._edit_paths = list(self._current_paths)
        self.status_lbl.setText(i18nc("@label", "Editing location — click to confirm, right-click to cancel."))
        self.btn_edit.setEnabled(False)
        if self.web_view is not None:
            self.web_view.page().runJavaScript("setEditMode(true);")

    def _cancel_editing(self):
        """Cancels editing mode without changing any data."""
        self._edit_paths = []
        self._do_refresh(preserve_map_view=True)

    @Slot(str)
    def _on_marker_clicked(self, path: str):
        """Called from JS when the user clicks a map marker."""
        if path:
            self.selection_requested.emit([path])

    @Slot(float, float)
    def _on_map_clicked(self, lat: float, lon: float):
        """Called from JS when the user clicks the map in edit mode."""
        paths = self._edit_paths
        self._edit_paths = []
        if not paths:
            return

        errors = []
        updated_paths = []
        for path in paths:
            try:
                MetadataManager.write_gps(path, lat, lon)
            except Exception as exc:
                errors.append((path, exc))
            else:
                self._remember_written_gps(path, (lat, lon))
                updated_paths.append(path)

        if updated_paths:
            self.geolocation_changed.emit(updated_paths)
        self._do_refresh(preserve_map_view=True)
        if errors:
            path, error = errors[0]
            self.status_lbl.setText(i18nc("@info", "Could not write GPS data: %1", f"{os.path.basename(path)}: {error}"))
            self.status_lbl.setStyleSheet("color: #cc4444; font-style: italic;")
        else:
            self.status_lbl.setText(
                i18nc("@label", "Location assigned to %1 photo(s).", len(paths) - len(errors)))
            self.status_lbl.setStyleSheet(
                "color: gray; font-style: italic; font-size: 11px;")

    def _ask_clear_place_names(self, place_names):
        """Asks whether to remove the names of the place with the location.

        Returns:
            bool | None: True to remove them, False to keep them, or None when
            the user cancels.
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(i18nc("@title:window", "Clear GPS location"))
        # The names come from the file: never show them as HTML.
        box.setTextFormat(Qt.PlainText)
        box.setText(i18nc(
            "@info", "The photo also has the names of the place:\n%1\n\nDo you want to remove them too?",
            ", ".join(place_names)))
        remove = box.addButton(
            i18nc("@action:button", "Remove Location and Names"), QMessageBox.AcceptRole)
        keep = box.addButton(
            i18nc("@action:button", "Remove Only the Location"), QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(keep)
        box.exec()
        if box.clickedButton() is remove:
            return True
        return False if box.clickedButton() is keep else None

    def _clear_gps_location(self):
        """Removes the GPS location from the single selected photo."""
        if not self._current_paths:
            return
        path = self._current_paths[0]
        place_names = MetadataManager.read_place_names(path)
        clear_names = False
        if place_names:
            clear_names = self._ask_clear_place_names(place_names)
            if clear_names is None:
                return
        try:
            MetadataManager.clear_gps(path, place_names=clear_names)
            self._remember_written_gps(path, None)
            self.geolocation_changed.emit([path])
            self._do_refresh(preserve_map_view=True)
        except Exception as e:
            self.status_lbl.setText(i18nc("@info", "Could not write GPS data: %1", str(e)))
