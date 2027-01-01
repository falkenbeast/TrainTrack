import asyncio
import re
from datetime import datetime

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError


NTES_URL = "https://enquiry.indianrail.gov.in/mntes/"


# =========================================================
# GENERAL UTILITIES
# =========================================================

def clean_text(value):
    return re.sub(r"\s+", " ", value or "").strip()


def parse_journey_date(journey_date):
    return datetime.strptime(journey_date, "%Y-%m-%d")


def get_date_panel_id(journey_date):
    date = parse_journey_date(journey_date)
    return f"train{date.day}-{date.strftime('%b').lower()}-{date.year}"


def get_current_position_id(journey_date):
    date = parse_journey_date(journey_date)
    return f"currPos{date.day}-{date.strftime('%b').lower()}-{date.year}"


def parse_time_value(value):
    """Parse NTES time values such as '13:35 23-Dec*' or '13:35*'."""
    value = clean_text(value)
    match = re.search(r"(\d{1,2}:\d{2})\s+(\d{1,2}-[A-Za-z]{3})(\*)?", value)

    if match:
        return {
            "time": match.group(1),
            "date": match.group(2),
            "is_dynamic": bool(match.group(3)),
        }

    # Handle time-only cells (e.g. '13:35' or '13:35*') without dropping valid actuals
    time_only = re.search(r"\b(\d{1,2}:\d{2})(\*)?(?=\s|$|[^\w])", value)
    if time_only:
        return {
            "time": time_only.group(1),
            "date": None,
            "is_dynamic": bool(time_only.group(2)),
        }

    return {"time": None, "date": None, "is_dynamic": False}


def parse_delay(value):
    """
    Convert NTES delay labels to minutes.

    Handles:
      On Time     -> 0
      3 Min       -> 3
      01:13 Hr    -> 73
      1 Hr 13 Min -> 73
      2 Hr        -> 120
    """
    value = clean_text(value)

    if not value:
        return None

    if value.lower() in {"on time", "ontime"}:
        return 0

    # NTES commonly formats hour/minute delays as HH:MM Hr.
    clock_match = re.search(r"\b(\d{1,2}):(\d{2})\s*Hr\b", value, re.I)
    if clock_match:
        return int(clock_match.group(1)) * 60 + int(clock_match.group(2))

    # Also support labels such as "1 Hr 13 Min".
    hours_match = re.search(r"\b(\d+)\s*Hr\b", value, re.I)
    minutes_match = re.search(r"\b(\d+)\s*Min\b", value, re.I)

    total = 0
    if hours_match:
        total += int(hours_match.group(1)) * 60
    if minutes_match:
        total += int(minutes_match.group(1))

    return total if hours_match or minutes_match else None


def empty_time_column():
    return {
        "scheduled": None,
        "actual": None,
        "delay": None,
        "delay_minutes": None,
    }


# =========================================================
# TRAIN DETAILS
# =========================================================

def extract_train_name(soup, train_number):
    for heading in soup.find_all(["h2", "h3", "h4", "h5"]):
        text = clean_text(heading.get_text(" ", strip=True))
        match = re.search(rf"\b{re.escape(train_number)}\s+(.+)", text)
        if match:
            return clean_text(match.group(1))

    # Fallback for pages where the train title is not in a heading.
    page_text = clean_text(soup.get_text(" ", strip=True))
    match = re.search(rf"\b{re.escape(train_number)}\s+([A-Z][A-Z0-9 .()/-]+)", page_text)
    return clean_text(match.group(1)) if match else None


def extract_route(panel):
    for heading in panel.find_all(["h2", "h3", "h4", "h5"]):
        text = clean_text(heading.get_text(" ", strip=True))
        if re.match(r"^.+?\s+-\s+.+$", text):
            return text

    for line in panel.get_text("\n").splitlines():
        line = clean_text(line)
        if re.match(r"^[A-Z][A-Z0-9 .()/-]+\s+-\s+[A-Z][A-Z0-9 .()/-]+$", line):
            return line

    return None


def extract_progress(panel):
    match = re.search(r"\b(\d{1,3})\s*%", panel.get_text(" ", strip=True))
    return int(match.group(1)) if match else None


