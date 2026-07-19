from __future__ import annotations

from pathlib import Path
import unittest
from unittest.mock import patch

from my_manga_tool.config.paths import default_save_directory


class DefaultSaveDirectoryTests(unittest.TestCase):
    def test_uses_the_operating_system_download_location(self) -> None:
        system_downloads = r"D:\Profiles\Користувач\Завантаження"
        with patch(
            "my_manga_tool.config.paths.QStandardPaths.writableLocation",
            return_value=system_downloads,
        ):
            result = default_save_directory()

        self.assertEqual(Path(system_downloads) / "MyMangaSaves", result)

    def test_falls_back_to_system_documents_then_home(self) -> None:
        system_documents = r"E:\Мої документи"
        with patch(
            "my_manga_tool.config.paths.QStandardPaths.writableLocation",
            side_effect=["", system_documents],
        ):
            documents_result = default_save_directory()
        self.assertEqual(Path(system_documents) / "MyMangaSaves", documents_result)

        with (
            patch(
                "my_manga_tool.config.paths.QStandardPaths.writableLocation",
                side_effect=["", ""],
            ),
            patch("my_manga_tool.config.paths.Path.home", return_value=Path("C:/Fallback")),
        ):
            home_result = default_save_directory()
        self.assertEqual(Path("C:/Fallback/MyMangaSaves"), home_result)


if __name__ == "__main__":
    unittest.main()
