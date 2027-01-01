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

    def test_github_updater_is_inside_general_settings(self):
        script = ROOT / "app" / "static" / "dashboard-integration.js"
        source = script.read_text(encoding="utf-8")
        self.assertIn('if (page === "settings") mountUpdatePanel();', source)
        self.assertIn('id = "rmpGithubUpdatePanel"', source)
        self.assertIn('fetch("/admin/update"', source)
        self.assertIn('fetch("/admin/update/status"', source)
        self.assertIn('if (currentRole !== "admin") return;', source)

    def test_updater_checks_and_logs_the_real_update(self):
        updater = (ROOT / "scripts" / "update.sh").read_text(encoding="utf-8")
        self.assertIn('BRANCH="${RMP_UPDATE_BRANCH:-feature/pppoe-hotspot-real-integration}"', updater)
        self.assertIn("flock -n 9", updater)
        self.assertIn("freeradius -XC", updater)
        self.assertIn("systemctl restart freeradius", updater)
        self.assertIn("systemctl restart radius-manager-pro", updater)
        self.assertIn("===== Update completed:", updater)
        self.assertIn("===== Update failed:", updater)


if __name__ == "__main__":
    unittest.main()