def extract_journey_status(panel):
    text = clean_text(panel.get_text(" ", strip=True)).lower()

    if "yet to start from its source" in text or "yet to start" in text:
        return "YET_TO_START"
    if "reached destination" in text or "journey completed" in text:
        return "COMPLETED"
    if re.search(r"\bcancelled\b", text):
        return "CANCELLED"
    if "current position" in text:
        return "RUNNING"

    return "DATA_AVAILABLE"


# =========================================================
# STATION PARSING
# =========================================================

def extract_station_identity(stop_row):
    columns = stop_row.find_all("div", recursive=False)
    if len(columns) < 3:
        return None

    station_column = columns[2].find("div", recursive=False)
    if station_column is None:
        station_column = columns[2]

    text = clean_text(station_column.get_text(" ", strip=True))
    bold_elements = station_column.find_all("b")

    station_name = None
    station_code = None
    platform = None

    for bold in bold_elements:
        bold_text = clean_text(bold.get_text(" ", strip=True))
        if not bold_text:
            continue

        platform_match = re.search(r"\bPF\s*(\d+)", bold_text, re.I)
        if platform_match:
            platform = platform_match.group(1)

        code_match = re.match(r"^([A-Z0-9]{2,6})\s+PF\b", bold_text)
        if code_match and station_code is None:
            station_code = code_match.group(1)

        if station_name is None and not platform_match and not code_match:
            station_name = bold_text

    if station_name is None and bold_elements:
        station_name = clean_text(bold_elements[0].get_text(" ", strip=True))

    if station_code is None:
        code_match = re.search(r"\b([A-Z0-9]{2,6})\s+PF\s*\d+", text)
        if code_match:
            station_code = code_match.group(1)

    # Small/rural halts often omit the PF badge in NTES; safely recover the
    # trailing standalone uppercase station code from bold tokens without
    # matching platform/distance/status labels.
    if station_code is None:
        _reserved = {"PF", "KM", "KMS", "DAY", "SRC", "DST", "ARR", "DEP", "MIN", "HR", "DIV", "ON", "TIME"}
        for bold in bold_elements[1:]:
            bold_text = clean_text(bold.get_text(" ", strip=True))
            standalone = re.match(r"^([A-Z][A-Z0-9]{1,5})\b", bold_text)
            if standalone and standalone.group(1) not in _reserved:
                station_code = standalone.group(1)
                break

    distance_match = re.search(r"\b(\d+)\s*KMs?\b", text, re.I)
    distance = int(distance_match.group(1)) if distance_match else None

    if not station_name:
        return None

    return {
        "station_name": station_name,
        "station_code": station_code,
        "platform": platform,
        "distance_km": distance,
    }


def extract_non_stopping_station(row):
    """
    Extract the station identity from the dedicated bold station label.
    Parsing the entire row can accidentally include a preceding distance
    number (for example, "59 BAGHAULI").
    """
    identity_text = None

    for bold in row.find_all("b"):
        candidate = clean_text(bold.get_text(" ", strip=True))
        if re.search(r"\s-\s*[A-Z0-9]{2,6}$", candidate, re.I):
            identity_text = candidate
            break

    if not identity_text:
        # Fallback for markup variations, still prefer a code-terminated
        # identity segment rather than matching arbitrary row text.
        text = clean_text(row.get_text(" ", strip=True))
        match = re.search(
            r"([A-Z][A-Z0-9 .()/'-]*?)\s*-\s*([A-Z0-9]{2,6})\b",
            text,
        )
        if not match:
            return None
        station_name = clean_text(match.group(1))
        station_code = match.group(2)
    else:
        match = re.match(
            r"^(.*?)\s*-\s*([A-Z0-9]{2,6})$",
            identity_text,
        )
        if not match:
            return None
        station_name = clean_text(match.group(1))
        station_code = match.group(2)

    distance_match = re.search(
        r"\b(\d+)\s*KMs?\b",
        row.get_text(" ", strip=True),
        re.I,
    )

    return {
        "station_name": station_name,
        "station_code": station_code,
        "platform": None,
        "distance_km": int(distance_match.group(1)) if distance_match else None,
        "is_stopping": False,
        "is_non_stopping": True,
        "arrival": None,
        "departure": None,
    }


