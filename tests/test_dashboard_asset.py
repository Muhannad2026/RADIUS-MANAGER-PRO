import bz2
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class OriginalDashboardAssetTests(unittest.TestCase):
    def test_original_dashboard_asset_decompresses_and_keeps_pro_design(self):
        asset = ROOT / "app" / "static" / "dashboard.html.bz2"
        html = bz2.decompress(asset.read_bytes()).decode("utf-8")
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("PRO EDITION v2.5", html)
        self.assertIn('data-page="subscribers"', html)
        self.assertIn("function saveSubscriber", html)
        self.assertIn("function renderRouters", html)

    def test_live_integration_script_is_present(self):
        script = ROOT / "app" / "static" / "dashboard-integration.js"
        source = script.read_text(encoding="utf-8")
        self.assertIn("/api/dashboard-data", source)
        self.assertIn("/api/subscribers", source)
        self.assertIn("/api/routers/live", source)
        self.assertIn("/api/invoices", source)


if __name__ == "__main__":
    unittest.main()
