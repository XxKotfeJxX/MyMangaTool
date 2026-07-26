# MyMangaTool

A lightweight desktop image editor focused on manga production workflows.
MyMangaTool is built with Python and PySide6 and supports both common raster
images and layered PSD/PSB documents.

## Current capabilities

- open PNG, JPEG, PSD, and PSB files;
- inspect and manipulate layers;
- move, resize, and rotate content;
- rectangular selection with add, subtract, and intersect modes;
- zoom, fit-to-view, 100% view, and hand panning;
- Photoshop-compatible style and text experiments;
- export to PNG, JPEG, and PSD.

## Requirements

- Python 3.13+
- Windows, Linux, or macOS with a Qt-compatible desktop environment

## Setup

```bash
python -m venv .venv
python -m pip install -r requirements.txt
```

Activate the environment before installing dependencies. The package uses a
`src/` layout, so set `PYTHONPATH=src` when running directly:

```bash
python -m my_manga_tool
```

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py"
```

Headless environments should set `QT_QPA_PLATFORM=offscreen`.

## License

MIT. See [LICENSE](LICENSE).
