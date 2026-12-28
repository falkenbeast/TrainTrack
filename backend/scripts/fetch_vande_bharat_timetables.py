"""Fetch and parse CC BY-SA 4.0 Vande Bharat timetables from TracksideTransport and Wikipedia.

Generates backend/data/vande_bharat_timetables_2026.json with full provenance.
Does NOT touch NTES or fabricate any stops/timings/coordinates.
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

UA = "TrainTrackBot/1.0 (https://falkenbeastlabs.com; support@falkenbeastlabs.com)"

TRACKSIDE_FILES = [
    "22223_22224.csv",
    "22225_22226.csv",
    "22301_22302.csv",
    "22435_22436.csv",
]

WIKIPEDIA_ARTICLES = [
    "Howrah–Kamakhya Vande Bharat Sleeper Express",
    "Howrah–Jamalpur Vande Bharat Express",
    "Lucknow–Dehradun Vande Bharat Express",
    "Bikaner–Delhi Cantonment Vande Bharat Express",
    "Gorakhpur–Patliputra Vande Bharat Express",
    "Jodhpur–Delhi Cantonment Vande Bharat Express",
    "Jogbani–Danapur Vande Bharat Express",
    "Meerut City–Varanasi Vande Bharat Express",
    "Patna–Gomti Nagar (Lucknow) Vande Bharat Express",
    "Tatanagar–Patna Vande Bharat Express",
]


def _fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8")


def _clean_cell(val: str) -> str:
    text = val.strip()
    # Strip <ref>...</ref> and <ref .../>
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<ref[^>]*/?>", "", text, flags=re.IGNORECASE)
    # Strip HTML tags
    text = re.sub(r"<[^>]+>", " ", text)
    # {{stnlnk|Name}} -> Name
    text = re.sub(r"\{\{[Ss]tnlnk\|([^}|]+)(?:\|[^}]*)?\}\}", r"\1", text)
    # {{n/a}} or {{N/A}} or -NIL- or SRC / DST / — / -
    text = re.sub(r"\{\{[^}]*\}\}", "", text)
    # [[Link|Label]] -> Label, [[Link]] -> Link
    text = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    # Bold/italic wiki quotes
    text = text.replace("'''", "").replace("''", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _norm_time(val: str) -> str | None:
    c = _clean_cell(val)
    if not c or c.upper() in {"NIL", "-NIL-", "N/A", "NA", "SRC", "DST", "ORIGIN", "DESTINATION", "-", "—", "–"}:
        return None
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", c)
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return f"{hh:02d}:{mm:02d}"
    return None


def _norm_float(val: str) -> float | None:
    c = _clean_cell(val)
    m = re.search(r"(\d+(?:\.\d+)?)", c)
    return float(m.group(1)) if m else None


def _norm_int(val: str) -> int | None:
    c = _clean_cell(val)
    m = re.search(r"(\d+)", c)
    return int(m.group(1)) if m else None


def fetch_trackside_timetables() -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for fname in TRACKSIDE_FILES:
        url = f"https://raw.githubusercontent.com/TracksideTransport/Indian-Railways-GTFS/main/data/timetables/{fname}"
        txt = _fetch_text(url)
        rows = list(csv.DictReader(io.StringIO(txt)))
        by_train: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            tnum = str(r["train_number"]).strip()
            by_train.setdefault(tnum, []).append(
                {
                    "sequence": int(r["stop_sequence"]),
                    "station_code": (r.get("station_code") or "").strip().upper() or None,
                    "station_name": (r.get("station_name") or "").strip(),
                    "scheduled_arrival": _norm_time(r.get("arrival") or ""),
                    "scheduled_departure": _norm_time(r.get("departure") or ""),
                    "journey_day": int(r["day"]) if (r.get("day") or "").strip().isdigit() else 1,
                    "distance_km": float(r["distance_km"]) if (r.get("distance_km") or "").strip() else None,
                }
            )
        for tnum, stops in by_train.items():
            stops.sort(key=lambda s: s["sequence"])
            results[tnum] = {
                "train_number": tnum,
                "source_name": "TRACKSIDE_GTFS_WIKIPEDIA_CC_BY_SA",
                "source_url": f"https://github.com/TracksideTransport/Indian-Railways-GTFS/blob/main/data/timetables/{fname}",
                "license": "CC BY-SA 4.0",
                "verification_status": "VERIFIED_COMMUNITY_TIMETABLE",
                "stops": stops,
            }
    return results


def _split_wikitables(wikitext: str) -> list[str]:
    tables: list[str] = []
    pos = 0
    while True:
        start = wikitext.find("{|", pos)
        if start < 0:
            break
        depth = 0
        i = start
        end = len(wikitext)
        while i < len(wikitext):
            if wikitext[i : i + 2] == "{|":
                depth += 1
                i += 2
            elif wikitext[i : i + 2] == "|}":
                depth -= 1
                i += 2
                if depth == 0:
                    end = i
                    break
            else:
                i += 1
        tables.append(wikitext[start:end])
        pos = end
    return tables


def _parse_wikitable_rows(table_text: str) -> tuple[str, list[list[str]]]:
    caption = ""
    rows: list[list[str]] = []
    current_row: list[str] = []
    for raw_line in table_text.splitlines():
        line = raw_line.strip()
        if line.startswith("{|") or line.startswith("|}"):
            continue
        if line.startswith("|+"):
            caption = _clean_cell(line[2:])
            continue
        if line.startswith("|-"):
            if current_row:
                rows.append(current_row)
                current_row = []
            continue
        if line.startswith("!") or line.startswith("|"):
            sep = "!!" if line.startswith("!") else "||"
            prefix = line[0]
            content = line[1:]
            parts = content.split(sep)
            for part in parts:
                # Remove leading cell attributes like style="..." |
                if "|" in part and not part.strip().startswith("[[") and not part.strip().startswith("{{"):
                    # Only split on single | if it's an attribute (not inside [[ ]] or {{ }})
                    m = re.match(r"^(?:[^\[{]*?)\|(?!\|)(.*)$", part)
                    if m:
                        part = m.group(1)
                current_row.append(part.strip())
    if current_row:
        rows.append(current_row)
    return caption, rows


def parse_wikipedia_article(title: str, wikitext: str) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
    tables = _split_wikitables(wikitext)

    for tbl in tables:
        caption, rows = _parse_wikitable_rows(tbl)
        if len(rows) < 3:
            continue
        full_header_text = caption + " " + " ".join(" ".join(r) for r in rows[:3])
        train_nums = re.findall(r"\b(2[0-9]{4}|1[0-9]{4})\b", full_header_text)
        train_nums = list(dict.fromkeys(train_nums))
        if not train_nums:
            continue

        # Case A: Single-train table (e.g. Lucknow-Dehradun, Gorakhpur-Patliputra, etc.)
        # Header has Station, Station code, Arrival, Departure, ...
        header_idx = None
        for idx, r in enumerate(rows[:4]):
            joined = " ".join(_clean_cell(c).lower() for c in r)
            if "station" in joined and ("arrival" in joined or "arr" in joined) and ("departure" in joined or "dep" in joined):
                header_idx = idx
                break

        if len(train_nums) == 1 and header_idx is not None:
            tnum = train_nums[0]
            headers = [_clean_cell(c).lower() for c in rows[header_idx]]
            col_map: dict[str, int] = {}
            for ci, h in enumerate(headers):
                if "code" in h:
                    col_map["code"] = ci
                elif "station" in h and "name" not in col_map:
                    col_map["name"] = ci
                elif "arr" in h:
                    col_map["arr"] = ci
                elif "dep" in h:
                    col_map["dep"] = ci
                elif "dist" in h:
                    col_map["dist"] = ci
                elif "day" in h:
                    col_map["day"] = ci
            if "name" in col_map and "arr" in col_map and "dep" in col_map:
                stops = []
                seq = 1
                for r in rows[header_idx + 1 :]:
                    if len(r) < 3:
                        continue
                    sname = _clean_cell(r[col_map["name"]]) if col_map["name"] < len(r) else ""
                    if not sname or sname.lower() in {"station", "total"}:
                        continue
                    scode = _clean_cell(r[col_map["code"]]).upper() if "code" in col_map and col_map["code"] < len(r) else None
                    if scode and not re.match(r"^[A-Z0-9]{1,6}$", scode):
                        scode = None
                    arr = _norm_time(r[col_map["arr"]]) if col_map["arr"] < len(r) else None
                    dep = _norm_time(r[col_map["dep"]]) if col_map["dep"] < len(r) else None
                    if not arr and not dep:
                        continue
                    dist = _norm_float(r[col_map["dist"]]) if "dist" in col_map and col_map["dist"] < len(r) else None
                    day = _norm_int(r[col_map["day"]]) if "day" in col_map and col_map["day"] < len(r) else 1
                    stops.append(
                        {
                            "sequence": seq,
                            "station_code": scode,
                            "station_name": sname,
                            "scheduled_arrival": arr,
                            "scheduled_departure": dep,
                            "journey_day": day or 1,
                            "distance_km": dist,
                        }
                    )
                    seq += 1
                if len(stops) >= 2:
                    results[tnum] = {
                        "train_number": tnum,
                        "source_name": "WIKIPEDIA_CC_BY_SA",
                        "source_url": url,
                        "license": "CC BY-SA 4.0",
                        "verification_status": "VERIFIED_COMMUNITY_TIMETABLE",
                        "stops": stops,
                    }
                continue

        # Case B: Dual-direction 5-col table (Train1 Arr, Train1 Dep, Station, Train2 Arr, Train2 Dep)
        # or 8-col Sleeper table (Stn1, Day1, Arr1, Dep1, Stn2, Day2, Arr2, Dep2)
        if len(train_nums) == 2:
            t1, t2 = train_nums[0], train_nums[1]
            data_rows = rows[header_idx + 1 :] if header_idx is not None else rows[2:]
            # Check column count on first data row with >= 5 cols
            sample_len = max((len(r) for r in data_rows), default=0)
            if sample_len == 5:
                s1, s2 = [], []
                for idx, r in enumerate(data_rows, start=1):
                    if len(r) < 5:
                        continue
                    sname = _clean_cell(r[2])
                    if not sname or "station" in sname.lower():
                        continue
                    a1, d1 = _norm_time(r[0]), _norm_time(r[1])
                    a2, d2 = _norm_time(r[3]), _norm_time(r[4])
                    if a1 or d1:
                        s1.append({"sequence": len(s1) + 1, "station_code": None, "station_name": sname, "scheduled_arrival": a1, "scheduled_departure": d1, "journey_day": 1, "distance_km": None})
                    if a2 or d2:
                        s2.append({"sequence": len(s2) + 1, "station_code": None, "station_name": sname, "scheduled_arrival": a2, "scheduled_departure": d2, "journey_day": 1, "distance_km": None})
                # Reverse s2 if its origin (arrival is None, departure is not None) is at the end
                if len(s2) >= 2 and s2[0]["scheduled_arrival"] is not None and s2[0]["scheduled_departure"] is None and s2[-1]["scheduled_arrival"] is None:
                    s2.reverse()
                    for i, st in enumerate(s2, start=1):
                        st["sequence"] = i
                if len(s1) >= 2:
                    results[t1] = {"train_number": t1, "source_name": "WIKIPEDIA_CC_BY_SA", "source_url": url, "license": "CC BY-SA 4.0", "verification_status": "VERIFIED_COMMUNITY_TIMETABLE", "stops": s1}
                if len(s2) >= 2:
                    results[t2] = {"train_number": t2, "source_name": "WIKIPEDIA_CC_BY_SA", "source_url": url, "license": "CC BY-SA 4.0", "verification_status": "VERIFIED_COMMUNITY_TIMETABLE", "stops": s2}
            elif sample_len == 7:
                # Format: Station | Arr1 | Dep1 | Halt1 | Arr2 | Dep2 | Halt2
                s1, s2 = [], []
                for r in data_rows:
                    if len(r) < 7:
                        continue
                    sname = _clean_cell(r[0])
                    if not sname or "station" in sname.lower():
                        continue
                    a1, d1 = _norm_time(r[1]), _norm_time(r[2])
                    a2, d2 = _norm_time(r[4]), _norm_time(r[5])
                    if a1 or d1:
                        s1.append({"sequence": len(s1) + 1, "station_code": None, "station_name": sname, "scheduled_arrival": a1, "scheduled_departure": d1, "journey_day": 1, "distance_km": None})
                    if a2 or d2:
                        s2.append({"sequence": len(s2) + 1, "station_code": None, "station_name": sname, "scheduled_arrival": a2, "scheduled_departure": d2, "journey_day": 1, "distance_km": None})
                if len(s2) >= 2 and s2[0]["scheduled_arrival"] is not None and s2[0]["scheduled_departure"] is None and s2[-1]["scheduled_arrival"] is None:
                    s2.reverse()
                    for i, st in enumerate(s2, start=1):
                        st["sequence"] = i
                if len(s1) >= 2:
                    results[t1] = {"train_number": t1, "source_name": "WIKIPEDIA_CC_BY_SA", "source_url": url, "license": "CC BY-SA 4.0", "verification_status": "VERIFIED_COMMUNITY_TIMETABLE", "stops": s1}
                if len(s2) >= 2:
                    results[t2] = {"train_number": t2, "source_name": "WIKIPEDIA_CC_BY_SA", "source_url": url, "license": "CC BY-SA 4.0", "verification_status": "VERIFIED_COMMUNITY_TIMETABLE", "stops": s2}
            elif sample_len >= 8:
                s1, s2 = [], []
                for r in data_rows:
                    if len(r) < 8:
                        continue
                    st1 = _clean_cell(r[0])
                    day1 = _norm_int(r[1]) or 1
                    a1, d1 = _norm_time(r[2]), _norm_time(r[3])
                    st2 = _clean_cell(r[4])
                    day2 = _norm_int(r[5]) or 1
                    a2, d2 = _norm_time(r[6]), _norm_time(r[7])
                    if st1 and (a1 or d1):
                        s1.append({"sequence": len(s1) + 1, "station_code": None, "station_name": st1, "scheduled_arrival": a1, "scheduled_departure": d1, "journey_day": day1, "distance_km": None})
                    if st2 and (a2 or d2):
                        s2.append({"sequence": len(s2) + 1, "station_code": None, "station_name": st2, "scheduled_arrival": a2, "scheduled_departure": d2, "journey_day": day2, "distance_km": None})
                if len(s1) >= 2:
                    results[t1] = {"train_number": t1, "source_name": "WIKIPEDIA_CC_BY_SA", "source_url": url, "license": "CC BY-SA 4.0", "verification_status": "VERIFIED_COMMUNITY_TIMETABLE", "stops": s1}
                if len(s2) >= 2:
                    results[t2] = {"train_number": t2, "source_name": "WIKIPEDIA_CC_BY_SA", "source_url": url, "license": "CC BY-SA 4.0", "verification_status": "VERIFIED_COMMUNITY_TIMETABLE", "stops": s2}

    return results


def main() -> None:
    timetables = fetch_trackside_timetables()
    print(f"TracksideTransport trains: {len(timetables)} -> {sorted(timetables.keys())}")

    u = (
        "https://en.wikipedia.org/w/api.php?action=query&prop=revisions&rvprop=content&rvslots=main&titles="
        + urllib.parse.quote("|".join(WIKIPEDIA_ARTICLES))
        + "&format=json"
    )
    data = json.loads(_fetch_text(u))
    for p in data["query"]["pages"].values():
        title = p["title"]
        wt = p.get("revisions", [{}])[0].get("slots", {}).get("main", {}).get("*", "")
        parsed = parse_wikipedia_article(title, wt)
        print(f"Wikipedia '{title}': {len(parsed)} trains -> {[(k, len(v['stops'])) for k, v in parsed.items()]}")
        for tnum, entry in parsed.items():
            if tnum not in timetables:
                timetables[tnum] = entry

    out_path = Path(__file__).resolve().parents[1] / "data" / "vande_bharat_timetables_2026.json"
    payload = {
        "description": "CC BY-SA 4.0 Vande Bharat timetables from TracksideTransport/Indian-Railways-GTFS and English Wikipedia",
        "total_trains": len(timetables),
        "trains": timetables,
    }
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(timetables)} trains to {out_path}")


if __name__ == "__main__":
    main()
