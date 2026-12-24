"""
Bagheera Viewer: a image viewer with KDE/Baloo.
"""

__appname__ = "BagheeraView"
__version__ = "2.1.0-beta1"
__author__ = "Ignacio Serantes"
__email__ = "kde@aynoa.net"
__license__ = "GPLv3"
__status__ = "Development"
# "Prototype, Development, Alpha, Beta, Production, Stable, Deprecated"

__all__ = ["__version__"]

# Before any module imports a bundled library (faiss, mediapipe...).
from .vendor import add_vendor_path  # noqa: E402

add_vendor_path()
