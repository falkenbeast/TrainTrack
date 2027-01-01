"""Regression tests for NTES station identity and actual timing extraction."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scrapers.ntes_scraper import extract_station_identity, extract_station_timetable


class TestNtesActualTimingsExtraction(unittest.TestCase):
    def test_rural_halt_without_pf_badge_recovers_station_code_and_distinguishes_dynamic(self):
        html = """
        <div class="stopRow">
          <div><span>14:08 01-Jan</span><span>14:11 01-Jan</span><span>3 Min</span></div>
          <div></div>
          <div>
            <div>
              <b>TURKI ROAD</b>
              <b>TZR</b>
              <span>12 KMs</span>
            </div>
            <div><span>14:10 01-Jan</span><span>14:13 01-Jan*</span><span>3 Min</span></div>
          </div>
        </div>
        """
        row = BeautifulSoup(html, "html.parser").select_one(".stopRow")
        ident = extract_station_identity(row)
        self.assertEqual(ident["station_name"], "TURKI ROAD")
        self.assertEqual(ident["station_code"], "TZR")
        self.assertIsNone(ident["platform"])
        self.assertEqual(ident["distance_km"], 12)

        tt = extract_station_timetable(row)
        # Non-dynamic actual arrival preserved
        self.assertEqual(tt["arrival"]["scheduled"]["time"], "14:08")
        self.assertEqual(tt["arrival"]["actual"]["time"], "14:11")
        self.assertFalse(tt["arrival"]["actual"]["is_dynamic"])
        # Dynamic '*' departure stays marked is_dynamic=True so UI never treats it as confirmed actual
        self.assertEqual(tt["departure"]["scheduled"]["time"], "14:10")
        self.assertEqual(tt["departure"]["actual"]["time"], "14:13")
        self.assertTrue(tt["departure"]["actual"]["is_dynamic"])

    def test_reserved_bold_labels_not_misread_as_station_code(self):
        html = """
        <div class="stopRow">
          <div></div>
          <div></div>
          <div>
            <div>
              <b>BAGHAI ROAD</b>
              <b>SRC</b>
              <b>KMS</b>
            </div>
            <div></div>
          </div>
        </div>
        """
        row = BeautifulSoup(html, "html.parser").select_one(".stopRow")
        ident = extract_station_identity(row)
        self.assertIsNone(ident["station_code"])

    def test_saved_ntes_debug_fixture_separates_actual_vs_dynamic(self):
        debug_path = BACKEND_ROOT / "ntes_debug.html"
        if not debug_path.exists():
            self.skipTest("ntes_debug.html not present")
        from app.scrapers.ntes_scraper import extract_stations

        soup = BeautifulSoup(debug_path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
        p23 = soup.find("div", id="train23-dec-2026")
        p24 = soup.find("div", id="train24-dec-2026")
        if p23:
            stops23 = [s for s in extract_stations(p23) if not s.get("is_non_stopping")]
            self.assertEqual(stops23[0]["departure"]["actual"]["time"], "06:35")
            self.assertFalse(stops23[0]["departure"]["actual"]["is_dynamic"])
            self.assertEqual(stops23[1]["arrival"]["actual"]["time"], "07:11")
            self.assertFalse(stops23[1]["arrival"]["actual"]["is_dynamic"])
        if p24:
            stops24 = [s for s in extract_stations(p24) if not s.get("is_non_stopping")]
            # Every stop in unstarted/dynamic panel must keep is_dynamic=True
            for s in stops24:
                arr_act = (s.get("arrival") or {}).get("actual")
                dep_act = (s.get("departure") or {}).get("actual")
                if arr_act:
                    self.assertTrue(arr_act["is_dynamic"])
                if dep_act:
                    self.assertTrue(dep_act["is_dynamic"])


if __name__ == "__main__":
    unittest.main()