# =========================================================
# TIMETABLE EXTRACTION
# =========================================================

def extract_time_column(column):
    if column is None:
        return empty_time_column()

    values = []
    for span in column.find_all("span"):
        value = clean_text(span.get_text(" ", strip=True))
        if value:
            values.append(value)

    # Some NTES markup places the text directly in the column.
    if not values:
        values = [
            clean_text(item)
            for item in column.stripped_strings
            if clean_text(item)
        ]

    time_values = []
    delay_value = None

    for value in values:
        parsed = parse_time_value(value)
        if parsed["time"]:
            time_values.append(parsed)
        elif value.lower() == "on time" or re.search(r"\d+\s*(?:Min|Hr)", value, re.I):
            delay_value = value

    return {
        "scheduled": time_values[0] if len(time_values) >= 1 else None,
        "actual": time_values[1] if len(time_values) >= 2 else None,
        "delay": delay_value,
        "delay_minutes": parse_delay(delay_value),
    }


def extract_station_timetable(stop_row):
    columns = stop_row.find_all("div", recursive=False)
    if len(columns) < 3:
        return {"arrival": empty_time_column(), "departure": empty_time_column()}

    arrival = extract_time_column(columns[0])

    right_container = columns[2]
    right_columns = right_container.find_all("div", recursive=False)

    departure_column = right_columns[1] if len(right_columns) >= 2 else None
    departure = extract_time_column(departure_column)

    return {"arrival": arrival, "departure": departure}


# =========================================================
# COMPLETE ORDERED STATION LIST
# =========================================================

def extract_stations(panel):
    stations = []

    # Preserve the document order of stopping and non-stopping locations.
    for row in panel.select(".stopRow, .nonStopRow"):
        classes = row.get("class", [])

        if "stopRow" in classes:
            identity = extract_station_identity(row)
            if not identity:
                continue

            timetable = extract_station_timetable(row)
            stations.append({
                **identity,
                "is_stopping": True,
                "is_non_stopping": False,
                "arrival": timetable["arrival"],
                "departure": timetable["departure"],
            })

        elif "nonStopRow" in classes:
            station = extract_non_stopping_station(row)
            if station:
                stations.append(station)

    # Remove exact duplicates while preserving route order.
    unique_stations = []
    seen = set()

    for station in stations:
        key = (
            station.get("station_code"),
            station.get("station_name"),
            station.get("distance_km"),
        )
        if key in seen:
            continue
        seen.add(key)
        unique_stations.append(station)

    return unique_stations


# =========================================================
# CURRENT POSITION AND UPCOMING STATION
# =========================================================

def find_current_position_element(soup, journey_date):
    """
    NTES does not give the current-position details an element ID.
    The date-specific #currPos... value is only an anchor href. The actual
    current position is embedded in a .nonStopRow.currentStation or
    .stopRow.currentStation row inside the selected journey panel.
    """
    panel = soup.find(id=get_date_panel_id(journey_date))
    if panel is None:
        return None

    # Preferred: the dedicated current-station row contains both the
    # "Departed from / Arrived at" text and the upcoming-station widget.
    current_row = panel.select_one(".nonStopRow.currentStation, .stopRow.currentStation")
    if current_row is not None:
        return current_row

    # Fallback for NTES markup variants: locate the row containing the
    # detailed departure or arrival statement, not the header summary.
    for row in panel.select(".stopRow, .nonStopRow"):
        row_text = clean_text(row.get_text(" ", strip=True))
        if re.search(r"(?:Departed from|Arrived at).+?\b(?:on|at)\b", row_text, re.I):
            return row

    # Last fallback: parse the date panel's header summary.
    for heading in panel.find_all(["h6", "b", "div", "span"]):
        if re.search(r"(?:Departed from|Arrived at)\s+.+?\([A-Z0-9]{2,6}\)", heading.get_text(" ", strip=True), re.I):
            return heading

    return None


