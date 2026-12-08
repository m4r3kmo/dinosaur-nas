import sqlite3
import tempfile
import unittest

from pathlib import Path
from discover.scan_catalogs import CatalogStore
from discover.metrics import get_streaming_metrics


class ScannerMetricsTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "catalog.db"
        self.store = CatalogStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_result_persistence(self):
        self.store.record_scan_result(8, "movie", True)
        self.store.record_scan_result(8, "movie", False)
        self.store.record_scan_result(8, "movie", True)

        with sqlite3.connect(self.path) as db:
            row = db.execute("""
                SELECT success, attempts, failures
                FROM scan_results
                WHERE provider_id = 8
                  AND media_type = 'movie'
            """).fetchone()

        self.assertEqual(row, (1, 3, 1))

    def test_prometheus_metrics(self):
        self.store.record_scan_result(8, "movie", False)

        metrics = get_streaming_metrics(self.path)
        labels = '{provider="Netflix",provider_id="8",media_type="movie"}'

        self.assertIn(
            f"dinosaur_streaming_catalog_last_attempt_success{labels} 0",
            metrics,
        )

        self.assertIn(
            f"dinosaur_streaming_catalog_scan_failures_total{labels} 1",
            metrics,
        )

    def test_cleanup_preserves_old_catalog(self):
        self.store.observe(8, "movie", {123, 456})

        with sqlite3.connect(self.path) as db:
            db.execute("""
                UPDATE catalogs
                SET scanned_at = '2020-01-01T00:00:00+00:00'
            """)

        self.store.cleanup()

        with sqlite3.connect(self.path) as db:
            count = db.execute(
                "SELECT COUNT(*) FROM catalogs"
            ).fetchone()[0]

        self.assertEqual(count, 1)

    def test_metrics_support_old_database(self):
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TABLE scan_results")

        metrics = get_streaming_metrics(self.path)

        self.assertIn(
            "dinosaur_streaming_catalog_database_present 1",
            metrics,
        )
