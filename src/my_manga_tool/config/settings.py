from __future__ import annotations

APP_NAME = "MyMangaTool"
WINDOW_MIN_WIDTH = 1120
WINDOW_MIN_HEIGHT = 700
WINDOW_DEFAULT_WIDTH = 1320
WINDOW_DEFAULT_HEIGHT = 840

PSD_EXTENSIONS = {".psd", ".psb"}

RASTER_EXTENSIONS = {
    ".bmp",
    ".cur",
    ".gif",
    ".icns",
    ".ico",
    ".jfif",
    ".jpeg",
    ".jpg",
    ".pbm",
    ".pdf",
    ".pgm",
    ".png",
    ".ppm",
    ".svg",
    ".svgz",
    ".tga",
    ".tif",
    ".tiff",
    ".wbmp",
    ".webp",
    ".xbm",
    ".xpm",
}

SUPPORTED_EXTENSIONS = tuple(sorted(RASTER_EXTENSIONS | PSD_EXTENSIONS))
