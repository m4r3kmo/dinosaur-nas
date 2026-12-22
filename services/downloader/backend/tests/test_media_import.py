import errno
import os
import sqlite3
import unittest
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

import media_import
from media_import import (
    _publish_file,
    build_destination,
    migrate,
    normalize_movie_title,
    normalize_series_title,
    process_import,
    sanitize_title,
)


class MediaImportTests(unittest.TestCase):

    def test_release_title(self):
        self.assertEqual(
            normalize_series_title(
                "The.Lord.of.the.Rings.The.Rings.of.Power."
                "S03E04.CZ-EN dabing.2160p.WEB-DL.DV.HDR.H.265-"
            ),
            "The Lord of the Rings The Rings of Power",
        )

    def test_short_release_title(self):
        self.assertEqual(
            normalize_series_title(
                "The Rings of Power S03E06 4K"
            ),
            "The Rings of Power",
        )

    def test_clean_title(self):
        self.assertEqual(
            normalize_series_title(
                "The Rings of Power (2022)"
            ),
            "The Rings of Power (2022)",
        )

    def test_series_destination(self):
        self.assertEqual(
            build_destination(
                filename="episode.mkv",
                library="series",
                title="The Rings of Power S03E06 4K",
                season=3,
                episode=6,
            ),
            "series/The Rings of Power/Season 03/"
            "The Rings of Power S03E06.mkv",
        )

    def test_movie_destination(self):
        self.assertEqual(
            build_destination(
                filename="movie.mkv",
                library="movies",
                title="The Mask (1994)",
            ),
            "movies/The Mask (1994)/The Mask (1994).mkv",
        )

    def test_download_destination(self):
        self.assertIsNone(
            build_destination(
                filename="video.mkv",
                library="downloads",
            )
        )

    def test_movie_release_titles(self):
        cases = [
            (
                "Mumie - The Mummy (1999) UHD 4K HDR10 H265",
                "Mumie - The Mummy (1999)",
            ),
            (
                "Odyssea - The Odyssey (2026)(CZEN)",
                "Odyssea - The Odyssey (2026)",
            ),
            (
                "The.Matrix.1999.2160p.BluRay.x265",
                "The Matrix 1999",
            ),
        ]

        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(
                    normalize_movie_title(source),
                    expected,
                )

    def test_movie_title_preserved(self):
        for title in (
            "1917",
            "Blade Runner 2049",
            "Mortal Kombat II",
            "The Mask (1994)",
            "Mr. Nobody (2009)",
        ):
            with self.subTest(title=title):
                self.assertEqual(
                    normalize_movie_title(title),
                    title,
                )

    def test_normalized_movie_destination(self):
        self.assertEqual(
            build_destination(
                filename="movie.mkv",
                library="movies",
                title="The Mummy (1999) UHD 4K HDR10",
            ),
            "movies/The Mummy (1999)/The Mummy (1999).mkv",
        )

    def test_unsafe_title(self):
        for unsafe in (
            "../unsafe",
            "movies/evil",
            "movies\\evil",
            ".",
            "..",
            "...",
            ":::",
            "???",
            "bad\x00title",
            "bad\ntitle",
        ):
            with self.subTest(unsafe=unsafe):
                with self.assertRaises(ValueError):
                    normalize_series_title(unsafe)
                with self.assertRaises(ValueError):
                    normalize_movie_title(unsafe)

    def test_movie_and_series_punctuation_sanitized(self):
        cases = [
            (
                "Home Alone 2: Lost in New York (1992)",
                "Home Alone 2 - Lost in New York (1992)",
            ),
            (
                "Sám doma 2: Ztracen v New Yorku (1992)",
                "Sám doma 2 - Ztracen v New Yorku (1992)",
            ),
            (
                "Who Framed Roger Rabbit? (1988)",
                "Who Framed Roger Rabbit (1988)",
            ),
            (
                "What If...? (2021)",
                "What If... (2021)",
            ),
            (
                "What If...?",
                "What If",
            ),
            (
                "Monsters, Inc.",
                "Monsters, Inc",
            ),
            (
                'The "Burbs" (1989)',
                "The Burbs (1989)",
            ),
            (
                "M*A*S*H (1972)",
                "MASH (1972)",
            ),
            (
                "Spider-Man: No Way Home (2021)",
                "Spider-Man - No Way Home (2021)",
            ),
            (
                "Title: - Subtitle",
                "Title - Subtitle",
            ),
            (
                "Title: .",
                "Title",
            ),
        ]

        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(sanitize_title(raw), expected)
                self.assertEqual(normalize_movie_title(raw), expected)

        self.assertEqual(
            build_destination(
                filename="movie.mkv",
                library="movies",
                title="Home Alone 2: Lost in New York (1992)",
            ),
            "movies/Home Alone 2 - Lost in New York (1992)/"
            "Home Alone 2 - Lost in New York (1992).mkv",
        )

        with TemporaryDirectory() as directory:
            root = Path(directory)
            existing = "The Lord of the Rings - The Rings of Power (2022)"
            (root / existing).mkdir()

            self.assertEqual(
                build_destination(
                    filename="episode.mkv",
                    library="series",
                    title="The Lord of the Rings: The Rings of Power (2022)",
                    season=2,
                    episode=3,
                    series_root=root,
                ),
                f"series/{existing}/Season 02/{existing} S02E03.mkv",
            )


    def test_existing_series_matching(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            title = "The Lord of the Rings - The Rings of Power (2022)"
            (root / title).mkdir()

            self.assertEqual(
                build_destination(
                    filename="episode.mkv",
                    library="series",
                    title="The.Lord.of.the.Rings.The.Rings.of.Power.S03E07",
                    season=3,
                    episode=7,
                    series_root=root,
                ),
                f"series/{title}/Season 03/{title} S03E07.mkv",
            )

    def test_different_series_year(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Example Show (2022)").mkdir()

            self.assertEqual(
                build_destination(
                    filename="episode.mkv",
                    library="series",
                    title="Example Show (2024)",
                    season=1,
                    episode=1,
                    series_root=root,
                ),
                "series/Example Show (2024)/Season 01/"
                "Example Show (2024) S01E01.mkv",
            )

    def test_ambiguous_series_matching(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)

            for year in (2022, 2024):
                (root / f"Example Show ({year})").mkdir()

            with self.assertRaisesRegex(ValueError, "Multiple"):
                build_destination(
                    filename="episode.mkv",
                    library="series",
                    title="Example Show",
                    season=1,
                    episode=1,
                    series_root=root,
                )

    def test_series_language_tags_stripped_and_diacritics_matched(self):
        self.assertEqual(
            normalize_series_title("Země Gangů CZdab S01E02.mkv"),
            "Země Gangů",
        )
        self.assertEqual(
            normalize_series_title("Země Gangů (CZ-EN dabing) 1080p"),
            "Země Gangů",
        )

        with TemporaryDirectory() as directory:
            root = Path(directory)
            existing = "Země gangů"
            (root / existing).mkdir()

            for raw in (
                "Země Gangů CZdab S01E02",
                "Zeme gangu CZdab S01E10",
                "Zeme.gangu.1080p.CZ.dabing.S01E05",
            ):
                with self.subTest(raw=raw):
                    self.assertEqual(
                        build_destination(
                            filename="episode.mkv",
                            library="series",
                            title=raw,
                            season=1,
                            episode=2,
                            series_root=root,
                        ),
                        f"series/{existing}/Season 01/{existing} S01E02.mkv",
                    )


class CrossDevicePublishTests(unittest.TestCase):

    def _make_db(self, db_path):
        @contextmanager
        def connect():
            con = sqlite3.connect(db_path)
            con.row_factory = sqlite3.Row
            try:
                yield con
                con.commit()
            finally:
                con.close()

        with connect() as db:
            db.execute("""
                CREATE TABLE downloads (
                    id TEXT PRIMARY KEY,
                    filename TEXT,
                    size INTEGER,
                    status TEXT,
                    created_at REAL
                )
            """)
            migrate(db)

        return connect

    def test_publish_falls_back_to_staged_copy_on_exdev(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / "downloads" / "job1" / "movie.mkv"
            dst = root / "movies" / "Test (2024)" / "Test (2024).mkv"
            src.parent.mkdir(parents=True)
            dst.parent.mkdir(parents=True)
            payload = b"hello-4k-remux-bytes"
            src.write_bytes(payload)

            real_link = os.link

            def link_with_exdev(old, new):
                if Path(old) == src:
                    raise OSError(errno.EXDEV, "Invalid cross-device link")
                return real_link(old, new)

            with patch.object(media_import.os, "link", side_effect=link_with_exdev):
                _publish_file(src, dst, len(payload), "job12345678")

            self.assertTrue(dst.is_file())
            self.assertEqual(dst.read_bytes(), payload)
            leftovers = [p.name for p in dst.parent.iterdir() if p != dst]
            self.assertEqual(leftovers, [])

    def test_publish_does_not_overwrite_existing_on_exdev(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / "src.mkv"
            dst = root / "dst.mkv"
            src.write_bytes(b"new-data")
            dst.write_bytes(b"existing-data")

            with patch.object(
                media_import.os,
                "link",
                side_effect=OSError(errno.EXDEV, "Invalid cross-device link"),
            ):
                with self.assertRaises(FileExistsError):
                    _publish_file(src, dst, 8, "job12345678")

            self.assertEqual(dst.read_bytes(), b"existing-data")

    def test_publish_re_raises_non_exdev_oserror(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / "src.mkv"
            dst = root / "dst.mkv"
            src.write_bytes(b"data")

            with patch.object(
                media_import.os,
                "link",
                side_effect=PermissionError(errno.EACCES, "Permission denied"),
            ):
                with self.assertRaises(PermissionError):
                    _publish_file(src, dst, 4, "job12345678")

            self.assertFalse(dst.exists())

    def test_process_import_succeeds_across_exdev_and_cleans_source(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dl_dir = root / "downloads"
            src = dl_dir / "abc12345" / "raw.mkv"
            src.parent.mkdir(parents=True)
            payload = b"episode-content-bytes"
            src.write_bytes(payload)

            db_factory = self._make_db(root / "downloads.db")
            with db_factory() as db:
                db.execute(
                    """
                    INSERT INTO downloads
                    (id, filename, size, status, created_at, destination, import_status)
                    VALUES (?, ?, ?, 'completed', 1.0, ?, 'pending')
                    """,
                    (
                        "abc12345",
                        "raw.mkv",
                        len(payload),
                        "movies/The Abyss (1989)/The Abyss (1989).mkv",
                    ),
                )

            real_link = os.link

            def link_with_exdev(old, new):
                if Path(old) == src:
                    raise OSError(errno.EXDEV, "Invalid cross-device link")
                return real_link(old, new)

            with (
                patch.object(media_import, "storage_mounted", return_value=True),
                patch.object(media_import, "refresh_library", return_value=204) as mock_refresh,
                patch.object(media_import.os, "link", side_effect=link_with_exdev),
            ):
                process_import(db_factory, dl_dir)

            dst = root / "movies" / "The Abyss (1989)" / "The Abyss (1989).mkv"
            self.assertTrue(dst.is_file())
            self.assertEqual(dst.read_bytes(), payload)
            self.assertFalse(src.exists())
            self.assertFalse(src.parent.exists())
            mock_refresh.assert_called_once()

            with db_factory() as db:
                row = db.execute(
                    "SELECT import_status, import_error FROM downloads WHERE id = ?",
                    ("abc12345",),
                ).fetchone()
            self.assertEqual(row["import_status"], "imported")
            self.assertIsNone(row["import_error"])

    def test_process_import_same_disk_dir_new_movie_avoids_copy(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dl_dir = root / "downloads"
            src = dl_dir / "same1111" / "new_movie.mkv"
            src.parent.mkdir(parents=True)
            (root / "movies").mkdir()
            payload = b"instant-same-disk-movie"
            src.write_bytes(payload)

            db_factory = self._make_db(root / "downloads.db")
            with db_factory() as db:
                db.execute(
                    """
                    INSERT INTO downloads
                    (id, filename, size, status, created_at, destination, import_status)
                    VALUES (?, ?, ?, 'completed', 1.0, ?, 'pending')
                    """,
                    (
                        "same1111",
                        "new_movie.mkv",
                        len(payload),
                        "movies/New Film (2025)/New Film (2025).mkv",
                    ),
                )

            with (
                patch.object(media_import, "storage_mounted", return_value=True),
                patch.object(media_import, "refresh_library", return_value=204),
                patch.object(media_import.shutil, "copyfile") as mock_copy,
            ):
                process_import(db_factory, dl_dir)

            dst = root / "movies" / "New Film (2025)" / "New Film (2025).mkv"
            self.assertTrue(dst.is_file())
            self.assertEqual(dst.read_bytes(), payload)
            self.assertFalse(src.exists())
            self.assertFalse(src.parent.exists())
            mock_copy.assert_not_called()

            with db_factory() as db:
                row = db.execute(
                    "SELECT import_status, import_error FROM downloads WHERE id = ?",
                    ("same1111",),
                ).fetchone()
            self.assertEqual(row["import_status"], "imported")
            self.assertIsNone(row["import_error"])

    def test_process_import_same_disk_dir_new_series_creates_nested_dirs(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dl_dir = root / "downloads"
            src = dl_dir / "ser22222" / "ep1.mkv"
            src.parent.mkdir(parents=True)
            (root / "series").mkdir()
            payload = b"instant-same-disk-series"
            src.write_bytes(payload)

            db_factory = self._make_db(root / "downloads.db")
            with db_factory() as db:
                db.execute(
                    """
                    INSERT INTO downloads
                    (id, filename, size, status, created_at, destination, import_status)
                    VALUES (?, ?, ?, 'completed', 1.0, ?, 'pending')
                    """,
                    (
                        "ser22222",
                        "ep1.mkv",
                        len(payload),
                        "series/New Show (2025)/Season 01/New Show (2025) S01E01.mkv",
                    ),
                )

            with (
                patch.object(media_import, "storage_mounted", return_value=True),
                patch.object(media_import, "refresh_library", return_value=204),
                patch.object(media_import.shutil, "copyfile") as mock_copy,
            ):
                process_import(db_factory, dl_dir)

            dst = (
                root / "series" / "New Show (2025)" / "Season 01"
                / "New Show (2025) S01E01.mkv"
            )
            self.assertTrue(dst.is_file())
            self.assertEqual(dst.read_bytes(), payload)
            self.assertFalse(src.exists())
            mock_copy.assert_not_called()

    def test_process_import_same_disk_rename_exdev_falls_back_to_copy(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dl_dir = root / "downloads"
            src = dl_dir / "fall3333" / "ep2.mkv"
            src.parent.mkdir(parents=True)
            (root / "series" / "Existing Show").mkdir(parents=True)
            payload = b"fallback-copy-bytes"
            src.write_bytes(payload)

            db_factory = self._make_db(root / "downloads.db")
            with db_factory() as db:
                db.execute(
                    """
                    INSERT INTO downloads
                    (id, filename, size, status, created_at, destination, import_status)
                    VALUES (?, ?, ?, 'completed', 1.0, ?, 'pending')
                    """,
                    (
                        "fall3333",
                        "ep2.mkv",
                        len(payload),
                        "series/Existing Show/Season 02/Existing Show S02E01.mkv",
                    ),
                )

            real_link = os.link

            def link_with_exdev_on_source(old, new):
                if Path(old) == src and ".stage-" not in str(new):
                    raise OSError(errno.EXDEV, "Invalid cross-device link")
                return real_link(old, new)

            with (
                patch.object(media_import, "storage_mounted", return_value=True),
                patch.object(media_import, "refresh_library", return_value=204),
                patch.object(
                    media_import.os,
                    "rename",
                    side_effect=OSError(errno.EXDEV, "Invalid cross-device link"),
                ),
                patch.object(
                    media_import.os,
                    "link",
                    side_effect=link_with_exdev_on_source,
                ),
            ):
                process_import(db_factory, dl_dir)

            dst = (
                root / "series" / "Existing Show" / "Season 02"
                / "Existing Show S02E01.mkv"
            )
            self.assertTrue(dst.is_file())
            self.assertEqual(dst.read_bytes(), payload)
            self.assertFalse(src.exists())
            self.assertFalse((src.parent / ".stage-fall3333").exists())

    def test_process_import_sets_importing_status_during_publish(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dl_dir = root / "downloads"
            src = dl_dir / "stat4444" / "clip.mkv"
            src.parent.mkdir(parents=True)
            dst_dir = root / "movies" / "Existing Dir"
            dst_dir.mkdir(parents=True)
            payload = b"status-check-bytes"
            src.write_bytes(payload)

            db_factory = self._make_db(root / "downloads.db")
            with db_factory() as db:
                db.execute(
                    """
                    INSERT INTO downloads
                    (id, filename, size, status, created_at, destination, import_status)
                    VALUES (?, ?, ?, 'completed', 1.0, ?, 'pending')
                    """,
                    (
                        "stat4444",
                        "clip.mkv",
                        len(payload),
                        "movies/Existing Dir/Existing Dir.mkv",
                    ),
                )

            seen_statuses = []
            real_publish = media_import._publish_file

            def spy_publish(source, destination, expected_size, job_id):
                with db_factory() as db:
                    row = db.execute(
                        "SELECT import_status FROM downloads WHERE id = ?",
                        (job_id,),
                    ).fetchone()
                    seen_statuses.append(row["import_status"])
                return real_publish(source, destination, expected_size, job_id)

            with (
                patch.object(media_import, "storage_mounted", return_value=True),
                patch.object(media_import, "refresh_library", return_value=204),
                patch.object(media_import, "_publish_file", side_effect=spy_publish),
            ):
                process_import(db_factory, dl_dir)

            self.assertEqual(seen_statuses, ["importing"])

    def test_process_import_records_clear_oserror_and_file_exists(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dl_dir = root / "downloads"
            src = dl_dir / "err55555" / "clip.mkv"
            src.parent.mkdir(parents=True)
            (root / "movies" / "Full Disk").mkdir(parents=True)
            payload = b"enospc-bytes"
            src.write_bytes(payload)

            db_factory = self._make_db(root / "downloads.db")
            with db_factory() as db:
                db.execute(
                    """
                    INSERT INTO downloads
                    (id, filename, size, status, created_at, destination, import_status)
                    VALUES (?, ?, ?, 'completed', 1.0, ?, 'pending')
                    """,
                    (
                        "err55555",
                        "clip.mkv",
                        len(payload),
                        "movies/Full Disk/Full Disk.mkv",
                    ),
                )

            with (
                patch.object(media_import, "storage_mounted", return_value=True),
                patch.object(
                    media_import,
                    "_publish_file",
                    side_effect=OSError(errno.ENOSPC, "No space left on device"),
                ),
            ):
                process_import(db_factory, dl_dir)

            with db_factory() as db:
                row = db.execute(
                    "SELECT import_status, import_error FROM downloads WHERE id = ?",
                    ("err55555",),
                ).fetchone()
            self.assertEqual(row["import_status"], "failed")
            self.assertEqual(row["import_error"], "OSError: No space left on device")


if __name__ == "__main__":
    unittest.main()
