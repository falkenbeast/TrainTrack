import json
import os
from playwright.sync_api import sync_playwright

SHOT_DIR = r"D:\Study_material\react\TrainTrack\frontend\scratch\screenshots\stage_futuristic_stations"
os.makedirs(SHOT_DIR, exist_ok=True)
URL = "http://localhost:5173"

MOCK_LIVE_MAP = {
    "status": "ok",
    "trains": [
        ["12301", "Rajdhani", 0, 26.453, 80.351, 285, 4, True, True, "CNB", 1010, "NDLS", 1447, 130],
    ],
}

MOCK_STATIONS = {
    "success": True,
    "data": [
        {"station_code": "NDLS", "station_name": "New Delhi", "latitude": 28.642, "longitude": 77.221, "is_junction": True, "station_category": "capital"},
        {"station_code": "BPL", "station_name": "Bhopal Jn", "latitude": 23.268, "longitude": 77.413, "is_junction": True, "station_category": "capital"},
        {"station_code": "LKO", "station_name": "Lucknow", "latitude": 26.832, "longitude": 80.919, "is_junction": True, "station_category": "capital"},
        {"station_code": "JP", "station_name": "Jaipur", "latitude": 26.919, "longitude": 75.788, "is_junction": True, "station_category": "capital"},
        {"station_code": "ET", "station_name": "Itarsi Jn", "latitude": 22.608, "longitude": 77.767, "is_junction": True},
        {"station_code": "JBP", "station_name": "Jabalpur", "latitude": 23.165, "longitude": 79.951, "is_junction": True},
        {"station_code": "CNB", "station_name": "Kanpur Central", "latitude": 26.453, "longitude": 80.351, "is_junction": True},
        {"station_code": "PPI", "station_name": "Pipariya", "latitude": 22.762, "longitude": 78.352, "is_junction": False, "station_category": "tourist"},
        {"station_code": "AGC", "station_name": "Agra Cantt", "latitude": 27.157, "longitude": 78.010, "is_junction": True, "station_category": "tourist"},
        {"station_code": "NGP", "station_name": "Nagpur", "latitude": 21.150, "longitude": 79.088, "is_junction": True, "station_category": "high_capacity"},
        {"station_code": "HWH", "station_name": "Howrah Jn", "latitude": 22.583, "longitude": 88.342, "is_junction": True, "station_category": "high_capacity"},
        {"station_code": "BNE", "station_name": "Bohani", "latitude": 22.905, "longitude": 78.894, "is_junction": False},
        {"station_code": "KY", "station_name": "Kareli", "latitude": 22.921, "longitude": 79.063, "is_junction": False},
        {"station_code": "NU", "station_name": "Narsinghpur", "latitude": 22.948, "longitude": 79.193, "is_junction": False},
    ],
}

MOCK_STATION_INTEL = {
    "success": True,
    "data": {
        "station": MOCK_STATIONS["data"][1],
        "connectivity": {"connected_track_count": 5, "is_junction": True},
        "trains": [],
        "total_trains": 0,
    },
}

def setup_routes(page):
    def handle_route(route):
        url = route.request.url
        if "lokox.devh.in/api/v1/live/map" in url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(MOCK_LIVE_MAP))
            return
        if "/api/v1/stations/bounds" in url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(MOCK_STATIONS))
            return
        if "/api/v1/stations/search" in url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "data": [MOCK_STATIONS["data"][1]]}))
            return
        if "/api/v1/stations/" in url and "/intelligence" in url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(MOCK_STATION_INTEL))
            return
        route.continue_()
    page.route("**/*", handle_route)

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1920, "height": 1080})
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        setup_routes(page)

        page.goto(URL, wait_until="domcontentloaded", timeout=30000)
        page.locator(".tt-fullscreen-loader").first.wait_for(state="detached", timeout=8000)
        page.wait_for_timeout(400)

        # Verify Live Map hollow stations remain untouched
        page.screenshot(path=os.path.join(SHOT_DIR, "00_live_map_preserved.png"), animations="disabled")

        # Switch to Station Explorer
        page.locator("button:has-text('Station Explorer')").first.click()
        page.locator(".tt-fullscreen-loader").first.wait_for(state="detached", timeout=6000)
        page.wait_for_timeout(500)

        # Capture 300 km -> 1 km
        zoom_in = page.locator("button[aria-label='Zoom in']").first
        zoom_steps = [
            ("01_station_300km.png", 0),
            ("02_station_200km.png", 1),
            ("03_station_100km.png", 1),
            ("04_station_50km.png", 1),
            ("05_station_30km.png", 1),
            ("06_station_20km.png", 1),
            ("07_station_10km.png", 1),
            ("08_station_5km.png", 1),
            ("09_station_1km.png", 2),
        ]
        for fname, clicks in zoom_steps:
            for _ in range(clicks):
                zoom_in.click()
                page.wait_for_timeout(150)
            page.wait_for_timeout(450)
            page.screenshot(path=os.path.join(SHOT_DIR, fname), animations="disabled")

        # Select Bhopal (capital) via station search
        st_input = page.locator("input[placeholder*='station']").first
        st_input.fill("BPL")
        page.wait_for_timeout(600)
        ac_item = page.locator(".tt-ac-item").first
        if ac_item.count() > 0:
            ac_item.click()
        else:
            page.keyboard.press("Enter")
        page.wait_for_timeout(1000)
        page.screenshot(path=os.path.join(SHOT_DIR, "10_station_selected_bpl.png"), animations="disabled")

        assert len(errors) == 0, f"Console errors: {errors}"
        ctx.close()
        print("ALL FUTURISTIC STATION EXPLORER TESTS PASSED")

        # Mobile 390x844 check
        m_ctx = browser.new_context(viewport={"width": 390, "height": 844})
        m_page = m_ctx.new_page()
        setup_routes(m_page)
        m_page.goto(URL, wait_until="domcontentloaded", timeout=30000)
        m_page.locator(".tt-fullscreen-loader").first.wait_for(state="detached", timeout=8000)
        m_page.locator("button:has-text('Station Explorer')").first.click()
        m_page.locator(".tt-fullscreen-loader").first.wait_for(state="detached", timeout=6000)
        m_page.wait_for_timeout(400)
        overflow = m_page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
        assert not overflow, "Mobile horizontal overflow detected"
        m_page.screenshot(path=os.path.join(SHOT_DIR, "11_station_mobile.png"), animations="disabled")
        m_ctx.close()
        browser.close()

if __name__ == "__main__":
    main()
