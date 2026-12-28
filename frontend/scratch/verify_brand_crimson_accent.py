import json
import os
from playwright.sync_api import sync_playwright

URL = "http://localhost:5173"

MOCK_LIVE_MAP = {
    "status": "ok",
    "trains": [
        ["12301", "Rajdhani", 0, 26.453, 80.351, 285, 4, True, True, "CNB", 1010, "NDLS", 1447, 130],
    ],
}

MOCK_12301_SCHED = {
    "status": "ok",
    "data": {
        "train_number": "12301",
        "train_name": "HOWRAH RAJDHANI",
        "category": "Rajdhani",
        "total_distance_km": 1447,
        "schedule": [
            {"station_code": "HWH", "station_name": "Howrah Jn", "distance_km": 0, "scheduled_arrival": "--", "scheduled_departure": "16:50", "is_stopping": True},
            {"station_code": "CNB", "station_name": "Kanpur Central", "distance_km": 1010, "scheduled_arrival": "06:35", "scheduled_departure": "06:40", "is_stopping": True},
            {"station_code": "NDLS", "station_name": "New Delhi", "distance_km": 1447, "scheduled_arrival": "10:05", "scheduled_departure": "--", "is_stopping": True},
        ],
    },
}

MOCK_12301_STATUS = {
    "status": "ok",
    "data": {
        "train_number": "12301",
        "train_name": "HOWRAH RAJDHANI",
        "journey_date": "2026-12-26",
        "running_status": "RUNNING",
        "current_station_code": "CNB",
        "current_station_name": "Kanpur Central",
        "next_station_code": "NDLS",
        "next_station_name": "New Delhi",
        "latitude": 26.453,
        "longitude": 80.351,
        "delay_minutes": 4,
        "speed": 130,
        "current_distance_km": 1010,
        "total_distance_km": 1447,
        "updated_at": "2026-12-26T11:19:00+05:30",
    },
}

def setup_routes(page):
    def handle_route(route):
        url = route.request.url
        if "lokox.devh.in/api/v1/live/map" in url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(MOCK_LIVE_MAP))
            return
        if "lokox.devh.in/api/v1/train/schedule" in url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(MOCK_12301_SCHED))
            return
        if "lokox.devh.in/api/v1/train/live/status" in url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(MOCK_12301_STATUS))
            return
        route.continue_()
    page.route("**/*", handle_route)

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for w, h in [(1920, 1080), (1366, 768), (390, 844)]:
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            setup_routes(page)

            page.goto(URL, wait_until="domcontentloaded", timeout=30000)
            loader = page.locator(".tt-fullscreen-loader").first
            loader.wait_for(state="visible", timeout=5000)
            ltext = loader.inner_text()
            assert "Your Interface to Indian Railways." in ltext, f"Unexpected loader text: {ltext}"
            assert "TrainTrack" in ltext
            assert "Your Interface to Indian Railways." in page.title(), f"Unexpected title: {page.title()}"
            loader.wait_for(state="detached", timeout=8000)

            # Check crimson CSS tokens & signature illuminated edges
            tokens = page.evaluate("""() => {
                const cs = getComputedStyle(document.documentElement);
                const si = document.querySelector('.tt-spotlight-island');
                const nav = document.querySelector('.tt-floating-nav');
                const chip = document.querySelector('.tt-map-chip-btn');
                return {
                    crimson: cs.getPropertyValue('--tt-crimson').trim(),
                    crimsonBright: cs.getPropertyValue('--tt-crimson-bright').trim(),
                    crimsonBorder: cs.getPropertyValue('--tt-crimson-border').trim(),
                    accent: cs.getPropertyValue('--tt-accent').trim(),
                    searchShadow: si ? getComputedStyle(si).boxShadow : '',
                    navBorderTop: nav ? getComputedStyle(nav).borderTopColor : '',
                    chipBorder: chip ? getComputedStyle(chip).borderColor : '',
                };
            }""")
            assert tokens["crimson"].upper() == "#D65370", f"Unexpected crimson token: {tokens}"
            assert tokens["crimsonBright"].upper() == "#EA617B", f"Unexpected crimsonBright: {tokens}"
            assert "214, 83, 112" in tokens["searchShadow"], f"Search island missing crimson glow: {tokens}"
            assert "214, 83, 112" in tokens["navBorderTop"], f"Nav missing crimson top border: {tokens}"
            assert tokens["accent"], f"Missing primary accent token: {tokens}"

            if w == 1920:
                anim_dur = page.evaluate("""() => {
                    const el = document.querySelector('.tt-init-train');
                    return el ? getComputedStyle(el).animationDuration : null;
                }""")
                # Test Live Map search & minimize/restore
                page.locator("input[placeholder*='Search train']").first.fill("12301")
                page.keyboard.press("Enter")
                page.locator(".tt-details-drawer").first.wait_for(state="visible", timeout=10000)
                page.locator("button[aria-label='Minimize train details panel']").click()
                page.locator(".tt-drawer-minimized-pill.is-visible").first.wait_for(state="visible", timeout=3000)
                page.locator(".tt-drawer-minimized-pill").first.click()
                page.locator("button[aria-label='Close details']").first.click()

                # Test all 4 tabs & verify ~600ms loader duration (+240ms fade)
                import time
                tab_timings = {}
                for tab in ["Station Explorer", "Travel Tools", "About", "Live Map"]:
                    t_s = time.monotonic()
                    page.locator(f"button:has-text('{tab}')").first.click()
                    loader.wait_for(state="visible", timeout=2000)
                    tab_anim = page.evaluate("() => getComputedStyle(document.querySelector('.tt-init-train')).animationDuration")
                    assert tab_anim == "0.6s", f"Expected 0.6s loader train animation, got {tab_anim}"
                    loader.wait_for(state="detached", timeout=4000)
                    tab_timings[tab] = round((time.monotonic() - t_s) * 1000)
                    assert 600 <= tab_timings[tab] <= 1800, f"{tab} loader out of range: {tab_timings[tab]}ms"
                    if tab == "About":
                        about_txt = page.locator(".tt-about-hero").inner_text()
                        assert "Your Interface to Indian Railways." in about_txt, f"Missing tagline on About: {about_txt}"
                print("TAB_TIMINGS_MS:", tab_timings)

            overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, f"Horizontal overflow at {w}x{h}"
            assert len(errors) == 0, f"Console/page errors at {w}x{h}: {errors}"
            ctx.close()
            print(f"VERIFIED {w}x{h} PASSED (errors=0, overflow=False, tokens={tokens})")

        browser.close()
        print("ALL BRAND & CRIMSON ACCENT CHECKS PASSED")

if __name__ == "__main__":
    main()