def extract_current_position(soup, journey_date):
    panel = soup.find(id=get_date_panel_id(journey_date))
    element = find_current_position_element(soup, journey_date)
    if element is None:
        return None

    text = clean_text(element.get_text(" ", strip=True))

    result = {
        "station_name": None,
        "station_code": None,
        "departure_time": None,
        "departure_date": None,
        "updated_at": None,
        "position_type": "DEPARTED_FROM_STATION",
    }

    update_match = re.search(
        r"(?:Updated on|Last Updates On)\s+(\d{1,2}-[A-Za-z]{3}-\d{4}\s+\d{1,2}:\d{2})",
        text,
        re.I,
    )
    if not update_match and panel is not None:
        panel_text = clean_text(panel.get_text(" ", strip=True))
        update_match = re.search(
            r"(?:Updated on|Last Updates On)\s+(\d{1,2}-[A-Za-z]{3}-\d{4}\s+\d{1,2}:\d{2})",
            panel_text,
            re.I,
        )
    if update_match:
        result["updated_at"] = update_match.group(1)

    # Detailed row wording:
    # "Departed from HARDOI KARNA BLOCK H (KHBH) on 23-Dec-2026 13:38"
    # or "Arrived at AISHBAGH (ASH) on 24-Dec-2026 02:06"
    pos_match = re.search(
        r"(Departed from|Arrived at)\s+(.+?)\s*\(([A-Z0-9]{2,6})\)\s+"
        r"on\s+(\d{1,2}-[A-Za-z]{3}-\d{4})\s+(\d{1,2}:\d{2})",
        text,
        re.I,
    )
    if pos_match:
        verb = pos_match.group(1).lower()
        result["position_type"] = (
            "ARRIVED_AT_STATION" if "arrived" in verb else "DEPARTED_FROM_STATION"
        )
        result["station_name"] = clean_text(pos_match.group(2))
        result["station_code"] = pos_match.group(3)
        result["departure_date"] = pos_match.group(4)
        result["departure_time"] = pos_match.group(5)
        return result

    # Header summary wording:
    # "Departed from HARDOI KARNA BLOCK H(KHBH) at 13:38 23-Dec"
    # or "Arrived at AISHBAGH(ASH) at 02:06 24-Dec (On Time)"
    pos_match = re.search(
        r"(Departed from|Arrived at)\s+(.+?)\s*\(([A-Z0-9]{2,6})\)\s*"
        r"at\s+(\d{1,2}:\d{2})\s+(\d{1,2}-[A-Za-z]{3})",
        text,
        re.I,
    )
    if pos_match:
        verb = pos_match.group(1).lower()
        result["position_type"] = (
            "ARRIVED_AT_STATION" if "arrived" in verb else "DEPARTED_FROM_STATION"
        )
        result["station_name"] = clean_text(pos_match.group(2))
        result["station_code"] = pos_match.group(3)
        result["departure_time"] = pos_match.group(4)
        result["departure_date"] = pos_match.group(5)
        return result

    return None


def extract_upcoming_station(soup, panel, journey_date, stations):
    position_element = find_current_position_element(soup, journey_date)
    if position_element is None:
        return None

    text = clean_text(position_element.get_text(" ", strip=True))
    match = re.search(
        r"Upcoming Station\s+(.+?)\s*\(([A-Z0-9]{2,6})\)",
        text,
        re.I,
    )
    if not match:
        return None

    station_name = clean_text(match.group(1))
    station_code = match.group(2)

    matching_station = next(
        (station for station in stations if station.get("station_code") == station_code),
        None,
    )

    is_non_stopping = bool(
        matching_station and matching_station.get("is_non_stopping")
    )

    return {
        "station_name": station_name,
        "station_code": station_code,
        "status": "NON_STOPPING" if is_non_stopping else "UPCOMING",
        "distance_km": matching_station.get("distance_km") if matching_station else None,
    }


# =========================================================
# MAIN HTML PARSER
# =========================================================

