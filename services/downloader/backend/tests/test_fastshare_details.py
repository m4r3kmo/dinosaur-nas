import unittest

from providers.fastshare_details import (
    detail_url,
    slugify_filename,
)


class FastShareDetailsTests(unittest.TestCase):

    def test_spaces_and_parentheses(self):
        self.assertEqual(
            slugify_filename(
                "Sample Video (1995) (1080p HEVC x265 10bit) CZ EN.mkv"
            ),
            "sample-video-1995-1080p-hevc-x265-10bit-cz-en.mkv",
        )

    def test_czech_diacritics(self):
        self.assertEqual(
            slugify_filename("Příliš žluťoučký kůň.mkv"),
            "prilis-zlutoucky-kun.mkv",
        )

    def test_existing_slug(self):
        self.assertEqual(
            slugify_filename("sample-video-1992-cz.avi"),
            "sample-video-1992-cz.avi",
        )

    def test_dotted_filename(self):
        self.assertEqual(
            slugify_filename("Sample.Video.2026.2160p.HEVC.mkv"),
            "sample.video.2026.2160p.hevc.mkv",
        )

    def test_multiple_separators(self):
        self.assertEqual(
            slugify_filename("Sample   Video -- CZ.mkv"),
            "sample-video-cz.mkv",
        )

    def test_detail_url(self):
        self.assertEqual(
            detail_url("12345678", "Sample Video.mkv"),
            "https://fastshare.cloud/12345678/sample-video.mkv",
        )

    def test_invalid_filename(self):
        for name in ("../sample.mkv", "", "..", "a/b.mkv"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    detail_url("12345678", name)

    def test_invalid_id(self):
        with self.assertRaises(ValueError):
            detail_url("invalid", "Sample.mkv")


if __name__ == "__main__":
    unittest.main()
