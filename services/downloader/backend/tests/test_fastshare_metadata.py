import unittest

from providers.fastshare_metadata import (
    parse_fastshare_metadata,
    languages,
)


class FastShareMetadataTests(unittest.TestCase):

    def test_languages(self):
        self.assertEqual(
            languages(
                "anglicky, česky, slovensky, eng"
            ),
            ["ENG", "CZE", "SLK"],
        )

    def test_multiple_audio_tracks(self):
        html = """
        <div class="vf-resdur">
          Rozlišení: 3840x2076<br>
          Délka: 02:07:22<br>
          <b>Audio stopy:</b> anglicky, česky<br>
          <b>Titulky:</b> česky, eng<br>
        </div>

        <div class="vf-tech-col">
          <b>Video:</b><br>
          Kodek: H.265 / HEVC<br>
          Bitrate: 34798 kbps<br>
          Počet snímků za vteřinu: 24<br>
        </div>

        <div class="vf-tech-col">
          <b>Audio:</b><br>
          Kodek: AC-3<br>
          Počet kanálů: 6<br>
          Bitrate: 640 kbps<br>
        </div>

        <div class="vf-tech-col">
          <b>Audio:</b><br>
          Kodek: E-AC-3<br>
          Počet kanálů: 2<br>
          Bitrate: 192 kbps<br>
        </div>
        """

        result = parse_fastshare_metadata(html)

        self.assertEqual(result["width"], 3840)
        self.assertEqual(result["height"], 2076)
        self.assertEqual(result["codec"], "HEVC")
        self.assertEqual(result["fps"], 24)
        self.assertEqual(result["duration_seconds"], 7642)
        self.assertEqual(len(result["audio"]), 2)

        self.assertEqual(
            result["audio"][0]["codec"], "AC3"
        )

        self.assertEqual(
            result["audio"][1]["codec"], "EAC3"
        )

        self.assertEqual(
            result["audio_languages"],
            ["ENG", "CZE"],
        )

        self.assertEqual(
            result["subtitles"],
            ["CZE", "ENG"],
        )

    def test_missing_metadata(self):
        self.assertEqual(
            parse_fastshare_metadata("<html></html>"),
            {},
        )


if __name__ == "__main__":
    unittest.main()