def parse_train_html(html, train_number, journey_date):
    soup = BeautifulSoup(html, "html.parser")

    panel_id = get_date_panel_id(journey_date)
    panel = soup.find(id=panel_id)

    if panel is None:
        raise RuntimeError(
            f"NTES did not return a journey panel for {journey_date}."
        )

    train_name = extract_train_name(soup, train_number)
    route = extract_route(panel)
    status = extract_journey_status(panel)
    progress = extract_progress(panel)

    stations = extract_stations(panel)
    if not stations:
        raise RuntimeError(
            "NTES returned a journey panel, but no station records could be extracted."
        )

    current_position = extract_current_position(soup, journey_date)
    upcoming_station = extract_upcoming_station(
        soup, panel, journey_date, stations
    )

    distances = [
        station["distance_km"]
        for station in stations
        if station.get("distance_km") is not None
    ]
    total_distance = max(distances) if distances else None

    current_distance = None
    if current_position:
        current_station = next(
            (
                station for station in stations
                if station.get("station_code") == current_position.get("station_code")
            ),
            None,
        )
        if current_station:
            current_distance = current_station.get("distance_km")

    if upcoming_station and upcoming_station.get("distance_km") is None:
        upcoming_match = next(
            (
                station for station in stations
                if station.get("station_code") == upcoming_station.get("station_code")
            ),
            None,
        )
        if upcoming_match:
            upcoming_station["distance_km"] = upcoming_match.get("distance_km")

    return {
        "train_number": train_number,
        "train_name": train_name,
        "journey_date": journey_date,
        "journey_date_found": True,
        "journey_status": status,
        "route": route,
        "progress_percentage": progress,
        "current_position": current_position,
        "current_distance_km": current_distance,
        "upcoming_station": upcoming_station,
        "total_distance_km": total_distance,
        "station_count": len(stations),
        "stations": stations,
    }


# =========================================================
# PLAYWRIGHT SCRAPER
# =========================================================

async def scrape_train_async(train_number, journey_date):
    parse_journey_date(journey_date)
    train_number = str(train_number).strip()

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=True,
            args=["--disable-dev-shm-usage"],
        )
        page = await browser.new_page()

        try:
            await page.goto(
                NTES_URL,
                wait_until="load",
                timeout=60000,
            )

            # NTES search JavaScript depends on jQuery.
            await page.wait_for_function(
                """
                () => (
                    typeof window.jQuery !== "undefined" &&
                    typeof window.$ !== "undefined"
                )
                """,
                timeout=30000,
            )

            train_input = page.locator("#trainNo")
            await train_input.wait_for(state="visible", timeout=30000)
            await train_input.fill(train_number)

            formatted_date = parse_journey_date(journey_date).strftime("%d-%b-%Y")
            date_input = page.locator('input[name="jDate"]')

            if await date_input.count():
                await date_input.evaluate(
                    """(element, date) => {
                        element.value = date;
                        element.dispatchEvent(new Event("input", { bubbles: true }));
                        element.dispatchEvent(new Event("change", { bubbles: true }));
                    }""",
                    formatted_date,
                )

            await page.wait_for_function(
                "() => typeof window.onTrainInputFind === 'function'",
                timeout=15000,
            )

            await page.evaluate("() => window.onTrainInputFind('S')")
            panel_selector = f"#{get_date_panel_id(journey_date)}"
            try:
                await page.wait_for_selector(
                    f"{panel_selector} .stopRow, {panel_selector} .nonStopRow",
                    state="attached",
                    timeout=8000,
                )
            except PlaywrightTimeoutError:
                pass

            html = await page.content()
            raw_text = await page.locator("body").inner_text()

            if train_number not in raw_text:
                raise RuntimeError("Train information was not returned by NTES.")

            result = parse_train_html(html, train_number, journey_date)
            result["raw_text"] = raw_text
            result["source_website"] = NTES_URL
            result["retrieved_at"] = datetime.now().astimezone().isoformat()

            return result

        except PlaywrightTimeoutError as error:
            raise RuntimeError(
                "NTES page, jQuery, or train search did not finish loading "
                "within the expected time."
            ) from error

        finally:
            await browser.close()


# =========================================================
# SYNCHRONOUS FASTAPI ENTRY POINT
# =========================================================

def scrape_train(train_number, journey_date):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(scrape_train_async(train_number, journey_date))

    raise RuntimeError(
        "scrape_train() cannot be called from an active event loop. "
        "Use scrape_train_async() instead."
    )
