import { isValidCoordinatePair } from "./trainUtils.js";
import { resolveTrainCategory, resolveTrainClassification } from "./trainColors.js";
import { formatDelayMinutes } from "./delayFormatter.js";
import {
  addCalendarDays,
  computeJourneyInstanceKey,
  getTodayISTDate,
} from "./journeyDateResolver.js";

/**
 * Documented Loko GET /api/v1/live/map positional array schema:
 * [0] trainNo    (string)  - Train number
 * [1] typeId     (string|number) - Train type identifier
 * [2] dayOffset  (number)  - Day offset relative to schedule
 * [3] lat        (number)  - Current latitude
 * [4] lng        (number)  - Current longitude
 * [5] bearing    (number)  - Direction/bearing angle (0-360)
 * [6] delayMins  (number)  - Delay in minutes
 * [7] departed   (boolean) - Departure status flag
 * [8] isLive     (boolean) - Live tracking status flag
 * [9] curStn     (string)  - Current station code
 * [10] curKm     (number)  - Current kilometre marker
 * [11] nextStn   (string)  - Next station code
 * [12] nextKm    (number)  - Next kilometre marker
 * [13] speed     (number)  - Current speed
 */

const CURATED_PREMIUM_CATEGORIES = new Set([
  "Vande Bharat",
  "Rajdhani",
  "Shatabdi",
  "Duronto",
  "Jan Shatabdi",
  "Sampark Kranti",
]);

export function mapLokoTypeId(typeId) {
  if (typeId === null || typeId === undefined || typeId === "") {
    return "Others";
  }
  const trimmed = String(typeId).trim();
  return CURATED_PREMIUM_CATEGORIES.has(trimmed) ? trimmed : "Others";
}

function toFiniteNumber(val) {
  if (val === null || val === undefined || val === "") return null;
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

function toOptionalBool(val) {
  if (val === null || val === undefined) return null;
  if (typeof val === "boolean") return val;
  if (val === 1 || val === "1" || val === "true") return true;
  if (val === 0 || val === "0" || val === "false") return false;
  return null;
}

function toCleanString(val) {
  if (val === null || val === undefined) return null;
  const s = String(val).trim();
  return s.length > 0 ? s : null;
}

const MONTH_ABBR_TO_NUM = {
  jan: "01",
  feb: "02",
  mar: "03",
  apr: "04",
  may: "05",
  jun: "06",
  jul: "07",
  aug: "08",
  sep: "09",
  oct: "10",
  nov: "11",
  dec: "12",
};

const MONTH_NUM_TO_ABBR = [
  "",
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

// Officially renamed station code aliases ONLY (never merge physically distinct stations like LKO and LJN).
const STATION_CODE_ALIAS_GROUPS = [
  ["CSMT", "CSTM"],
  ["MMCT", "BCT"],
  ["DDU", "MGS"],
  ["PRYJ", "ALD"],
  ["BSBS", "MUV"],
  ["VGLJ", "JHS"],
  ["RKMP", "HBJ"],
  ["AYC", "FD"],
  ["MBDP", "PBH"],
];

const STATION_CODE_ALIASES = new Map();
for (const group of STATION_CODE_ALIAS_GROUPS) {
  for (const code of group) {
    STATION_CODE_ALIASES.set(code, group);
  }
}

function getStationCodeEquivalents(code) {
  const upper = String(code || "").trim().toUpperCase();
  if (!upper) return [];
  return STATION_CODE_ALIASES.get(upper) || [upper];
}

function areStationCodesEquivalent(codeA, codeB) {
  const a = String(codeA || "").trim().toUpperCase();
  const b = String(codeB || "").trim().toUpperCase();
  if (!a || !b) return false;
  if (a === b) return true;
  const aliases = STATION_CODE_ALIASES.get(a);
  return Boolean(aliases && aliases.includes(b));
}

function normalizeStationNameStrict(name) {
  return String(name || "")
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizeStationNameLoose(name) {
  return normalizeStationNameStrict(name)
    .replace(/\b(JUNCTION|JN|P\s*H|PH|HALT|TERMINUS|TERM|CENTRAL|CNTL|CANTT|CANTONMENT|CITY|TOWN)\b/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function isValidYmd(year, month, day) {
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return month >= 1 && month <= 12 && day >= 1 && day <= days[month - 1];
}

// Preserve provider calendar dates as date-only strings to avoid timezone shifts.
// Supports YYYY-MM-DD, DD-MM-YYYY (Loko start_date), and "DD MMM YYYY" (Loko days_schedule).
function normalizeJourneyDate(value) {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  const isoMatch = /^(\d{4})-(\d{2})-(\d{2})(?:$|T)/.exec(trimmed);
  if (isoMatch) {
    const year = Number(isoMatch[1]);
    const month = Number(isoMatch[2]);
    const day = Number(isoMatch[3]);
    return isValidYmd(year, month, day)
      ? `${isoMatch[1]}-${isoMatch[2]}-${isoMatch[3]}`
      : null;
  }
  const dmyMatch = /^(\d{1,2})-(\d{1,2})-(\d{4})$/.exec(trimmed);
  if (dmyMatch) {
    const day = Number(dmyMatch[1]);
    const month = Number(dmyMatch[2]);
    const year = Number(dmyMatch[3]);
    return isValidYmd(year, month, day)
      ? `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`
      : null;
  }
  const textMatch = /^(\d{1,2})[\s-]+([A-Za-z]{3})[\s-]+(\d{4})$/.exec(trimmed);
  if (textMatch) {
    const day = Number(textMatch[1]);
    const monthStr = MONTH_ABBR_TO_NUM[textMatch[2].toLowerCase()];
    const year = Number(textMatch[3]);
    if (monthStr && isValidYmd(year, Number(monthStr), day)) {
      return `${year}-${monthStr}-${String(day).padStart(2, "0")}`;
    }
  }
  return null;
}

function normalizeProviderShortDate(value) {
  if (typeof value !== "string") return null;
  const iso = normalizeJourneyDate(value);
  if (iso) {
    const m = Number(iso.slice(5, 7));
    const d = Number(iso.slice(8, 10));
    return `${d}-${MONTH_NUM_TO_ABBR[m]}`;
  }
  const dm = /^(\d{1,2})[\s-]+([A-Za-z]{3})$/.exec(value.trim());
  if (dm) {
    const abbr = dm[2].charAt(0).toUpperCase() + dm[2].slice(1).toLowerCase();
    if (MONTH_ABBR_TO_NUM[abbr.toLowerCase()]) {
      return `${Number(dm[1])}-${abbr}`;
    }
  }
  return null;
}

function computeEpochDelayMinutes(schTm, actTm) {
  const s = toFiniteNumber(schTm);
  const a = toFiniteNumber(actTm);
  if (s === null || a === null || s <= 0 || a <= 0) return null;
  return Math.round((a - s) / 60);
}

function resolveYearlessShortDate(dateVal, fallbackJourneyDate = null) {
  if (!dateVal) return null;
  const full = normalizeJourneyDate(dateVal);
  if (full) return full;
  const dm = /^(\d{1,2})[\s-]+([A-Za-z]{3})$/.exec(String(dateVal).trim());
  const baseIso = normalizeJourneyDate(fallbackJourneyDate);
  if (!dm || !baseIso) return null;
  const targetDay = Number(dm[1]);
  const targetMonthStr = MONTH_ABBR_TO_NUM[dm[2].toLowerCase()];
  if (!targetMonthStr) return null;
  const targetMonth = Number(targetMonthStr);
  const baseYear = Number(baseIso.slice(0, 4));
  const baseMs = Date.parse(`${baseIso}T00:00:00+05:30`);
  if (!Number.isFinite(baseMs)) return null;
  let bestIso = null;
  let bestDiff = Infinity;
  for (const yr of [baseYear - 1, baseYear, baseYear + 1]) {
    if (!isValidYmd(yr, targetMonth, targetDay)) continue;
    const candIso = `${yr}-${targetMonthStr}-${String(targetDay).padStart(2, "0")}`;
    const candMs = Date.parse(`${candIso}T00:00:00+05:30`);
    const diff = Math.abs(candMs - baseMs);
    if (diff < bestDiff) {
      bestDiff = diff;
      bestIso = candIso;
    }
  }
  return bestIso;
}

function computeHaltMinutes(arrTime, arrDate, depTime, depDate, fallbackJourneyDate = null) {
  const aMin = parseClockMinutes(arrTime);
  const dMin = parseClockMinutes(depTime);
  if (aMin === null || dMin === null) return null;
  const aIso = resolveYearlessShortDate(arrDate, fallbackJourneyDate);
  const dIso = resolveYearlessShortDate(depDate, fallbackJourneyDate);
  if (aIso && dIso) {
    const aMs = Date.parse(`${aIso}T${arrTime}:00+05:30`);
    const dMs = Date.parse(`${dIso}T${depTime}:00+05:30`);
    if (Number.isFinite(aMs) && Number.isFinite(dMs)) {
      const diff = Math.round((dMs - aMs) / 60000);
      return diff >= 0 && diff <= 360 ? diff : null;
    }
  }
  let diff = dMin - aMin;
  if (diff < 0 && diff >= -360) diff += 1440;
  return diff >= 0 && diff <= 360 ? diff : null;
}

function toIsoDateFromEpochIST(epochSec) {
  const n = toFiniteNumber(epochSec);
  if (n === null || n <= 0) return null;
  const d = new Date(n * 1000);
  if (Number.isNaN(d.getTime())) return null;
  const ist = new Date(d.getTime() + 330 * 60 * 1000);
  return `${ist.getUTCFullYear()}-${String(ist.getUTCMonth() + 1).padStart(2, "0")}-${String(ist.getUTCDate()).padStart(2, "0")}`;
}

function toHmFromEpochIST(epochSec) {
  const n = toFiniteNumber(epochSec);
  if (n === null || n <= 0) return null;
  const d = new Date(n * 1000);
  if (Number.isNaN(d.getTime())) return null;
  const ist = new Date(d.getTime() + 330 * 60 * 1000);
  return `${String(ist.getUTCHours()).padStart(2, "0")}:${String(ist.getUTCMinutes()).padStart(2, "0")}`;
}

function toIstEpochMs(dateVal, timeHm, fallbackJourneyDate = null, dayOffset = 0) {
  const t = cleanTime(timeHm);
  if (!t) return null;
  let isoDate = resolveYearlessShortDate(dateVal, fallbackJourneyDate);
  if (!isoDate && fallbackJourneyDate) {
    const baseIso = normalizeJourneyDate(fallbackJourneyDate);
    if (baseIso) {
      const baseMs = Date.parse(`${baseIso}T00:00:00+05:30`);
      if (Number.isFinite(baseMs)) {
        const shifted = new Date(baseMs + Math.max(0, Number(dayOffset || 0)) * 86400000 + 330 * 60000);
        isoDate = `${shifted.getUTCFullYear()}-${String(shifted.getUTCMonth() + 1).padStart(2, "0")}-${String(shifted.getUTCDate()).padStart(2, "0")}`;
      }
    }
  }
  if (!isoDate) return null;
  const ms = Date.parse(`${isoDate}T${t}:00+05:30`);
  return Number.isFinite(ms) ? ms : null;
}

function addMinutesToIst(dateVal, timeHm, deltaMinutes, fallbackJourneyDate = null, dayOffset = 0) {
  if (typeof deltaMinutes !== "number" || !Number.isFinite(deltaMinutes)) return null;
  const baseMs = toIstEpochMs(dateVal, timeHm, fallbackJourneyDate, dayOffset);
  if (baseMs === null) return null;
  const nextMs = baseMs + Math.round(deltaMinutes) * 60000;
  const ist = new Date(nextMs + 330 * 60000);
  const isoDate = `${ist.getUTCFullYear()}-${String(ist.getUTCMonth() + 1).padStart(2, "0")}-${String(ist.getUTCDate()).padStart(2, "0")}`;
  const hhmm = `${String(ist.getUTCHours()).padStart(2, "0")}:${String(ist.getUTCMinutes()).padStart(2, "0")}`;
  return {
    time: hhmm,
    date: isoDate,
    display_date: toShortDateFromIso(isoDate),
    epoch_ms: nextMs,
  };
}

/**
 * Date-aware difference (estimated - scheduled) in integer minutes, handling midnight rollover.
 */
export function computeDateAwareDelayMinutes(schBlock, estBlock, fallbackJourneyDate = null, dayOffset = 0) {
  const sMs = toIstEpochMs(schBlock?.date, schBlock?.time, fallbackJourneyDate, dayOffset);
  const eMs = toIstEpochMs(estBlock?.date, estBlock?.time, fallbackJourneyDate, dayOffset);
  if (sMs !== null && eMs !== null) {
    return Math.round((eMs - sMs) / 60000);
  }
  return computeValidDelayMinutes(schBlock?.time, estBlock?.time);
}

/**
 * Populate strictly separated `expected` estimates ONLY for upcoming stations of a RUNNING train.
 * Priority 1: Keep valid provider-supplied ETA/ETD predictions (e.g., Loko source="eta").
 * Priority 2: Date-aware delay propagation from verified operational delay + scheduled timetable.
 * NEVER mutates `actual` fields, NEVER generates estimates for passed/current/non-running stops.
 */
export function populateUpcomingStationEstimates(
  stations = [],
  {
    journeyDate = null,
    journeyStatus = null,
    currentStationIdx = -1,
    observedDelayMinutes = null,
  } = {}
) {
  if (!Array.isArray(stations) || stations.length === 0) return stations;
  const isRunning = String(journeyStatus || "").toUpperCase() === "RUNNING";
  if (!isRunning || currentStationIdx < 0) return stations;

  // Determine most reliable observed delay for fallback delay propagation
  let refDelayMins = null;
  for (let i = Math.min(currentStationIdx, stations.length - 1); i >= 0; i -= 1) {
    const s = stations[i];
    if (s?.departure?.actual?.time && typeof s.departure.delay_minutes === "number" && Number.isFinite(s.departure.delay_minutes)) {
      refDelayMins = s.departure.delay_minutes;
      break;
    }
    if (s?.arrival?.actual?.time && typeof s.arrival.delay_minutes === "number" && Number.isFinite(s.arrival.delay_minutes)) {
      refDelayMins = s.arrival.delay_minutes;
      break;
    }
  }
  if (refDelayMins === null && typeof observedDelayMinutes === "number" && Number.isFinite(observedDelayMinutes)) {
    refDelayMins = Math.round(observedDelayMinutes);
  }

  return stations.map((st, idx) => {
    // Only upcoming, non-departed stations may receive estimates
    if (idx <= currentStationIdx || st?.departed === true) {
      return st;
    }
    const dayOff = Math.max(0, (Number(st?.journey_day) || 1) - 1);
    const isOrigin = Boolean(st?.is_origin) || idx === 0;
    const isDest = Boolean(st?.is_destination) || idx === stations.length - 1;

    let nextArrExp = !isOrigin && !isValidActualTimingBlock(st.arrival?.actual)
      ? st.arrival?.expected || null
      : null;
    let nextDepExp = !isDest && !isValidActualTimingBlock(st.departure?.actual)
      ? st.departure?.expected || null
      : null;

    // Priority 2 fallback: calculated estimate via verified observed delay propagation
    if (!nextArrExp && !isOrigin && !isValidActualTimingBlock(st.arrival?.actual) && refDelayMins !== null && st.arrival?.scheduled?.time) {
      const calcArr = addMinutesToIst(st.arrival.scheduled.date, st.arrival.scheduled.time, refDelayMins, journeyDate, dayOff);
      if (calcArr) {
        nextArrExp = {
          time: calcArr.time,
          date: calcArr.date,
          display_date: calcArr.display_date,
          is_dynamic: true,
          source: "CALCULATED_ESTIMATE",
        };
      }
    }

    if (!nextDepExp && !isDest && !isValidActualTimingBlock(st.departure?.actual) && refDelayMins !== null && st.departure?.scheduled?.time) {
      const calcDepBase = addMinutesToIst(st.departure.scheduled.date, st.departure.scheduled.time, refDelayMins, journeyDate, dayOff);
      if (calcDepBase) {
        let finalDep = calcDepBase;
        // Preserve scheduled halt duration if calculated arrival pushed past calculated departure
        const schHalt = computeHaltMinutes(
          st.arrival?.scheduled?.time,
          st.arrival?.scheduled?.date,
          st.departure.scheduled.time,
          st.departure.scheduled.date
        );
        if (nextArrExp && schHalt !== null) {
          const arrMs = toIstEpochMs(nextArrExp.date, nextArrExp.time, journeyDate, dayOff);
          if (arrMs !== null && arrMs + schHalt * 60000 > finalDep.epoch_ms) {
            const shifted = new Date(arrMs + schHalt * 60000 + 330 * 60000);
            const isoDate = `${shifted.getUTCFullYear()}-${String(shifted.getUTCMonth() + 1).padStart(2, "0")}-${String(shifted.getUTCDate()).padStart(2, "0")}`;
            finalDep = {
              time: `${String(shifted.getUTCHours()).padStart(2, "0")}:${String(shifted.getUTCMinutes()).padStart(2, "0")}`,
              date: isoDate,
              display_date: toShortDateFromIso(isoDate),
              epoch_ms: arrMs + schHalt * 60000,
            };
          }
        }
        nextDepExp = {
          time: finalDep.time,
          date: finalDep.date,
          display_date: finalDep.display_date,
          is_dynamic: true,
          source: "CALCULATED_ESTIMATE",
        };
      }
    }

    // Recompute date-aware estimated delays (Estimated - Scheduled)
    const estArrDelay = nextArrExp && st.arrival?.scheduled?.time
      ? computeDateAwareDelayMinutes(st.arrival.scheduled, nextArrExp, journeyDate, dayOff)
      : null;
    const estDepDelay = nextDepExp && st.departure?.scheduled?.time
      ? computeDateAwareDelayMinutes(st.departure.scheduled, nextDepExp, journeyDate, dayOff)
      : null;

    return {
      ...st,
      arrival: {
        ...st.arrival,
        expected: nextArrExp,
        expected_delay_minutes: estArrDelay,
      },
      departure: {
        ...st.departure,
        expected: nextDepExp,
        expected_delay_minutes: estDepDelay,
      },
    };
  });
}

function toShortDateFromIso(dateVal) {
  return normalizeProviderShortDate(dateVal);
}

/**
 * Validate that a timing block represents a genuine, non-estimated actual event.
 */
export function isValidActualTimingBlock(block) {
  if (!block || typeof block !== "object") return false;
  if (block.is_dynamic === true) return false;
  const cleaned = cleanTime(block.time);
  return Boolean(cleaned);
}

/**
 * Validate chronological coherence when BOTH actual arrival and actual departure exist.
 * Returns true if fewer than two actuals exist, or if departure >= arrival (0..360 min halt).
 */
export function areActualTimingsChronologicallyValid(arrBlock, depBlock, fallbackJourneyDate = null) {
  const hasArr = isValidActualTimingBlock(arrBlock);
  const hasDep = isValidActualTimingBlock(depBlock);
  if (!hasArr || !hasDep) return true;
  const halt = computeHaltMinutes(
    arrBlock.time,
    arrBlock.date,
    depBlock.time,
    depBlock.date,
    fallbackJourneyDate
  );
  return halt !== null;
}

/**
 * Check whether a station's required actual arrival/departure pair is complete
 * and chronologically valid (atomic contract):
 * - Origin: requires valid actual departure only
 * - Destination: requires valid actual arrival only
 * - Intermediate halt: requires BOTH valid actual arrival AND departure (dep >= arr)
 */
export function isAtomicActualPairComplete(stop, { isOrigin = false, isDest = false } = {}) {
  if (!stop || stop.is_stopping === false || stop.station_type === "PASS_THROUGH") {
    return false;
  }
  const originFlag = Boolean(isOrigin || stop.is_origin);
  const destFlag = Boolean(isDest || stop.is_destination);
  const hasArr = isValidActualTimingBlock(stop.arrival?.actual);
  const hasDep = isValidActualTimingBlock(stop.departure?.actual);

  if (originFlag) return hasDep;
  if (destFlag) return hasArr;
  if (!hasArr || !hasDep) return false;

  const halt = computeHaltMinutes(
    stop.arrival.actual.time,
    stop.arrival.actual.date,
    stop.departure.actual.time,
    stop.departure.actual.date
  );
  // Reject chronologically conflicting pairs (e.g., departure before arrival)
  return halt !== null;
}

/**
 * Return true if at least one stopping station lacks a complete atomic actual pair
 * from the primary provider and should trigger the NTES fallback.
 */
export function needsNtesActualFallback(trainData) {
  const stations = Array.isArray(trainData?.stations) ? trainData.stations : [];
  if (stations.length === 0) return true;
  if (trainData?.data_mode === "HISTORICAL" && trainData?.historical_status === "UNAVAILABLE") {
    return true;
  }
  const total = stations.length;
  for (let i = 0; i < total; i += 1) {
    const st = stations[i];
    if (!st || st.is_stopping === false || st.station_type === "PASS_THROUGH") continue;
    const isOrigin = Boolean(st.is_origin) || i === 0;
    const isDest = Boolean(st.is_destination) || i === total - 1;
    if (!isAtomicActualPairComplete(st, { isOrigin, isDest })) {
      return true;
    }
  }
  return false;
}

function toIsoTimestamp(msValue) {
  const n = toFiniteNumber(msValue);
  if (n === null || n <= 0) return null;
  const d = new Date(n);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

export function normalizeLokoRecord(raw, context = {}) {
  if (!raw) return null;

  const isArr = Array.isArray(raw);
  if (!isArr && typeof raw !== "object") return null;

  // Require at least trainNo + lat + lng positions
  const rawTrainNo = isArr ? raw[0] : raw.trainNo ?? raw.train_no;
  const trainNumber = toCleanString(rawTrainNo);
  if (!trainNumber) return null;

  const typeId = isArr ? raw[1] : raw.typeId ?? raw.type_id;
  const rawDayOffset = toFiniteNumber(isArr ? raw[2] : raw.dayOffset);
  const dayOffset =
    rawDayOffset !== null && Number.isInteger(rawDayOffset) && rawDayOffset >= 0
      ? rawDayOffset
      : null;
  const latitude = toFiniteNumber(isArr ? raw[3] : raw.lat ?? raw.latitude);
  const longitude = toFiniteNumber(isArr ? raw[4] : raw.lng ?? raw.longitude);

  if (!isValidCoordinatePair(latitude, longitude)) {
    return null;
  }
  if (latitude === 0 && longitude === 0) {
    return null;
  }

  const rawBearing = toFiniteNumber(isArr ? raw[5] : raw.bearing);
  const bearing =
    rawBearing !== null && rawBearing >= 0 && rawBearing <= 360
      ? rawBearing
      : null;
  // Loko documents 14 positional values (0–13); date fields are accepted
  // only on object records that explicitly name their service date.
  const journeyDateValue = isArr
    ? null
    : raw.journey_date ?? raw.journeyDate ?? raw.service_date ?? raw.serviceDate ?? raw.operational_date ?? raw.operationalDate ?? raw.journey_start_date ?? raw.journeyStartDate;

  const rawName = isArr
    ? null
    : toCleanString(raw.train_name ?? raw.trainName ?? raw.name);
  const initialCls = resolveTrainClassification({ trainName: rawName });

  const journeyDate = normalizeJourneyDate(journeyDateValue);
  const refForOffset = context.observationTimestamp || context.feedTimestamp || null;
  const resolvedOffsetDate =
    !journeyDate && dayOffset !== null
      ? addCalendarDays(
          getTodayISTDate(refForOffset ? new Date(refForOffset) : new Date()),
          -dayOffset
        )
      : null;

  return {
    trainNumber,
    typeId: typeId ?? null,
    trainCategory: initialCls.isResolved ? initialCls.category : null,
    enrichmentStatus: initialCls.isResolved ? "RESOLVED" : "PENDING",
    dayOffset,
    journeyDate: journeyDate || resolvedOffsetDate,
    journeyDateSource: journeyDate
      ? "PROVIDER_EXPLICIT"
      : resolvedOffsetDate
      ? "PROVIDER_DAY_OFFSET"
      : null,
    feedTimestamp: context.feedTimestamp || null,
    observationTimestamp: context.observationTimestamp || null,
    latitude,
    longitude,
    bearing,
    delayMinutes: toFiniteNumber(isArr ? raw[6] : raw.delayMins),
    departed: toOptionalBool(isArr ? raw[7] : raw.departed),
    isLive: toOptionalBool(isArr ? raw[8] : raw.isLive),
    currentStation: toCleanString(isArr ? raw[9] : raw.curStn),
    currentKilometre: toFiniteNumber(isArr ? raw[10] : raw.curKm),
    nextStation: toCleanString(isArr ? raw[11] : raw.nextStn),
    nextKilometre: toFiniteNumber(isArr ? raw[12] : raw.nextKm),
    speed: toFiniteNumber(isArr ? raw[13] : raw.speed),
    rawRecord: isArr ? [...raw] : { ...raw },
  };
}

/**
 * Normalize full Loko /api/v1/live/map payload, excluding invalid coordinates
 * and deduplicating by journey instance (trainNumber + journeyDate / dayOffset)
 * so concurrent multi-day runs of the same train number are preserved separately.
 */
export function normalizeLokoLiveMapResponse(payload) {
  const rawList = Array.isArray(payload)
    ? payload
    : Array.isArray(payload?.trains)
    ? payload.trains
    : Array.isArray(payload?.data)
    ? payload.data
    : Array.isArray(payload?.items)
    ? payload.items
    : [];

  const feedTimestamp =
    toCleanString(payload?.meta?.timestamp) ||
    toIsoTimestamp(payload?.meta?.dataId) ||
    null;
  const observedAtMsList = Array.isArray(payload?.meta?.observedAtMs)
    ? payload.meta.observedAtMs
    : [];

  const deduped = new Map();
  let invalidCount = 0;
  let duplicateCount = 0;

  for (let idx = 0; idx < rawList.length; idx += 1) {
    const row = rawList[idx];
    const observationTimestamp =
      toIsoTimestamp(observedAtMsList[idx]) || feedTimestamp;
    const normalized = normalizeLokoRecord(row, {
      feedTimestamp,
      observationTimestamp,
    });
    if (!normalized) {
      invalidCount += 1;
      continue;
    }

    const instanceKey = computeJourneyInstanceKey(
      normalized.trainNumber,
      normalized.journeyDate,
      normalized.dayOffset
    );
    const existing = deduped.get(instanceKey);
    if (existing) {
      duplicateCount += 1;
      // Prefer live record over non-live duplicate for the same journey instance
      if (!existing.isLive && normalized.isLive) {
        deduped.set(instanceKey, normalized);
      }
    } else {
      deduped.set(instanceKey, normalized);
    }
  }

  return {
    trains: Array.from(deduped.values()),
    totalReturned: rawList.length,
    validCount: deduped.size,
    invalidExcludedCount: invalidCount,
    duplicateCount,
  };
}

function classifyStationStop({
  isOrigin = false,
  isDestination = false,
  noHaltScheduled = null,
  haltMinutes = null,
  isStopping = null,
  isNonStopping = null,
  haltInfo = null,
  stopType = null,
  scheduledArrival = null,
  scheduledDeparture = null,
}) {
  if (isOrigin) return { stationType: "ORIGIN", isStopping: true };
  if (isDestination) return { stationType: "DESTINATION", isStopping: true };

  if (
    noHaltScheduled === true ||
    isNonStopping === true ||
    isStopping === false ||
    haltMinutes === 0 ||
    /pass|no.?halt|non.?stop/i.test(String(haltInfo || stopType || ""))
  ) {
    return { stationType: "PASS_THROUGH", isStopping: false };
  }

  if (
    isStopping === true ||
    noHaltScheduled === false ||
    (typeof haltMinutes === "number" && haltMinutes > 0) ||
    (scheduledArrival && scheduledDeparture && scheduledArrival !== scheduledDeparture)
  ) {
    return { stationType: "HALT", isStopping: true };
  }

  return { stationType: "UNKNOWN", isStopping: true };
}

function unwrapLokoData(payload) {
  if (!payload || typeof payload !== "object") return payload;
  return payload.data ?? payload.result ?? payload;
}

function cleanTime(val) {
  const raw =
    val && typeof val === "object"
      ? val.time ?? val.scheduled ?? val.actual ?? val.value ?? null
      : val;
  const s = toCleanString(raw);
  if (!s || s === "-" || s === "--" || s === "SRC" || s === "DST") return null;
  const colonMatch = /(\d{1,2}):(\d{2})/.exec(s);
  if (colonMatch) {
    const h = Number(colonMatch[1]);
    const m = Number(colonMatch[2]);
    if (h >= 0 && h <= 23 && m >= 0 && m <= 59) {
      return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
    }
  }
  const compactMatch = /^(\d{2})(\d{2})$/.exec(s);
  if (compactMatch) {
    const h = Number(compactMatch[1]);
    const m = Number(compactMatch[2]);
    if (h >= 0 && h <= 23 && m >= 0 && m <= 59) {
      return `${compactMatch[1]}:${compactMatch[2]}`;
    }
  }
  return null;
}

function parseClockMinutes(hhmm) {
  const m = /^(\d{2}):(\d{2})$/.exec(String(hhmm || "").trim());
  if (!m) return null;
  return Number(m[1]) * 60 + Number(m[2]);
}

function computeValidDelayMinutes(scheduledTime, actualTime) {
  const sMin = parseClockMinutes(scheduledTime);
  const aMin = parseClockMinutes(actualTime);
  if (sMin === null || aMin === null) return null;
  let diff = aMin - sMin;
  // Handle midnight rollover (-12h .. +12h window; delays >12h rare)
  if (diff < -720) diff += 1440;
  if (diff > 1080) diff -= 1440;
  return diff;
}

function formatDelayLabel(mins) {
  return formatDelayMinutes(mins);
}

function cleanPlatform(val) {
  const s = toCleanString(val);
  if (!s || s === "-" || s === "0" || /^na$/i.test(s)) return null;
  return s;
}

export function normalizeLokoTrainSearch(payload) {
  const inner = unwrapLokoData(payload);
  const rows = Array.isArray(inner)
    ? inner
    : Array.isArray(inner?.trains)
    ? inner.trains
    : Array.isArray(inner?.results)
    ? inner.results
    : [];

  const results = [];
  const seen = new Set();

  for (const item of rows) {
    if (!item || typeof item !== "object") continue;
    let tn = toCleanString(
      item?.train_number ?? item?.trainNo ?? item?.number ?? item?.train
    );
    let name =
      toCleanString(item?.train_name ?? item?.trainName ?? item?.name) || "";

    // Real Loko GET /api/v1/search/train format: [{ "04214": "Ayodhya Cantt. Special Fare Special" }]
    if (!tn) {
      const entries = Object.entries(item);
      if (entries.length === 1 && /^\d{4,6}$/.test(String(entries[0][0]).trim())) {
        tn = String(entries[0][0]).trim();
        name = toCleanString(entries[0][1]) || "";
      }
    }

    if (!tn || seen.has(tn)) continue;
    seen.add(tn);

    results.push({
      train_number: tn,
      train_name: name,
      train_type: resolveTrainCategory({ trainName: name }),
      train_category: resolveTrainCategory({ trainName: name }),
      source_station_code: toCleanString(
        item?.from ?? item?.source ?? item?.origin_code ?? item?.src
      ),
      destination_station_code: toCleanString(
        item?.to ?? item?.destination ?? item?.dest_code ?? item?.dst
      ),
      runs_on_days: item?.runs_on ?? item?.runDays ?? item?.days ?? null,
      source: "LOKO",
    });
  }

  return results;
}

export function normalizeLokoSchedule(payload, fallbackTrainNumber = "") {
  const inner = unwrapLokoData(payload);
  if (!inner || typeof inner !== "object") return null;

  const rawStops = Array.isArray(inner.stops)
    ? inner.stops
    : Array.isArray(inner.schedule)
    ? inner.schedule
    : Array.isArray(inner.route)
    ? inner.route
    : Array.isArray(inner.stations)
    ? inner.stations
    : [];

  if (rawStops.length === 0) return null;

  const stops = rawStops.map((s, idx) => {
    const seq = toFiniteNumber(s?.sequence ?? s?.seq ?? s?.stnSerialNumber) ?? idx + 1;
    const code = toCleanString(s?.station_code ?? s?.stationCode ?? s?.code ?? s?.stnCode);
    const name =
      toCleanString(s?.station_name ?? s?.stationName ?? s?.name ?? s?.stnName) ||
      code ||
      `Stop ${seq}`;
    const dist = toFiniteNumber(s?.distance_km ?? s?.distance ?? s?.dist ?? s?.km);
    const day = toFiniteNumber(s?.journey_day ?? s?.day ?? s?.dayCount) ?? 1;
    const schArr = cleanTime(
      s?.scheduled_arrival ??
        s?.arrival_time ??
        s?.arrival_time_str ??
        s?.scheduled_arr ??
        s?.sch_arr ??
        s?.schArr ??
        s?.arr_time ??
        s?.arrivalTime ??
        s?.arr ??
        s?.arrival
    );
    const schDep = cleanTime(
      s?.scheduled_departure ??
        s?.departure_time ??
        s?.departure_time_str ??
        s?.scheduled_dep ??
        s?.sch_dep ??
        s?.schDep ??
        s?.dep_time ??
        s?.departureTime ??
        s?.dep ??
        s?.departure
    );
    const actArr = cleanTime(
      s?.actual_arrival ?? s?.actualArrival ?? s?.act_arr ?? s?.actArr
    );
    const actDep = cleanTime(
      s?.actual_departure ?? s?.actualDeparture ?? s?.act_dep ?? s?.actDep
    );
    const expArr = cleanTime(
      s?.expected_arrival ?? s?.expectedArrival ?? s?.exp_arr ?? s?.expArr
    );
    const expDep = cleanTime(
      s?.expected_departure ?? s?.expectedDeparture ?? s?.exp_dep ?? s?.expDep
    );
    const platform = cleanPlatform(s?.platform ?? s?.pf ?? s?.expectedPlatform);
    const isOrigin = idx === 0 || Boolean(s?.is_origin);
    const isDest = idx === rawStops.length - 1 || Boolean(s?.is_destination);
    const haltMins = toFiniteNumber(s?.halt_minutes ?? s?.haltMinutes);
    const { stationType, isStopping } = classifyStationStop({
      isOrigin,
      isDestination: isDest,
      noHaltScheduled: s?.no_halt_scheduled,
      haltMinutes: haltMins,
      isStopping: s?.is_stopping,
      isNonStopping: s?.is_non_stopping,
      haltInfo: s?.halt_information,
      stopType: s?.stop_type ?? s?.type,
      scheduledArrival: schArr,
      scheduledDeparture: schDep,
    });

    return {
      sequence: seq,
      station_code: code,
      station_name: name,
      distance_km: dist,
      journey_day: day,
      scheduled_arrival: isOrigin ? null : schArr,
      scheduled_departure: isDest ? null : schDep,
      actual_arrival: isOrigin ? null : actArr,
      actual_departure: isDest ? null : actDep,
      expected_arrival: isOrigin ? null : expArr,
      expected_departure: isDest ? null : expDep,
      platform,
      station_type: stationType,
      is_stopping: isStopping,
      is_origin: isOrigin,
      is_destination: isDest,
      latitude: toFiniteNumber(s?.latitude ?? s?.lat),
      longitude: toFiniteNumber(s?.longitude ?? s?.lng ?? s?.lon),
    };
  });

  const first = stops[0];
  const last = stops[stops.length - 1];
  const trainNumber =
    toCleanString(inner.train_number ?? inner.trainNo ?? inner.number) ||
    String(fallbackTrainNumber || "").trim();
  const trainName =
    toCleanString(inner.train_name ?? inner.trainName ?? inner.name) || "";

  return {
    train_number: trainNumber,
    train_name: trainName,
    train_category: resolveTrainCategory({ trainName }),
    origin: first,
    destination: last,
    total_distance_km:
      toFiniteNumber(inner.total_distance_km ?? inner.distance) ??
      last?.distance_km ??
      null,
    runs_on_days: inner.runs_on ?? inner.runsOn ?? inner.runDays ?? null,
    stops,
    source: "LOKO",
  };
}

function mapLokoRunningStatus(rawStatus) {
  const s = String(rawStatus || "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (!s) return null;
  if (s.includes("cancel")) return "CANCELLED";
  if (s === "not_operated" || s === "did_not_operate" || s === "not_run") return "NOT_OPERATED";
  if (s === "delayed") return "DELAYED";
  if (s === "running" || s === "in_transit" || s === "live") return "RUNNING";
  if (s === "not_started" || s === "yet_to_start" || s === "scheduled") return "YET_TO_START";
  if (s === "end" || s === "ended" || s === "completed" || s === "arrived" || s === "finished") return "COMPLETED";
  return s.toUpperCase();
}

function deriveJourneyDay(startDateIso, rowDateIso, fallbackDay = 1) {
  const startIso = normalizeJourneyDate(startDateIso);
  const rowIso = normalizeJourneyDate(rowDateIso);
  if (!startIso || !rowIso) return fallbackDay;
  const startMs = Date.parse(`${startIso}T00:00:00+05:30`);
  const rowMs = Date.parse(`${rowIso}T00:00:00+05:30`);
  if (!Number.isFinite(startMs) || !Number.isFinite(rowMs)) return fallbackDay;
  const diffDays = Math.round((rowMs - startMs) / 86400000);
  return diffDays >= 0 && diffDays <= 14 ? diffDays + 1 : fallbackDay;
}

function normalizeLokoStatusRow(s, { isNotStarted, isCompletedRun, isBeforeCurrentStation = false, isCurrentAndDeparted = false, fallbackDate, idx }) {
  const code = toCleanString(s?.station_code ?? s?.stationCode ?? s?.code ?? s?.stnCode)?.toUpperCase() || null;
  const sno = toFiniteNumber(s?.sno ?? s?.gtfs_sno ?? s?.sequence ?? s?.seq) ?? idx;
  const isEtaSource = String(s?.source || "").trim().toLowerCase() === "eta";
  const hasObservedAt = Boolean(toCleanString(s?.updated_at));
  const rowDeparted = toOptionalBool(s?.departed);
  const rowIsCurrent = s?.curStn === true;

  const schArrDate = normalizeJourneyDate(s?.sch_arrival_date) || toIsoDateFromEpochIST(s?.sch_arrival_tm) || fallbackDate || null;
  const schDepDate = normalizeJourneyDate(s?.sch_departure_date) || toIsoDateFromEpochIST(s?.sch_departure_tm) || fallbackDate || null;
  const actArrDate = normalizeJourneyDate(s?.actual_arrival_date) || toIsoDateFromEpochIST(s?.actual_arrival_tm) || schArrDate || fallbackDate || null;
  const actDepDate = normalizeJourneyDate(s?.actual_departure_date) || toIsoDateFromEpochIST(s?.actual_departure_tm) || schDepDate || fallbackDate || null;

  const schArrTime = cleanTime(s?.sch_arrival_time ?? s?.scheduled_arrival ?? s?.schArr ?? s?.arr) || toHmFromEpochIST(s?.sch_arrival_tm);
  const schDepTime = cleanTime(s?.sch_departure_time ?? s?.scheduled_departure ?? s?.schDep ?? s?.dep) || toHmFromEpochIST(s?.sch_departure_tm);

  const reportedArrTime = cleanTime(
    s?.actual_arrival_time ?? s?.actual_arrival ?? s?.actualArrival ?? s?.act_arr ?? s?.actArr
  ) || toHmFromEpochIST(s?.actual_arrival_tm);
  const reportedDepTime = cleanTime(
    s?.actual_departure_time ?? s?.actual_departure ?? s?.actualDeparture ?? s?.act_dep ?? s?.actDep
  ) || toHmFromEpochIST(s?.actual_departure_tm);

  const explicitExpArr = cleanTime(
    s?.expected_arrival ?? s?.expectedArrival ?? s?.exp_arr ?? s?.expArr
  );
  const explicitExpDep = cleanTime(
    s?.expected_departure ?? s?.expectedDeparture ?? s?.exp_dep ?? s?.expDep
  );

  // Strict honesty rule for Loko days_schedule:
  // - source === "eta" or running_status === "not_started" => NEVER actual, only expected (estimate)
  // - departed === false at a non-current station => NEVER actual, only expected
  // - current station with departed === false (arrived, not departed) => arrival can be actual; departure is NEVER actual
  // - already-passed station (strictly before current station index, e.g. departed=null omitted by provider)
  //   with a non-ETA reported time => treat as recorded actual (never fabricate if missing)
  const isLegacySchema =
    !("sch_arrival_time" in (s || {})) &&
    !("actual_arrival_time" in (s || {})) &&
    !("source" in (s || {})) &&
    !("departed" in (s || {}));

  const arrIsActual = isLegacySchema
    ? Boolean(reportedArrTime)
    : Boolean(
        reportedArrTime &&
          !isNotStarted &&
          !isEtaSource &&
          (rowDeparted === true ||
            hasObservedAt ||
            isCompletedRun ||
            rowIsCurrent ||
            isCurrentAndDeparted ||
            (isBeforeCurrentStation && rowDeparted !== false))
      );

  const depIsActual = isLegacySchema
    ? Boolean(reportedDepTime)
    : Boolean(
        reportedDepTime &&
          !isNotStarted &&
          !isEtaSource &&
          (rowDeparted === true ||
            isCompletedRun ||
            (hasObservedAt && rowDeparted !== false) ||
            (isCurrentAndDeparted && rowDeparted !== false) ||
            (isBeforeCurrentStation && rowDeparted !== false))
      );

  const actualArrival = arrIsActual
    ? { time: reportedArrTime, date: actArrDate, display_date: toShortDateFromIso(actArrDate), is_dynamic: false, source: "LOKO" }
    : null;
  const actualDeparture = depIsActual
    ? { time: reportedDepTime, date: actDepDate, display_date: toShortDateFromIso(actDepDate), is_dynamic: false, source: "LOKO" }
    : null;

  const expectedArrTime = !actualArrival ? (explicitExpArr || reportedArrTime) : null;
  const expectedDepTime = !actualDeparture ? (explicitExpDep || reportedDepTime) : null;

  const expectedArrival = expectedArrTime
    ? { time: expectedArrTime, date: actArrDate, display_date: toShortDateFromIso(actArrDate), is_dynamic: true, source: "LOKO" }
    : null;
  const expectedDeparture = expectedDepTime
    ? { time: expectedDepTime, date: actDepDate, display_date: toShortDateFromIso(actDepDate), is_dynamic: true, source: "LOKO" }
    : null;

  const rawDelayArr = toFiniteNumber(s?.delay_in_arrival ?? s?.delay_minutes ?? s?.delayMins ?? s?.delay);
  const rawDelayDep = toFiniteNumber(s?.delay_in_departure ?? s?.delay_minutes ?? s?.delayMins ?? s?.delay);
  const computedArrDelay = actualArrival
    ? (rawDelayArr ??
        computeEpochDelayMinutes(s?.sch_arrival_tm, s?.actual_arrival_tm) ??
        (schArrTime
          ? computeDateAwareDelayMinutes(
              { time: schArrTime, date: schArrDate },
              actualArrival,
              fallbackDate
            )
          : null))
    : (expectedArrival ? (rawDelayArr ?? computeEpochDelayMinutes(s?.sch_arrival_tm, s?.actual_arrival_tm)) : null);
  const computedDepDelay = actualDeparture
    ? (rawDelayDep ??
        computeEpochDelayMinutes(s?.sch_departure_tm, s?.actual_departure_tm) ??
        (schDepTime
          ? computeDateAwareDelayMinutes(
              { time: schDepTime, date: schDepDate },
              actualDeparture,
              fallbackDate
            )
          : null))
    : (expectedDeparture ? (rawDelayDep ?? computeEpochDelayMinutes(s?.sch_departure_tm, s?.actual_departure_tm)) : null);

  const explicitDay = toFiniteNumber(s?.journey_day ?? s?.day ?? s?.dayCount);
  const inferredDay =
    explicitDay !== null && explicitDay >= 1
      ? Math.round(explicitDay)
      : deriveJourneyDay(fallbackDate, schArrDate || schDepDate || actArrDate || actDepDate, 1);

  return {
    sno,
    station_code: code,
    station_name: toCleanString(s?.station_name ?? s?.stationName ?? s?.name ?? s?.stnName) || null,
    journey_day: inferredDay,
    stops: toOptionalBool(s?.stops),
    departed: rowDeparted ?? (isBeforeCurrentStation || isCurrentAndDeparted ? true : null),
    is_current_station: rowIsCurrent,
    is_eta: isEtaSource,
    updated_at: toCleanString(s?.updated_at) || null,
    distance_km: toFiniteNumber(s?.distance_km ?? s?.distance ?? s?.dist ?? s?.km),
    platform: cleanPlatform(s?.platform ?? s?.pf ?? s?.expectedPlatform),
    scheduled_arrival: schArrTime ? { time: schArrTime, date: schArrDate, display_date: toShortDateFromIso(schArrDate) } : null,
    scheduled_departure: schDepTime ? { time: schDepTime, date: schDepDate, display_date: toShortDateFromIso(schDepDate) } : null,
    actual_arrival: actualArrival,
    actual_departure: actualDeparture,
    expected_arrival: expectedArrival,
    expected_departure: expectedDeparture,
    delay_in_arrival: computedArrDelay,
    delay_in_departure: computedDepDelay,
  };
}

export function normalizeLokoLiveStatus(payload, trainNumber = "", journeyDate = "") {
  const inner = unwrapLokoData(payload);
  if (!inner || typeof inner !== "object" || inner.error) return null;

  const lat = toFiniteNumber(inner.latitude ?? inner.lat ?? inner.position?.lat);
  const lon = toFiniteNumber(inner.longitude ?? inner.lng ?? inner.lon ?? inner.position?.lng);
  const hasCoords = isValidCoordinatePair(lat, lon) && !(lat === 0 && lon === 0);

  const resolvedStartDate =
    normalizeJourneyDate(inner.start_date ?? inner.journey_date ?? inner.date ?? journeyDate) ||
    normalizeJourneyDate(journeyDate) ||
    null;

  const rawStatus =
    toCleanString(inner.running_status ?? inner["running status"] ?? inner.status ?? inner.journey_status);
  const mappedStatus = mapLokoRunningStatus(rawStatus);
  const isNotStarted = mappedStatus === "YET_TO_START";
  const isCompletedRun = mappedStatus === "COMPLETED";

  const rawStatusStations = Array.isArray(inner.days_schedule)
    ? inner.days_schedule
    : Array.isArray(inner.stations)
    ? inner.stations
    : Array.isArray(inner.stops)
    ? inner.stops
    : Array.isArray(inner.route)
    ? inner.route
    : [];

  const curStnUpper = toCleanString(
    inner.current_station ?? inner.curStn ?? inner.last_station
  )?.toUpperCase() || null;
  const curStnStrictName = normalizeStationNameStrict(
    inner.current_station_name ?? inner.curStnName
  );
  const departedCurStn = toOptionalBool(inner.departedCurStn ?? inner.departed_cur_stn);
  // Locate the authoritative current station index within rawStatusStations so
  // already-passed stops (and the current stop when top-level departedCurStn=true)
  // preserve genuine non-ETA actuals even when per-row `departed` is omitted.
  let rawCurrentIdx = -1;
  if (!isNotStarted && rawStatusStations.length > 0) {
    rawCurrentIdx = rawStatusStations.findIndex(
      (row) => row && typeof row === "object" && row.curStn === true
    );
    if (rawCurrentIdx < 0 && curStnUpper) {
      rawCurrentIdx = rawStatusStations.findIndex((row) => {
        if (!row || typeof row !== "object") return false;
        const c = toCleanString(row.station_code ?? row.stationCode ?? row.code ?? row.stnCode)?.toUpperCase();
        return c ? areStationCodesEquivalent(c, curStnUpper) : false;
      });
    }
    if (rawCurrentIdx < 0 && curStnStrictName) {
      rawCurrentIdx = rawStatusStations.findIndex((row) => {
        if (!row || typeof row !== "object") return false;
        const rn = normalizeStationNameStrict(row.station_name ?? row.stationName ?? row.name ?? row.stnName);
        return Boolean(rn && rn === curStnStrictName);
      });
    }
    if (rawCurrentIdx < 0) {
      // Fallback: last row explicitly marked departed=true
      for (let i = rawStatusStations.length - 1; i >= 0; i -= 1) {
        const row = rawStatusStations[i];
        if (row && typeof row === "object" && toOptionalBool(row.departed) === true) {
          rawCurrentIdx = i;
          break;
        }
      }
    }
  }

  const stationEvents = rawStatusStations
    .map((s, idx) =>
      s && typeof s === "object"
        ? normalizeLokoStatusRow(s, {
            isNotStarted,
            isCompletedRun,
            isBeforeCurrentStation: rawCurrentIdx >= 0 && idx < rawCurrentIdx,
            isCurrentAndDeparted:
              rawCurrentIdx >= 0 && idx === rawCurrentIdx && departedCurStn === true,
            fallbackDate: resolvedStartDate,
            idx,
          })
        : null
    )
    .filter(Boolean);

  // Backwards-compatible code map (first occurrence kept for legacy callers; ordered station_events is authoritative)
  const stationTimingsByCode = {};
  for (const ev of stationEvents) {
    if (!ev.station_code || stationTimingsByCode[ev.station_code]) continue;
    stationTimingsByCode[ev.station_code] = {
      actual_arrival: ev.actual_arrival?.time || null,
      actual_departure: ev.actual_departure?.time || null,
      expected_arrival: ev.expected_arrival?.time || null,
      expected_departure: ev.expected_departure?.time || null,
      platform: ev.platform,
      delay_minutes: ev.delay_in_departure ?? ev.delay_in_arrival ?? null,
    };
  }

  const currentStationCode = toCleanString(
    inner.current_station ?? inner.curStn ?? inner.last_station
  )?.toUpperCase() || null;
  const nextStationCode = toCleanString(
    inner.pitstop_next_to_curstn?.station_code ??
      inner.next_station ??
      inner.nextStn
  )?.toUpperCase() || null;
  const currentDistKm = toFiniteNumber(
    inner.current_distance_km ?? inner.curKm ?? inner.distance_covered ?? inner.distance
  );
  const hasActualEvidence = stationEvents.some(
    (ev) => Boolean(ev?.actual_departure?.time || ev?.actual_arrival?.time)
  );
  // Never infer RUNNING solely from parked coordinates (hasCoords) without actual departure evidence.
  const inferredStatus =
    mappedStatus ||
    (hasActualEvidence ||
    (currentStationCode && currentDistKm !== null && currentDistKm > 0 && departedCurStn === true)
      ? "RUNNING"
      : null);

  return {
    train_number:
      toCleanString(inner.train_number ?? inner.trainNo) || String(trainNumber || ""),
    train_name: toCleanString(inner.train_name ?? inner.trainName ?? inner.name) || "",
    journey_date: resolvedStartDate || journeyDate || null,
    journey_status: inferredStatus,
    departed_cur_stn: departedCurStn,
    current_station_code: currentStationCode,
    current_station_name: toCleanString(inner.current_station_name ?? inner.curStnName),
    next_station_code: nextStationCode,
    next_station_name: toCleanString(inner.next_station_name ?? inner.nextStnName),
    latitude: hasCoords ? lat : null,
    longitude: hasCoords ? lon : null,
    delay_minutes: toFiniteNumber(inner.delay_minutes ?? inner.delayMins ?? inner.delay),
    speed: toFiniteNumber(inner.speed),
    bearing: toFiniteNumber(inner.bearing),
    current_distance_km: currentDistKm,
    total_distance_km: toFiniteNumber(inner.total_distance_km ?? inner.totalKm),
    source_updated_at:
      toCleanString(
        inner.lastUpdateIsoDate ?? inner.updated_at ?? inner.last_updated ?? inner.timestamp
      ) || null,
    station_events: stationEvents,
    station_timings: stationTimingsByCode,
    has_actual_timings: hasActualEvidence,
    position_method: hasCoords ? "PROVIDER_REPORTED" : "UNAVAILABLE",
    position_source: "LOKO",
  };
}

export function normalizeLokoNoStop(payload, journeyDate = "") {
  const inner = unwrapLokoData(payload);
  const rawList = Array.isArray(inner)
    ? inner
    : Array.isArray(inner?.stations)
    ? inner.stations
    : Array.isArray(inner?.stops)
    ? inner.stops
    : Array.isArray(inner?.intermediate_stations)
    ? inner.intermediate_stations
    : Array.isArray(inner?.non_stop_stations)
    ? inner.non_stop_stations
    : Array.isArray(inner?.route)
    ? inner.route
    : [];

  return rawList
    .map((s, idx) => {
      const code = toCleanString(
        s?.station_code ?? s?.stationCode ?? s?.code ?? s?.stnCode
      );
      const name =
        toCleanString(
          s?.station_name ?? s?.stationName ?? s?.name ?? s?.stnName
        ) || code;
      if (!code && !name) return null;

      const schArr = cleanTime(
        s?.scheduled_arrival ?? s?.sch_arr ?? s?.schArr ?? s?.arrival
      );
      const schDep = cleanTime(
        s?.scheduled_departure ?? s?.sch_dep ?? s?.schDep ?? s?.departure
      );
      const actArr = cleanTime(
        s?.actual_arrival ?? s?.actualArrival ?? s?.act_arr ?? s?.actArr
      );
      const actDep = cleanTime(
        s?.actual_departure ?? s?.actualDeparture ?? s?.act_dep ?? s?.actDep
      );
      const expArr = !actArr
        ? cleanTime(s?.expected_arrival ?? s?.expectedArrival ?? s?.exp_arr ?? s?.expArr)
        : null;
      const expDep = !actDep
        ? cleanTime(s?.expected_departure ?? s?.expectedDeparture ?? s?.exp_dep ?? s?.expDep)
        : null;

      return {
        sequence: toFiniteNumber(s?.sequence ?? s?.seq) ?? idx + 1,
        station_code: code || null,
        station_name: name || code || `Pass-through ${idx + 1}`,
        distance_km: toFiniteNumber(s?.distance_km ?? s?.distance ?? s?.dist ?? s?.km),
        journey_day: toFiniteNumber(s?.journey_day ?? s?.day) ?? 1,
        platform: cleanPlatform(s?.platform ?? s?.pf),
        station_type: "PASS_THROUGH",
        is_stopping: false,
        is_origin: false,
        is_destination: false,
        latitude: toFiniteNumber(s?.latitude ?? s?.lat),
        longitude: toFiniteNumber(s?.longitude ?? s?.lng ?? s?.lon),
        arrival: {
          scheduled: schArr ? { time: schArr, date: journeyDate || null } : null,
          actual: actArr ? { time: actArr, date: journeyDate || null } : null,
          expected: expArr ? { time: expArr, date: journeyDate || null } : null,
          delay_minutes:
            actArr && schArr ? computeValidDelayMinutes(schArr, actArr) : null,
          delay: null,
        },
        departure: {
          scheduled: schDep ? { time: schDep, date: journeyDate || null } : null,
          actual: actDep ? { time: actDep, date: journeyDate || null } : null,
          expected: expDep ? { time: expDep, date: journeyDate || null } : null,
          delay_minutes:
            actDep && schDep ? computeValidDelayMinutes(schDep, actDep) : null,
          delay: null,
        },
      };
    })
    .filter(Boolean);
}

export function mergeNoStopSegment(trainData, segmentRef, noStopStops) {
  if (!trainData || !Array.isArray(trainData.stations) || !Array.isArray(noStopStops) || noStopStops.length === 0) {
    return trainData;
  }
  const stopFromCode = typeof segmentRef === "string" ? segmentRef : segmentRef?.stopFrom;
  const stopToCode = typeof segmentRef === "string" ? arguments[2] : segmentRef?.stopTo;
  const stopsPayload = typeof segmentRef === "string" ? arguments[3] : noStopStops;
  const fromOcc = typeof segmentRef === "object" && segmentRef?.fromOcc ? Number(segmentRef.fromOcc) : 1;
  const toOcc = typeof segmentRef === "object" && segmentRef?.toOcc ? Number(segmentRef.toOcc) : 1;

  if (!Array.isArray(stopsPayload) || stopsPayload.length === 0) {
    return trainData;
  }
  const fromKey = String(stopFromCode || "").trim().toUpperCase();
  const toKey = String(stopToCode || "").trim().toUpperCase();
  if (!fromKey || !toKey) return trainData;

  const list = trainData.stations;
  const haltCounts = {};
  let fromIdx = -1;
  let toIdx = -1;

  for (let i = 0; i < list.length; i += 1) {
    const s = list[i];
    const isPass = s.station_type === "PASS_THROUGH" || s.is_stopping === false;
    if (isPass) continue;
    const code = String(s.station_code || "").trim().toUpperCase();
    if (!code) continue;
    haltCounts[code] = (haltCounts[code] || 0) + 1;
    if (fromIdx < 0 && code === fromKey && haltCounts[code] === fromOcc) {
      fromIdx = i;
    } else if (fromIdx >= 0 && i > fromIdx && toIdx < 0 && code === toKey && haltCounts[code] === toOcc) {
      toIdx = i;
      break;
    }
  }

  // Fallback if occurrence numbers weren't matched
  if (fromIdx < 0) {
    fromIdx = list.findIndex(
      (s) => s.station_type !== "PASS_THROUGH" && s.is_stopping !== false && String(s.station_code || "").trim().toUpperCase() === fromKey
    );
  }
  if (fromIdx >= 0 && toIdx <= fromIdx) {
    toIdx = list.findIndex(
      (s, idx) => idx > fromIdx && s.station_type !== "PASS_THROUGH" && s.is_stopping !== false && String(s.station_code || "").trim().toUpperCase() === toKey
    );
  }
  if (fromIdx < 0 || toIdx <= fromIdx) return trainData;

  // Deduplicate ONLY within this segment [fromIdx, toIdx] so repeated station visits elsewhere are preserved
  const segmentCodes = new Set(
    list
      .slice(fromIdx, toIdx + 1)
      .map((s) => String(s.station_code || "").trim().toUpperCase())
      .filter(Boolean)
  );
  const filtered = stopsPayload.filter((ns) => {
    const c = String(ns.station_code || "").trim().toUpperCase();
    return !c || !segmentCodes.has(c);
  });
  if (filtered.length === 0) return trainData;

  const sortedFiltered = [...filtered].sort((a, b) => {
    const da = typeof a.distance_km === "number" ? a.distance_km : Number.POSITIVE_INFINITY;
    const db = typeof b.distance_km === "number" ? b.distance_km : Number.POSITIVE_INFINITY;
    if (da !== db) return da - db;
    return Number(a.sequence || 0) - Number(b.sequence || 0);
  });

  const merged = [
    ...list.slice(0, fromIdx + 1),
    ...sortedFiltered,
    ...list.slice(toIdx),
  ].map((s, idx) => ({ ...s, sequence: idx + 1 }));

  return {
    ...trainData,
    stations: merged,
  };
}

export function normalizeLokoRouteGeoJSON(payload) {
  const inner = unwrapLokoData(payload);
  if (!inner || typeof inner !== "object") return null;

  const geom =
    inner.geometry?.type && Array.isArray(inner.geometry?.coordinates)
      ? inner.geometry
      : inner.type === "Feature" && inner.geometry
      ? inner.geometry
      : inner.type === "FeatureCollection" && inner.features?.[0]?.geometry
      ? inner.features[0].geometry
      : inner.type === "LineString" || inner.type === "MultiLineString"
      ? inner
      : null;

  if (!geom) return null;
  return {
    geometry_available: true,
    geometry: geom,
    source: "LOKO",
  };
}

export function normalizeLokoStationBoard(payload, stationCode = "") {
  const inner = unwrapLokoData(payload);
  if (!inner || typeof inner !== "object") return null;

  const rows = Array.isArray(inner)
    ? inner
    : Array.isArray(inner.trains)
    ? inner.trains
    : Array.isArray(inner.board)
    ? inner.board
    : Array.isArray(inner.departures) || Array.isArray(inner.arrivals)
    ? [...(inner.arrivals || []), ...(inner.departures || [])]
    : [];

  return {
    station_code: String(stationCode || inner.station_code || "").toUpperCase(),
    station_name: toCleanString(inner.station_name ?? inner.name) || null,
    entries: rows
      .map((r) => {
        const tn = toCleanString(r?.train_number ?? r?.trainNo ?? r?.number);
        if (!tn) return null;
        return {
          train_number: tn,
          train_name: toCleanString(r?.train_name ?? r?.trainName ?? r?.name) || "",
          scheduled_arrival: cleanTime(r?.scheduled_arrival ?? r?.schArr ?? r?.arrival),
          scheduled_departure: cleanTime(r?.scheduled_departure ?? r?.schDep ?? r?.departure),
          expected_arrival: cleanTime(r?.expected_arrival ?? r?.expArr),
          expected_departure: cleanTime(r?.expected_departure ?? r?.expDep),
          delay_minutes: toFiniteNumber(r?.delay_minutes ?? r?.delayMins ?? r?.delay),
          platform: cleanPlatform(r?.platform ?? r?.pf),
          source: "LOKO",
        };
      })
      .filter(Boolean),
  };
}

function resolveStationStop(stops, codeOrName) {
  const key = String(codeOrName || "").trim().toUpperCase();
  if (!key || !Array.isArray(stops)) return null;
  return (
    stops.find(
      (s) =>
        String(s.station_code || "").trim().toUpperCase() === key ||
        String(s.station_name || "").trim().toUpperCase() === key
    ) || null
  );
}

function normalizeCatalogueStops(fallbackRouteData) {
  if (!Array.isArray(fallbackRouteData?.stops)) return [];
  const total = fallbackRouteData.stops.length;
  return fallbackRouteData.stops.map((s, idx) => {
    const isOrigin = Boolean(s.is_origin) || idx === 0;
    const isDest = Boolean(s.is_destination) || idx === total - 1;
    const haltMins = toFiniteNumber(s.halt_minutes);
    const schArr = isOrigin ? null : cleanTime(s.scheduled_arrival);
    const schDep = isDest ? null : cleanTime(s.scheduled_departure);
    const { stationType, isStopping } = classifyStationStop({
      isOrigin,
      isDestination: isDest,
      noHaltScheduled: s.no_halt_scheduled,
      haltMinutes: haltMins,
      isStopping: s.is_stopping,
      scheduledArrival: schArr,
      scheduledDeparture: schDep,
    });
    return {
      sequence: s.sequence ?? idx + 1,
      station_code: s.station_code || null,
      station_name: s.station_name || s.station_code || `Stop ${idx + 1}`,
      distance_km: toFiniteNumber(s.distance_km),
      journey_day: toFiniteNumber(s.journey_day) ?? 1,
      scheduled_arrival: schArr,
      scheduled_departure: schDep,
      platform: cleanPlatform(s.platform),
      station_type: stationType,
      is_stopping: isStopping,
      is_origin: isOrigin,
      is_destination: isDest,
      latitude: toFiniteNumber(s.latitude),
      longitude: toFiniteNumber(s.longitude),
      _fromCatalogue: true,
    };
  });
}

function reconcileScheduleWithCatalogue(lokoStops, catalogueStops) {
  if (!lokoStops.length) return catalogueStops;
  if (!catalogueStops.length) return lokoStops;

  const lokoHasPassThrough = lokoStops.some((s) => s.is_stopping === false);
  const catHasPassThrough = catalogueStops.some((s) => s.is_stopping === false);

  // Build code -> queue of catalogue stops (preserving order for repeated visits)
  const catByCode = new Map();
  for (const cs of catalogueStops) {
    const code = String(cs.station_code || "").trim().toUpperCase();
    if (!code) continue;
    if (!catByCode.has(code)) catByCode.set(code, []);
    catByCode.get(code).push(cs);
  }

  // Enrich Loko stops with missing scheduled times / coordinates from catalogue
  let lastCatIdx = -1;
  const enrichedLoko = lokoStops.map((ls) => {
    const code = String(ls.station_code || "").trim().toUpperCase();
    const matches = code ? catByCode.get(code) || [] : [];
    const matchedCat =
      matches.find((cs) => catalogueStops.indexOf(cs) > lastCatIdx) ||
      matches[0] ||
      null;
    const catIdx = matchedCat ? catalogueStops.indexOf(matchedCat) : -1;
    if (catIdx > lastCatIdx) lastCatIdx = catIdx;

    return {
      ...ls,
      scheduled_arrival: ls.is_origin
        ? null
        : ls.scheduled_arrival || matchedCat?.scheduled_arrival || null,
      scheduled_departure: ls.is_destination
        ? null
        : ls.scheduled_departure || matchedCat?.scheduled_departure || null,
      distance_km: ls.distance_km ?? matchedCat?.distance_km ?? null,
      latitude: ls.latitude ?? matchedCat?.latitude ?? null,
      longitude: ls.longitude ?? matchedCat?.longitude ?? null,
      _catIdx: catIdx,
    };
  });

  // If Loko omitted intermediate pass-through stops, interleave them from catalogue
  if (!lokoHasPassThrough && catHasPassThrough) {
    const merged = [];
    for (let i = 0; i < enrichedLoko.length; i += 1) {
      const cur = enrichedLoko[i];
      merged.push(cur);
      const next = enrichedLoko[i + 1];
      if (
        next &&
        cur._catIdx >= 0 &&
        next._catIdx > cur._catIdx + 1
      ) {
        for (let k = cur._catIdx + 1; k < next._catIdx; k += 1) {
          const between = catalogueStops[k];
          if (between && between.is_stopping === false) {
            merged.push(between);
          }
        }
      }
    }
    return merged.map((s, idx) => ({ ...s, sequence: idx + 1 }));
  }

  return enrichedLoko;
}

/**
 * Determine whether a train is scheduled to run on a given YYYY-MM-DD date
 * from Loko/catalogue runs_on_days metadata. Returns true, false, or null if unknown.
 */
export function isTrainScheduledOnDate(runsOnDays, journeyDate) {
  if (!runsOnDays || !journeyDate) return null;
  const d = new Date(`${journeyDate}T00:00:00`);
  if (Number.isNaN(d.getTime())) return null;
  const dayIdx = d.getDay(); // 0=Sun..6=Sat
  const dayKeys = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
  const targetKey = dayKeys[dayIdx];

  if (Array.isArray(runsOnDays)) {
    if (runsOnDays.length === 7 && runsOnDays.every((v) => typeof v === "number" || typeof v === "boolean")) {
      return Boolean(runsOnDays[dayIdx]);
    }
    const upper = runsOnDays.map((v) => String(v || "").trim().toUpperCase().slice(0, 3)).filter(Boolean);
    if (upper.length > 0) {
      return upper.includes(targetKey);
    }
  }
  if (typeof runsOnDays === "string") {
    const trimmed = runsOnDays.trim().toUpperCase();
    if (/^[01YN]{7}$/.test(trimmed)) {
      const ch = trimmed[dayIdx];
      return ch === "1" || ch === "Y";
    }
    const tokens = trimmed.split(/[^A-Z]+/).map((t) => t.slice(0, 3)).filter(Boolean);
    if (tokens.length > 0 && tokens.some((t) => dayKeys.includes(t))) {
      return tokens.includes(targetKey);
    }
  }
  if (typeof runsOnDays === "object") {
    for (const [k, v] of Object.entries(runsOnDays)) {
      if (String(k).trim().toUpperCase().slice(0, 3) === targetKey) {
        return Boolean(v);
      }
    }
  }
  return null;
}

/**
 * Build unified Train Intelligence model from Loko-first sources (with
 * TrainTrack catalogue/PostGIS fallback only when Loko data is unavailable).
 */
export function buildUnifiedTrainIntelligence({
  trainNumber,
  journeyDate,
  dataMode = "LIVE",
  liveRecord = null,
  liveStatus = null,
  schedule = null,
  fallbackRouteData = null,
}) {
  const isHistorical = dataMode === "HISTORICAL";
  const isFuture = dataMode === "FUTURE";
  const isNonLiveMode = isHistorical || isFuture;
  const normalizedTargetDate = normalizeJourneyDate(journeyDate) || null;
  const liveRecordDate = normalizeJourneyDate(
    liveRecord?.journey_date ?? liveRecord?.journeyDate
  );
  const effectiveLiveRecord =
    isNonLiveMode
      ? null
      : liveRecord &&
        normalizedTargetDate &&
        liveRecordDate &&
        liveRecordDate !== normalizedTargetDate
      ? null
      : liveRecord;
  const liveStatusDate = normalizeJourneyDate(liveStatus?.journey_date);
  const effectiveLiveStatus =
    isFuture
      ? null
      : liveStatus &&
        normalizedTargetDate &&
        liveStatusDate &&
        liveStatusDate !== normalizedTargetDate
      ? null
      : liveStatus;

  const lokoStops = schedule?.stops?.length > 0 ? schedule.stops : [];
  const catalogueStops = normalizeCatalogueStops(fallbackRouteData);
  const statusEventsFallback =
    Array.isArray(effectiveLiveStatus?.station_events) &&
    effectiveLiveStatus.station_events.length > 0
      ? effectiveLiveStatus.station_events.map((ev, evIdx, arr) => ({
          sequence: ev.sno ?? evIdx + 1,
          station_code: ev.station_code || null,
          station_name: ev.station_name || ev.station_code || `Stop ${evIdx + 1}`,
          distance_km: ev.distance_km ?? null,
          journey_day: ev.journey_day || 1,
          scheduled_arrival: evIdx === 0 ? null : ev.scheduled_arrival?.time || null,
          scheduled_departure: evIdx === arr.length - 1 ? null : ev.scheduled_departure?.time || null,
          actual_arrival: evIdx === 0 ? null : ev.actual_arrival?.time || null,
          actual_departure: evIdx === arr.length - 1 ? null : ev.actual_departure?.time || null,
          expected_arrival: evIdx === 0 ? null : ev.expected_arrival?.time || null,
          expected_departure: evIdx === arr.length - 1 ? null : ev.expected_departure?.time || null,
          platform: ev.platform || null,
          station_type:
            evIdx === 0
              ? "ORIGIN"
              : evIdx === arr.length - 1
              ? "DESTINATION"
              : ev.stops === false
              ? "PASS_THROUGH"
              : "HALT",
          is_stopping: ev.stops !== false,
          is_origin: evIdx === 0,
          is_destination: evIdx === arr.length - 1,
          latitude: null,
          longitude: null,
        }))
      : [];
  const useStatusEventsAsPrimary =
    statusEventsFallback.length > 0 &&
    (lokoStops.length === 0 || (lokoStops.length <= 2 && statusEventsFallback.length >= 3));
  const primaryStops = useStatusEventsAsPrimary ? statusEventsFallback : lokoStops;
  const stopsSource = reconcileScheduleWithCatalogue(primaryStops, catalogueStops);

  const orderedStops = [...stopsSource].sort(
    (a, b) => Number(a.sequence || 0) - Number(b.sequence || 0)
  );
  const origin = orderedStops[0] || null;
  const destination =
    orderedStops.length > 0 ? orderedStops[orderedStops.length - 1] : null;

  const currentCode = isNonLiveMode
    ? isHistorical
      ? effectiveLiveStatus?.current_station_code || null
      : null
    : effectiveLiveStatus?.current_station_code || effectiveLiveRecord?.current_station || null;
  const rawNextCode = isNonLiveMode
    ? isHistorical
      ? effectiveLiveStatus?.next_station_code || null
      : null
    : effectiveLiveStatus?.next_station_code || effectiveLiveRecord?.next_station || null;
  const currentIdx = findRouteValidatedStationIndex(orderedStops, {
    currentCode,
    currentName: effectiveLiveStatus?.current_station_name || null,
    nextCode: rawNextCode,
    currentDistanceKm:
      toFiniteNumber(effectiveLiveStatus?.current_distance_km) ??
      toFiniteNumber(effectiveLiveRecord?.current_kilometre) ??
      null,
  });
  const currentStop =
    currentIdx >= 0 ? orderedStops[currentIdx] : resolveStationStop(orderedStops, currentCode);
  const sameAsCurrent =
    currentCode &&
    rawNextCode &&
    String(currentCode).trim().toUpperCase() === String(rawNextCode).trim().toUpperCase();
  const nextCode = sameAsCurrent
    ? (currentIdx >= 0 && currentIdx + 1 < orderedStops.length
        ? orderedStops[currentIdx + 1]?.station_code || null
        : null)
    : rawNextCode;
  const nextStop =
    currentIdx >= 0 && nextCode
      ? orderedStops.find(
          (s, idx) =>
            idx > currentIdx &&
            String(s.station_code || "").trim().toUpperCase() ===
              String(nextCode).trim().toUpperCase()
        ) || resolveStationStop(orderedStops, nextCode)
      : resolveStationStop(orderedStops, nextCode);

  const totalDist =
    toFiniteNumber(schedule?.total_distance_km) ??
    toFiniteNumber(effectiveLiveStatus?.total_distance_km) ??
    toFiniteNumber(destination?.distance_km) ??
    toFiniteNumber(fallbackRouteData?.basic?.total_distance_km) ??
    null;

  const coveredDistRaw = isFuture
    ? null
    : isHistorical
    ? toFiniteNumber(effectiveLiveStatus?.current_distance_km) ?? null
    : toFiniteNumber(effectiveLiveStatus?.current_distance_km) ??
      toFiniteNumber(effectiveLiveRecord?.current_kilometre) ??
      toFiniteNumber(currentStop?.distance_km) ??
      null;

  const coveredDist =
    coveredDistRaw !== null
      ? totalDist !== null
        ? Math.max(0, Math.min(totalDist, Math.round(coveredDistRaw)))
        : Math.max(0, Math.round(coveredDistRaw))
      : null;

  const progressPct =
    isFuture
      ? 0
      : totalDist !== null && totalDist > 0 && coveredDist !== null
      ? Math.max(0, Math.min(100, Math.round((coveredDist / totalDist) * 100)))
      : null;

  const delayMins = isNonLiveMode
    ? null
    : toFiniteNumber(effectiveLiveStatus?.delay_minutes) ??
      toFiniteNumber(effectiveLiveRecord?.delay_minutes) ??
      null;

  const lat = isFuture
    ? null
    : isHistorical
    ? toFiniteNumber(effectiveLiveStatus?.latitude)
    : toFiniteNumber(effectiveLiveStatus?.latitude) ??
      toFiniteNumber(effectiveLiveRecord?.latitude);
  const lon = isFuture
    ? null
    : isHistorical
    ? toFiniteNumber(effectiveLiveStatus?.longitude)
    : toFiniteNumber(effectiveLiveStatus?.longitude) ??
      toFiniteNumber(effectiveLiveRecord?.longitude);
  const hasCoords = isValidCoordinatePair(lat, lon) && !(lat === 0 && lon === 0);

  // Match ordered Loko station_events sequentially (preserves repeated station visits, aliases & name fallback)
  const liveEvents = Array.isArray(effectiveLiveStatus?.station_events)
    ? effectiveLiveStatus.station_events
    : [];
  const liveByCodeQueue = new Map();
  const liveByStrictNameQueue = new Map();
  liveEvents.forEach((ev, evIdx) => {
    const c = ev?.station_code;
    if (c) {
      for (const eq of getStationCodeEquivalents(c)) {
        if (!liveByCodeQueue.has(eq)) liveByCodeQueue.set(eq, []);
        liveByCodeQueue.get(eq).push({ ev, evIdx });
      }
    }
    const sn = normalizeStationNameStrict(ev?.station_name);
    if (sn) {
      if (!liveByStrictNameQueue.has(sn)) liveByStrictNameQueue.set(sn, []);
      liveByStrictNameQueue.get(sn).push({ ev, evIdx });
    }
  });
  let lastLiveEvIdx = -1;

  const stations = orderedStops.map((s, idx) => {
    const codeUpper = toCleanString(s.station_code)?.toUpperCase() || null;
    const strictName = normalizeStationNameStrict(s.station_name);
    const isOriginStop = s.is_origin || idx === 0;
    const isDestStop = s.is_destination || idx === orderedStops.length - 1;
    let liveStop = null;
    if (codeUpper && liveByCodeQueue.has(codeUpper)) {
      const cands = liveByCodeQueue.get(codeUpper);
      const picked =
        cands.find((c) => c.evIdx > lastLiveEvIdx) ||
        null;
      if (picked) {
        liveStop = picked.ev;
        lastLiveEvIdx = picked.evIdx;
      }
    }
    if (!liveStop && strictName && liveByStrictNameQueue.has(strictName)) {
      const cands = liveByStrictNameQueue.get(strictName);
      const picked =
        cands.find((c) => {
          if (c.evIdx <= lastLiveEvIdx) return false;
          const evCode = toCleanString(c.ev?.station_code)?.toUpperCase();
          return !codeUpper || !evCode || areStationCodesEquivalent(codeUpper, evCode);
        }) || null;
      if (picked) {
        liveStop = picked.ev;
        lastLiveEvIdx = picked.evIdx;
      }
    }
    if (!liveStop && !liveEvents.length && codeUpper) {
      liveStop = effectiveLiveStatus?.station_timings?.[codeUpper] || null;
    }

    const schArrTime = isOriginStop
      ? null
      : s.scheduled_arrival || liveStop?.scheduled_arrival?.time || null;
    const schDepTime = isDestStop
      ? null
      : s.scheduled_departure || liveStop?.scheduled_departure?.time || null;
    const schArrDate = liveStop?.scheduled_arrival?.date || journeyDate || null;
    const schDepDate = liveStop?.scheduled_departure?.date || journeyDate || null;

    const arrActualObj = isOriginStop
      ? null
      : liveStop?.actual_arrival && typeof liveStop.actual_arrival === "object"
      ? liveStop.actual_arrival
      : liveStop?.actual_arrival
      ? { time: liveStop.actual_arrival, date: journeyDate || null, display_date: toShortDateFromIso(journeyDate), is_dynamic: false, source: "LOKO" }
      : s.actual_arrival
      ? { time: s.actual_arrival, date: journeyDate || null, display_date: toShortDateFromIso(journeyDate), is_dynamic: false, source: "LOKO" }
      : null;

    const depActualObj = isDestStop
      ? null
      : liveStop?.actual_departure && typeof liveStop.actual_departure === "object"
      ? liveStop.actual_departure
      : liveStop?.actual_departure
      ? { time: liveStop.actual_departure, date: journeyDate || null, display_date: toShortDateFromIso(journeyDate), is_dynamic: false, source: "LOKO" }
      : s.actual_departure
      ? { time: s.actual_departure, date: journeyDate || null, display_date: toShortDateFromIso(journeyDate), is_dynamic: false, source: "LOKO" }
      : null;

    const arrExpectedObj = isOriginStop || arrActualObj
      ? null
      : liveStop?.expected_arrival && typeof liveStop.expected_arrival === "object"
      ? liveStop.expected_arrival
      : liveStop?.expected_arrival
      ? { time: liveStop.expected_arrival, date: journeyDate || null, display_date: toShortDateFromIso(journeyDate), is_dynamic: true, source: "LOKO" }
      : s.expected_arrival
      ? { time: s.expected_arrival, date: journeyDate || null, display_date: toShortDateFromIso(journeyDate), is_dynamic: true, source: "LOKO" }
      : null;

    const depExpectedObj = isDestStop || depActualObj
      ? null
      : liveStop?.expected_departure && typeof liveStop.expected_departure === "object"
      ? liveStop.expected_departure
      : liveStop?.expected_departure
      ? { time: liveStop.expected_departure, date: journeyDate || null, display_date: toShortDateFromIso(journeyDate), is_dynamic: true, source: "LOKO" }
      : s.expected_departure
      ? { time: s.expected_departure, date: journeyDate || null, display_date: toShortDateFromIso(journeyDate), is_dynamic: true, source: "LOKO" }
      : null;

    const arrDelayMins = arrActualObj
      ? (liveStop?.delay_in_arrival ??
          (schArrTime
            ? computeDateAwareDelayMinutes(
                { time: schArrTime, date: schArrDate },
                arrActualObj,
                journeyDate
              )
            : null))
      : arrExpectedObj
      ? (liveStop?.delay_in_arrival ??
          (schArrTime
            ? computeDateAwareDelayMinutes(
                { time: schArrTime, date: schArrDate },
                arrExpectedObj,
                journeyDate
              )
            : null))
      : null;
    const depDelayMins = depActualObj
      ? (liveStop?.delay_in_departure ??
          (schDepTime
            ? computeDateAwareDelayMinutes(
                { time: schDepTime, date: schDepDate },
                depActualObj,
                journeyDate
              )
            : null))
      : depExpectedObj
      ? (liveStop?.delay_in_departure ??
          (schDepTime
            ? computeDateAwareDelayMinutes(
                { time: schDepTime, date: schDepDate },
                depExpectedObj,
                journeyDate
              )
            : null))
      : null;

    const scheduledHaltMins =
      !isOriginStop && !isDestStop
        ? computeHaltMinutes(schArrTime, schArrDate, schDepTime, schDepDate, journeyDate)
        : null;
    const actualHaltMins =
      !isOriginStop && !isDestStop && arrActualObj?.time && depActualObj?.time
        ? computeHaltMinutes(arrActualObj.time, arrActualObj.date, depActualObj.time, depActualObj.date, journeyDate)
        : null;

    const rawStop = {
      is_origin: isOriginStop,
      is_destination: isDestStop,
      is_stopping: s.is_stopping,
      station_type: s.station_type || (isOriginStop ? "ORIGIN" : isDestStop ? "DESTINATION" : s.is_stopping === false ? "PASS_THROUGH" : "HALT"),
      arrival: { actual: arrActualObj },
      departure: { actual: depActualObj },
    };
    const isCompletePair = isAtomicActualPairComplete(rawStop, {
      isOrigin: isOriginStop,
      isDest: isDestStop,
    });

    const hasAnyActual = isValidActualTimingBlock(arrActualObj) || isValidActualTimingBlock(depActualObj);
    const actualStatus =
      s.is_stopping === false
        ? "UNRESOLVED"
        : isCompletePair
        ? "COMPLETE"
        : hasAnyActual
        ? "PARTIAL"
        : "PENDING";

    return {
      sequence: s.sequence,
      station_code: s.station_code,
      station_name: s.station_name,
      distance_km: s.distance_km,
      journey_day: s.journey_day,
      platform: liveStop?.platform || s.platform || null,
      departed: liveStop?.departed ?? null,
      halt_minutes: (isCompletePair && actualHaltMins !== null) ? actualHaltMins : (scheduledHaltMins ?? null),
      halt_is_actual: isCompletePair && actualHaltMins !== null,
      actual_timing_status: actualStatus,
      station_type: rawStop.station_type,
      is_stopping: s.is_stopping,
      is_origin: isOriginStop,
      is_destination: isDestStop,
      latitude: s.latitude,
      longitude: s.longitude,
      arrival: {
        scheduled: schArrTime
          ? { time: schArrTime, date: schArrDate, display_date: toShortDateFromIso(schArrDate) }
          : null,
        actual: arrActualObj,
        expected: arrExpectedObj,
        delay_minutes: arrActualObj ? arrDelayMins : null,
        delay: arrActualObj ? formatDelayLabel(arrDelayMins) : null,
        expected_delay_minutes: !arrActualObj && arrExpectedObj ? arrDelayMins : null,
      },
      departure: {
        scheduled: schDepTime
          ? { time: schDepTime, date: schDepDate, display_date: toShortDateFromIso(schDepDate) }
          : null,
        actual: depActualObj,
        expected: depExpectedObj,
        delay_minutes: depActualObj ? depDelayMins : null,
        delay: depActualObj ? formatDelayLabel(depDelayMins) : null,
        expected_delay_minutes: !depActualObj && depExpectedObj ? depDelayMins : null,
      },
    };
  });

  const trainName =
    schedule?.train_name ||
    liveStatus?.train_name ||
    liveRecord?.train_name ||
    fallbackRouteData?.basic?.train_name ||
    "";

  const category = resolveTrainCategory({
    trainName,
    explicitCategory:
      liveRecord?.train_category ||
      fallbackRouteData?.basic?.train_category ||
      fallbackRouteData?.basic?.train_type ||
      null,
  });

  const routeLabel =
    origin && destination
      ? `${origin.station_name} → ${destination.station_name}`
      : fallbackRouteData?.basic?.route_name || null;

  const runsOnDays =
    schedule?.runs_on_days ??
    fallbackRouteData?.basic?.running_days ??
    null;
  const scheduledOnDate =
    runsOnDays && journeyDate
      ? isTrainScheduledOnDate(runsOnDays, journeyDate)
      : null;
  const rawHistStatus = String(effectiveLiveStatus?.journey_status || "").toUpperCase();
  let historicalStatus = null;
  let historicalStatusLabel = null;
  const originStopForCheck = stations.length > 0 ? stations[0] : null;
  const originHasActualDep = Boolean(
    isValidActualTimingBlock(originStopForCheck?.departure?.actual)
  );
  const anyStopPastOriginHasActual = stations.slice(1).some(
    (s) =>
      isValidActualTimingBlock(s?.arrival?.actual) ||
      isValidActualTimingBlock(s?.departure?.actual)
  );
  const effectiveJdForCheck = journeyDate || effectiveLiveStatus?.journey_date || null;
  const originSchedDepTime = originStopForCheck?.departure?.scheduled?.time || null;
  let isBeforeScheduledOriginDep = false;
  if (effectiveJdForCheck && originSchedDepTime) {
    const depMs = Date.parse(`${effectiveJdForCheck}T${originSchedDepTime}:00+05:30`);
    if (Number.isFinite(depMs) && Date.now() < depMs) {
      isBeforeScheduledOriginDep = true;
    }
  }

  let resolvedJourneyStatus = isFuture
    ? scheduledOnDate === false
      ? "NOT_SCHEDULED"
      : "YET_TO_START"
    : isHistorical
    ? rawHistStatus || "HISTORICAL"
    : effectiveLiveStatus?.journey_status ||
      (originHasActualDep || anyStopPastOriginHasActual ? "RUNNING" : "YET_TO_START");

  // Pre-departure guard: before scheduled origin departure with no verified actual departure,
  // parked coordinates or unverified RUNNING provider strings must NOT mark the train RUNNING.
  if (
    !isNonLiveMode &&
    isBeforeScheduledOriginDep &&
    !originHasActualDep &&
    !anyStopPastOriginHasActual &&
    !["CANCELLED", "NOT_OPERATED", "DELAYED"].includes(String(resolvedJourneyStatus).toUpperCase())
  ) {
    resolvedJourneyStatus = "YET_TO_START";
  }

  const suppressActivePosition =
    isNonLiveMode ||
    ["YET_TO_START", "CANCELLED", "NOT_OPERATED", "SCHEDULED", "STATUS_UNAVAILABLE"].includes(
      String(resolvedJourneyStatus || "").toUpperCase()
    );

  if (isHistorical) {
    if (rawHistStatus.includes("CANCEL")) {
      historicalStatus = "CANCELLED";
      historicalStatusLabel = `CANCELLED ON ${journeyDate}`;
      resolvedJourneyStatus = "CANCELLED";
    } else if (scheduledOnDate === false) {
      historicalStatus = "NOT_SCHEDULED";
      historicalStatusLabel = "NOT SCHEDULED ON THIS DATE";
      resolvedJourneyStatus = "NOT_SCHEDULED";
    } else if (rawHistStatus === "COMPLETED") {
      historicalStatus = "COMPLETED";
      historicalStatusLabel = "Completed";
      resolvedJourneyStatus = "COMPLETED";
    } else {
      historicalStatus = "UNAVAILABLE";
      historicalStatusLabel = "Historical journey status unavailable";
      resolvedJourneyStatus = "HISTORICAL";
    }
  }

  // Enrich strictly upcoming stations with date-aware ETA/calculated estimates (never touching actual fields)
  const finalStations =
    !isNonLiveMode && resolvedJourneyStatus === "RUNNING"
      ? populateUpcomingStationEstimates(stations, {
          journeyDate: journeyDate || effectiveLiveStatus?.journey_date || null,
          journeyStatus: resolvedJourneyStatus,
          currentStationIdx: currentIdx,
          observedDelayMinutes: delayMins,
        })
      : stations;

  const train = {
    train_number: String(trainNumber || ""),
    train_name: trainName,
    category,
    service_type:
      fallbackRouteData?.basic?.service_type ||
      category ||
      null,
    display_category:
      fallbackRouteData?.basic?.display_category ||
      category ||
      null,
    data_mode: dataMode,
    journey_date: journeyDate || effectiveLiveStatus?.journey_date || null,
    instance_key: computeJourneyInstanceKey(
      trainNumber,
      journeyDate || effectiveLiveStatus?.journey_date || null,
      effectiveLiveRecord?.day_offset ?? null
    ),
    day_offset: effectiveLiveRecord?.day_offset ?? null,
    runs_on_days: runsOnDays,
    scheduled_on_date: scheduledOnDate,
    journey_status: resolvedJourneyStatus,
    historical_status: historicalStatus,
    historical_status_label: historicalStatusLabel,
    route: routeLabel,
    total_distance_km: totalDist,
    current_distance_km:
      historicalStatus === "COMPLETED" && totalDist !== null ? totalDist : coveredDist,
    progress_percentage:
      historicalStatus === "COMPLETED" ? 100 : progressPct,
    delay_minutes: delayMins,
    speed_kmph: isNonLiveMode
      ? null
      : toFiniteNumber(effectiveLiveStatus?.speed) ??
        toFiniteNumber(effectiveLiveRecord?.speed) ??
        null,
    bearing: isNonLiveMode
      ? null
      : toFiniteNumber(effectiveLiveStatus?.bearing) ??
        toFiniteNumber(effectiveLiveRecord?.bearing) ??
        null,
    data_source: schedule || effectiveLiveStatus || effectiveLiveRecord ? "LOKO" : "TRAINTRACK_FALLBACK",
    schedule_source: schedule
      ? (useStatusEventsAsPrimary ? "LOKO_STATUS" : "LOKO")
      : useStatusEventsAsPrimary
      ? "LOKO_STATUS"
      : fallbackRouteData
      ? "TRAINTRACK_CATALOGUE"
      : "UNAVAILABLE",
    catalogue_has_passthroughs: catalogueStops.some((s) => s.is_stopping === false),
    current_position:
      !suppressActivePosition && (currentStop || currentCode)
        ? {
            station_code: currentStop?.station_code || currentCode,
            station_name:
              currentStop?.station_name ||
              effectiveLiveStatus?.current_station_name ||
              currentCode,
            updated_at:
              effectiveLiveStatus?.source_updated_at ||
              effectiveLiveRecord?.observation_timestamp ||
              effectiveLiveRecord?.feed_timestamp ||
              null,
          }
        : null,
    upcoming_station:
      !suppressActivePosition && (nextStop || nextCode)
        ? {
            station_code: nextStop?.station_code || nextCode,
            station_name:
              nextStop?.station_name || effectiveLiveStatus?.next_station_name || nextCode,
          }
        : null,
    stations: finalStations,
  };

  const position = {
    train_number: String(trainNumber || ""),
    journey_date: train.journey_date,
    position_status: suppressActivePosition
      ? "POSITION_UNAVAILABLE"
      : effectiveLiveStatus?.journey_status === "RUNNING" &&
        effectiveLiveStatus?.departed_cur_stn === false &&
        Boolean(currentStop || currentCode)
      ? "CONFIRMED_AT_STATION"
      : hasCoords
      ? "ESTIMATED_IN_TRANSIT"
      : "POSITION_UNAVAILABLE",
    confidence_level: suppressActivePosition ? "NONE" : hasCoords ? "HIGH" : "LOW",
    confidence_score: suppressActivePosition ? 0 : hasCoords ? 0.9 : 0,
    latitude: suppressActivePosition ? null : hasCoords ? lat : null,
    longitude: suppressActivePosition ? null : hasCoords ? lon : null,
    approximation_method: isFuture
      ? "FUTURE_MODE"
      : isHistorical
      ? "HISTORICAL_MODE"
      : !suppressActivePosition && hasCoords
      ? effectiveLiveStatus?.position_method || "PROVIDER_REPORTED"
      : "UNAVAILABLE",
    source: isFuture
      ? "FUTURE"
      : isHistorical
      ? "HISTORICAL"
      : !suppressActivePosition && (effectiveLiveStatus || effectiveLiveRecord)
      ? "LOKO"
      : "UNAVAILABLE",
    last_departed_station: suppressActivePosition ? null : train.current_position,
    upcoming_station: suppressActivePosition ? null : train.upcoming_station,
    source_updated_at: suppressActivePosition
      ? null
      : effectiveLiveStatus?.source_updated_at ||
        effectiveLiveRecord?.observation_timestamp ||
        effectiveLiveRecord?.feed_timestamp ||
        null,
    calculated_at: new Date().toISOString(),
  };

  return { train, position };
}

/**
 * Merge supplemental NTES actual & expected arrival/departure times onto an existing
 * Loko-powered train object without overwriting Loko schedule, position, or
 * recorded Loko actuals when NTES is missing a station or only has estimates.
 */
export function mergeNtesActualTimes(trainData, ntesData) {
  if (!trainData || !ntesData || !Array.isArray(ntesData.stations)) {
    return trainData;
  }

  // Strict journey-instance isolation: never merge NTES events from another train/date
  const baseTn = toCleanString(trainData.train_number);
  const ntesTn = toCleanString(ntesData.train_number);
  if (baseTn && ntesTn && baseTn !== ntesTn) {
    return trainData;
  }
  const baseJd = normalizeJourneyDate(trainData.journey_date);
  const ntesJd = normalizeJourneyDate(ntesData.journey_date);
  if (baseJd && ntesJd && baseJd !== ntesJd) {
    return trainData;
  }

  const byCodeQueue = new Map();
  const byStrictNameQueue = new Map();
  const byLooseNameQueue = new Map();
  ntesData.stations.forEach((st, idx) => {
    const code = String(st?.station_code || "").trim().toUpperCase();
    const strictName = normalizeStationNameStrict(st?.station_name);
    const looseName = normalizeStationNameLoose(st?.station_name);
    if (code) {
      for (const eq of getStationCodeEquivalents(code)) {
        if (!byCodeQueue.has(eq)) byCodeQueue.set(eq, []);
        byCodeQueue.get(eq).push({ st, idx });
      }
    }
    if (strictName) {
      if (!byStrictNameQueue.has(strictName)) byStrictNameQueue.set(strictName, []);
      byStrictNameQueue.get(strictName).push({ st, idx });
    }
    if (looseName) {
      if (!byLooseNameQueue.has(looseName)) byLooseNameQueue.set(looseName, []);
      byLooseNameQueue.get(looseName).push({ st, idx });
    }
  });

  let lastMatchedNtesIdx = -1;
  const missingFromLokoEvents = [];
  const ntesSuppliedEvents = [];
  const ntesDisagreements = [];
  const updatedStations = (trainData.stations || []).map((st, stIdx) => {
    const code = String(st?.station_code || "").trim().toUpperCase();
    const strictName = normalizeStationNameStrict(st?.station_name);
    const looseName = normalizeStationNameLoose(st?.station_name);
    const codeCandidates = code ? byCodeQueue.get(code) || [] : [];
    const strictNameCandidates = strictName ? byStrictNameQueue.get(strictName) || [] : [];
    const looseNameCandidates = looseName ? byLooseNameQueue.get(looseName) || [] : [];

    // Strict order-preserving matching:
    // 1. Exact/alias station code after last matched index
    // 2. Exact normalized station name after last matched index (when NTES omits station_code)
    // 3. Suffix-normalized station name after last matched index (ONLY if unambiguous or matches distance)
    let picked = codeCandidates.find((c) => c.idx > lastMatchedNtesIdx) || null;
    if (!picked) {
      picked = strictNameCandidates.find((c) => c.idx > lastMatchedNtesIdx) || null;
    }
    if (!picked && looseNameCandidates.length > 0) {
      const forwardLoose = looseNameCandidates.filter((c) => c.idx > lastMatchedNtesIdx);
      if (forwardLoose.length === 1) {
        const cand = forwardLoose[0];
        const candCode = String(cand.st?.station_code || "").trim().toUpperCase();
        // Never cross-match two DIFFERENT known station codes (e.g. LKO vs LJN)
        if (!code || !candCode || areStationCodesEquivalent(code, candCode)) {
          picked = cand;
        }
      }
    }

    const ntesSt = picked?.st || null;
    if (picked && picked.idx > lastMatchedNtesIdx) {
      lastMatchedNtesIdx = picked.idx;
    }
    if (!ntesSt) return st;

    const isOrigin = Boolean(st.is_origin) || stIdx === 0;
    const isDest = Boolean(st.is_destination) || stIdx === (trainData.stations || []).length - 1;

    const arrRaw = ntesSt.arrival?.actual || null;
    const depRaw = ntesSt.departure?.actual || null;
    const arrActualTime = cleanTime(arrRaw?.time ?? arrRaw);
    const depActualTime = cleanTime(depRaw?.time ?? depRaw);
    const arrDisplayDate = normalizeProviderShortDate(arrRaw?.date) || null;
    const depDisplayDate = normalizeProviderShortDate(depRaw?.date) || null;

    const arrIsDynamic = Boolean(arrRaw?.is_dynamic);
    const depIsDynamic = Boolean(depRaw?.is_dynamic);

    // Strict provider priority: Loko FIRST -> NTES fallback ONLY for missing actual values
    const lokoArrActual = isValidActualTimingBlock(st.arrival?.actual)
      ? st.arrival.actual
      : null;
    const lokoDepActual = isValidActualTimingBlock(st.departure?.actual)
      ? st.departure.actual
      : null;

    const ntesArrActual =
      !isOrigin && arrActualTime && !arrIsDynamic
        ? {
            time: arrActualTime,
            date: arrRaw?.date || null,
            display_date: arrDisplayDate,
            is_dynamic: false,
            source: "NTES",
          }
        : null;
    const ntesDepActual =
      !isDest && depActualTime && !depIsDynamic
        ? {
            time: depActualTime,
            date: depRaw?.date || null,
            display_date: depDisplayDate,
            is_dynamic: false,
            source: "NTES",
          }
        : null;

    const mergedArrActual = lokoArrActual || ntesArrActual || null;
    const mergedDepActual = lokoDepActual || ntesDepActual || null;

    // Preserve each genuine verified actual event independently (e.g., arrived at station, departure pending);
    // only reject when BOTH exist and are chronologically conflicting (departure before arrival).
    const pairChronValid = areActualTimingsChronologicallyValid(
      mergedArrActual,
      mergedDepActual,
      trainData.journey_date
    );
    const finalArrActual = pairChronValid ? mergedArrActual : (lokoArrActual || null);
    const finalDepActual = pairChronValid ? mergedDepActual : (lokoDepActual || null);
    const pairComplete = isAtomicActualPairComplete(
      {
        is_origin: isOrigin,
        is_destination: isDest,
        is_stopping: st.is_stopping,
        station_type: st.station_type,
        arrival: { actual: finalArrActual },
        departure: { actual: finalDepActual },
      },
      { isOrigin, isDest }
    );
    const hasAnyFinalActual =
      isValidActualTimingBlock(finalArrActual) || isValidActualTimingBlock(finalDepActual);

    // Keep estimated times strictly in `expected` (never inside `actual`)
    const finalArrExpected = finalArrActual
      ? null
      : !isOrigin && arrActualTime && arrIsDynamic
      ? {
          time: arrActualTime,
          date: arrRaw?.date || null,
          display_date: arrDisplayDate,
          is_dynamic: true,
          source: "NTES",
        }
      : st.arrival?.expected || null;

    const finalDepExpected = finalDepActual
      ? null
      : !isDest && depActualTime && depIsDynamic
      ? {
          time: depActualTime,
          date: depRaw?.date || null,
          display_date: depDisplayDate,
          is_dynamic: true,
          source: "NTES",
        }
      : st.departure?.expected || null;

    // Only compute delay when both scheduled and a complete validated actual pair exist
    const arrSchedTime = st.arrival?.scheduled?.time || null;
    const depSchedTime = st.departure?.scheduled?.time || null;
    const finalArrDelayMins = finalArrActual
      ? finalArrActual.source === "NTES"
        ? (ntesSt.arrival?.delay_minutes ??
            (arrSchedTime
              ? computeDateAwareDelayMinutes(
                  st.arrival?.scheduled,
                  finalArrActual,
                  trainData.journey_date
                )
              : null))
        : (st.arrival?.delay_minutes ??
            (arrSchedTime
              ? computeDateAwareDelayMinutes(
                  st.arrival?.scheduled,
                  finalArrActual,
                  trainData.journey_date
                )
              : null))
      : null;
    const finalDepDelayMins = finalDepActual
      ? finalDepActual.source === "NTES"
        ? (ntesSt.departure?.delay_minutes ??
            (depSchedTime
              ? computeDateAwareDelayMinutes(
                  st.departure?.scheduled,
                  finalDepActual,
                  trainData.journey_date
                )
              : null))
        : (st.departure?.delay_minutes ??
            (depSchedTime
              ? computeDateAwareDelayMinutes(
                  st.departure?.scheduled,
                  finalDepActual,
                  trainData.journey_date
                )
              : null))
      : null;

    const finalArrExpectedDelay = !finalArrActual && finalArrExpected
      ? (arrIsDynamic ? (ntesSt.arrival?.delay_minutes ?? null) : (st.arrival?.expected_delay_minutes ?? null))
      : null;
    const finalDepExpectedDelay = !finalDepActual && finalDepExpected
      ? (depIsDynamic ? (ntesSt.departure?.delay_minutes ?? null) : (st.departure?.expected_delay_minutes ?? null))
      : null;

    const actualHaltMins =
      pairComplete && !isOrigin && !isDest && finalArrActual?.time && finalDepActual?.time
        ? computeHaltMinutes(
            finalArrActual.time,
            finalArrActual.date,
            finalDepActual.time,
            finalDepActual.date,
            trainData.journey_date
          )
        : null;

    const arrSource = finalArrActual?.source || null;
    const depSource = finalDepActual?.source || null;
    if (ntesArrActual && lokoArrActual && ntesArrActual.time !== lokoArrActual.time) {
      ntesDisagreements.push({
        station_code: code || st.station_code,
        event: "arrival",
        loko_time: lokoArrActual.time,
        ntes_time: ntesArrActual.time,
        chosen_source: "LOKO",
      });
    }
    if (ntesDepActual && lokoDepActual && ntesDepActual.time !== lokoDepActual.time) {
      ntesDisagreements.push({
        station_code: code || st.station_code,
        event: "departure",
        loko_time: lokoDepActual.time,
        ntes_time: ntesDepActual.time,
        chosen_source: "LOKO",
      });
    }
    if (!isOrigin && !lokoArrActual && ntesArrActual) {
      ntesSuppliedEvents.push({ station_code: code || st.station_code, event: "arrival" });
    }
    if (!isDest && !lokoDepActual && ntesDepActual) {
      ntesSuppliedEvents.push({ station_code: code || st.station_code, event: "departure" });
    }
    if (!isOrigin && !lokoArrActual) {
      missingFromLokoEvents.push({ station_code: code || st.station_code, event: "arrival" });
    }
    if (!isDest && !lokoDepActual) {
      missingFromLokoEvents.push({ station_code: code || st.station_code, event: "departure" });
    }

    // Preserve Loko station_type, is_stopping, and scheduled times; fill missing platform from NTES
    return {
      ...st,
      platform: st.platform || cleanPlatform(ntesSt.platform) || null,
      halt_minutes: actualHaltMins ?? st.halt_minutes ?? null,
      halt_is_actual: actualHaltMins !== null,
      actual_timing_status: pairComplete ? "COMPLETE" : hasAnyFinalActual ? "PARTIAL" : "UNRESOLVED",
      arrival_source: arrSource,
      departure_source: depSource,
      freshness_status: pairComplete ? "COMPLETE" : hasAnyFinalActual ? "PARTIAL" : "UNAVAILABLE",
      arrival: {
        ...st.arrival,
        actual: finalArrActual,
        expected: finalArrExpected,
        delay_minutes: finalArrDelayMins,
        delay: formatDelayLabel(finalArrDelayMins),
        expected_delay_minutes: finalArrExpectedDelay,
      },
      departure: {
        ...st.departure,
        actual: finalDepActual,
        expected: finalDepExpected,
        delay_minutes: finalDepDelayMins,
        delay: formatDelayLabel(finalDepDelayMins),
        expected_delay_minutes: finalDepExpectedDelay,
      },
    };
  });

  const timingDiagnostics = {
    ntes_fallback_attempted: true,
    missing_from_loko: missingFromLokoEvents,
    ntes_supplied: ntesSuppliedEvents,
    disagreements: ntesDisagreements,
  };

  if (trainData.data_mode !== "HISTORICAL") {
    return {
      ...trainData,
      stations: updatedStations,
      timing_diagnostics: timingDiagnostics,
    };
  }

  const ntesStatusRaw = String(ntesData.journey_status || "").toUpperCase();
  const hasAnyRecordedActual = updatedStations.some(
    (s) => Boolean(s.arrival?.actual?.time) || Boolean(s.departure?.actual?.time)
  );
  const destStation = updatedStations[updatedStations.length - 1];
  const destHasActual = Boolean(
    destStation?.arrival?.actual?.time || destStation?.departure?.actual?.time
  );

  let historicalStatus = trainData.historical_status;
  let historicalStatusLabel = trainData.historical_status_label;
  let journeyStatus = trainData.journey_status;
  let coveredKm = trainData.current_distance_km;
  let progressPct = trainData.progress_percentage;

  if (ntesStatusRaw.includes("CANCEL")) {
    historicalStatus = "CANCELLED";
    historicalStatusLabel = `CANCELLED ON ${trainData.journey_date}`;
    journeyStatus = "CANCELLED";
  } else if (
    trainData.historical_status !== "NOT_SCHEDULED" &&
    (ntesStatusRaw === "COMPLETED" || destHasActual)
  ) {
    historicalStatus = "COMPLETED";
    historicalStatusLabel = "Completed";
    journeyStatus = "COMPLETED";
    if (typeof trainData.total_distance_km === "number") {
      coveredKm = trainData.total_distance_km;
    }
    progressPct = 100;
  } else if (hasAnyRecordedActual) {
    historicalStatus = "PARTIAL";
    historicalStatusLabel = "Ran · Operational details partially unavailable";
    if (journeyStatus === "NOT_SCHEDULED" || journeyStatus === "HISTORICAL") {
      journeyStatus = "HISTORICAL";
    }
  }

  return {
    ...trainData,
    journey_status: journeyStatus,
    historical_status: historicalStatus,
    historical_status_label: historicalStatusLabel,
    current_distance_km: coveredKm,
    progress_percentage: progressPct,
    stations: updatedStations,
    timing_diagnostics: timingDiagnostics,
  };
}

function normalizeMatchToken(val) {
  return String(val || "")
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, "");
}

export function findRouteValidatedStationIndex(
  stations = [],
  {
    currentCode = null,
    currentName = null,
    nextCode = null,
    currentDistanceKm = null,
  } = {}
) {
  if (!Array.isArray(stations) || stations.length === 0) return -1;

  const codeKey = String(currentCode || "").trim().toUpperCase();
  const nameKey = normalizeMatchToken(currentName);
  const nextKey = String(nextCode || "").trim().toUpperCase();
  const curKm =
    currentDistanceKm !== null &&
    currentDistanceKm !== undefined &&
    Number.isFinite(Number(currentDistanceKm))
      ? Number(currentDistanceKm)
      : null;

  if (!codeKey && !nameKey) return -1;

  const candidates = [];
  stations.forEach((s, idx) => {
    const sCode = String(s?.station_code || "").trim().toUpperCase();
    const sName = normalizeMatchToken(s?.station_name);
    if ((codeKey && sCode === codeKey) || (!codeKey && nameKey && sName === nameKey) || (nameKey && sName === nameKey)) {
      candidates.push(idx);
    }
  });

  if (candidates.length === 0) return -1;
  if (candidates.length === 1) return candidates[0];

  // Disambiguate repeated station visits using next station sequence & railway km
  let bestIdx = candidates[0];
  let bestScore = Infinity;

  for (const idx of candidates) {
    let score = 0;
    if (nextKey) {
      const nextAfter = stations.findIndex(
        (s, j) =>
          j > idx && String(s?.station_code || "").trim().toUpperCase() === nextKey
      );
      score += nextAfter > idx ? (nextAfter - idx) * 10 : 10000;
    }
    const stKm = stations[idx]?.distance_km;
    if (curKm !== null && typeof stKm === "number" && (stKm > 0 || idx === 0)) {
      score += Math.abs(stKm - curKm);
    }
    if (score < bestScore) {
      bestScore = score;
      bestIdx = idx;
    }
  }

  return bestIdx;
}

/**
 * Shared timeline grouping algorithm: collapses consecutive validated
 * PASS_THROUGH stations between consecutive HALT/ORIGIN/DESTINATION stops,
 * while always keeping the current station visible outside collapsed groups.
 */
export function buildTimelineGroups(
  stations = [],
  {
    currentCode = null,
    currentName = null,
    nextCode = null,
    currentDistanceKm = null,
    allowLazySegments = false,
    resolvedDepartedIdx = null,
  } = {}
) {
  if (!Array.isArray(stations) || stations.length === 0) {
    return {
      items: [],
      hasPassThroughStations: false,
      groupCount: 0,
      groupedStationCount: 0,
      departedIdx: -1,
    };
  }

  const departedIdx =
    typeof resolvedDepartedIdx === "number" && resolvedDepartedIdx >= 0
      ? resolvedDepartedIdx
      : findRouteValidatedStationIndex(stations, {
          currentCode,
          currentName,
          nextCode,
          currentDistanceKm,
        });

  const items = [];
  let buffer = [];
  let hasPassThroughStations = false;
  let groupCount = 0;
  let groupedStationCount = 0;
  const haltCounts = {};
  let prevHaltMeta = null;

  const makeSegmentKey = (fromMeta, toMeta) => {
    const f = fromMeta ? `${fromMeta.code}#${fromMeta.occ}` : "START";
    const t = toMeta ? `${toMeta.code}#${toMeta.occ}` : "END";
    return `seg:${f}->${t}`;
  };

  const flushBuffer = (nextHaltMeta) => {
    if (buffer.length === 0) return;
    groupCount += 1;
    groupedStationCount += buffer.length;
    const firstIdx = buffer[0].idx;
    const lastIdx = buffer[buffer.length - 1].idx;
    const segKey = prevHaltMeta && nextHaltMeta
      ? makeSegmentKey(prevHaltMeta, nextHaltMeta)
      : `pt-${firstIdx}-${lastIdx}`;
    items.push({
      type: "passthrough-group",
      key: segKey,
      count: buffer.length,
      stations: buffer,
      fromCode: prevHaltMeta?.code || null,
      fromOcc: prevHaltMeta?.occ || 1,
      toCode: nextHaltMeta?.code || null,
      toOcc: nextHaltMeta?.occ || 1,
    });
    buffer = [];
  };

  stations.forEach((st, idx) => {
    const isOrigin = st.station_type === "ORIGIN" || Boolean(st.is_origin) || idx === 0;
    const isDestination =
      st.station_type === "DESTINATION" ||
      Boolean(st.is_destination) ||
      idx === stations.length - 1;
    const isDeparted = idx === departedIdx;
    const isPassThrough =
      !isOrigin &&
      !isDestination &&
      (st.station_type === "PASS_THROUGH" || st.is_stopping === false);

    if (isPassThrough) hasPassThroughStations = true;

    const entry = {
      st,
      idx,
      isOrigin,
      isDestination,
      isDeparted,
      departedIdx,
    };

    if (isPassThrough && !isDeparted) {
      buffer.push(entry);
    } else {
      let curHaltMeta = null;
      if (!isPassThrough) {
        const code = String(st.station_code || "").trim().toUpperCase();
        if (code) {
          haltCounts[code] = (haltCounts[code] || 0) + 1;
          curHaltMeta = { code, occ: haltCounts[code], idx };
        }
      }

      if (buffer.length > 0) {
        flushBuffer(curHaltMeta);
      } else if (
        allowLazySegments &&
        prevHaltMeta &&
        curHaltMeta &&
        prevHaltMeta.code !== curHaltMeta.code
      ) {
        items.push({
          type: "passthrough-segment",
          key: makeSegmentKey(prevHaltMeta, curHaltMeta),
          fromCode: prevHaltMeta.code,
          fromOcc: prevHaltMeta.occ,
          toCode: curHaltMeta.code,
          toOcc: curHaltMeta.occ,
          fromIdx: prevHaltMeta.idx,
          toIdx: curHaltMeta.idx,
        });
      }

      if (curHaltMeta) {
        prevHaltMeta = curHaltMeta;
      }
      items.push({ type: "station", ...entry });
    }
  });
  flushBuffer(null);

  return {
    items,
    hasPassThroughStations,
    groupCount,
    groupedStationCount,
    departedIdx,
  };
}

/**
 * Mark any remaining PENDING actual timing states as UNRESOLVED after an
 * upstream fetch completes, times out, or fails so skeletons never spin forever.
 */
export function finalizeUnresolvedStations(trainObj) {
  if (!trainObj || !Array.isArray(trainObj.stations)) return trainObj;
  let changed = false;
  const updated = trainObj.stations.map((st) => {
    if (st?.actual_timing_status !== "PENDING") return st;
    changed = true;
    return { ...st, actual_timing_status: "UNRESOLVED" };
  });
  return changed ? { ...trainObj, stations: updated } : trainObj;
}

/**
 * Deterministic fingerprint of operational timings and current position
 * so refreshes can honestly distinguish fresh updates from unchanged upstream data.
 */
export function computeTrainTimingsFingerprint(trainObj) {
  if (!trainObj) return "";
  const curCode = String(trainObj.current_position?.station_code || "").toUpperCase();
  const nextCode = String(trainObj.upcoming_station?.station_code || "").toUpperCase();
  const status = String(trainObj.journey_status || "").toUpperCase();
  const delay = trainObj.delay_minutes ?? "";
  const dist = trainObj.current_distance_km ?? "";
  const stopParts = (Array.isArray(trainObj.stations) ? trainObj.stations : []).map((st) => {
    const code = String(st?.station_code || "").toUpperCase();
    const aa = st?.arrival?.actual?.time || "";
    const da = st?.departure?.actual?.time || "";
    const ad = st?.arrival?.actual?.date || "";
    const dd = st?.departure?.actual?.date || "";
    const pf = st?.platform || "";
    const dep = st?.departed === true ? "1" : st?.departed === false ? "0" : "";
    return `${code}:${aa}@${ad}|${da}@${dd}|${pf}|${dep}`;
  });
  return `${status}|${curCode}|${nextCode}|${delay}|${dist}|${stopParts.join(";")}`;
}

/**
 * Non-destructively merge a fresh normalized Loko liveStatus into an existing
 * train object (preserving repeated station order, aliases, midnight rollovers,
 * and NEVER overwriting a valid recorded actual timing with null/missing/ETA).
 */
export function mergeLiveStatusActuals(trainData, liveStatus) {
  if (!trainData || !liveStatus || !Array.isArray(trainData.stations)) {
    return trainData;
  }

  // Strict journey-instance isolation: never merge events from another train/date
  const baseTn = toCleanString(trainData.train_number);
  const liveTn = toCleanString(liveStatus.train_number);
  if (baseTn && liveTn && baseTn !== liveTn) {
    return trainData;
  }
  const baseJd = normalizeJourneyDate(trainData.journey_date);
  const liveJd = normalizeJourneyDate(liveStatus.journey_date);
  if (baseJd && liveJd && baseJd !== liveJd) {
    return trainData;
  }

  // Stale-response guard: ignore older snapshots arriving after newer verified updates
  const prevUpdatedMs = Date.parse(String(trainData.current_position?.updated_at || ""));
  const liveUpdatedMs = Date.parse(String(liveStatus.source_updated_at || ""));
  if (Number.isFinite(prevUpdatedMs) && Number.isFinite(liveUpdatedMs) && liveUpdatedMs < prevUpdatedMs) {
    return trainData;
  }

  const liveEvents = Array.isArray(liveStatus.station_events)
    ? liveStatus.station_events
    : [];
  const liveByCodeQueue = new Map();
  const liveByStrictNameQueue = new Map();
  liveEvents.forEach((ev, evIdx) => {
    const c = ev?.station_code;
    if (c) {
      for (const eq of getStationCodeEquivalents(c)) {
        if (!liveByCodeQueue.has(eq)) liveByCodeQueue.set(eq, []);
        liveByCodeQueue.get(eq).push({ ev, evIdx });
      }
    }
    const sn = normalizeStationNameStrict(ev?.station_name);
    if (sn) {
      if (!liveByStrictNameQueue.has(sn)) liveByStrictNameQueue.set(sn, []);
      liveByStrictNameQueue.get(sn).push({ ev, evIdx });
    }
  });

  let lastLiveEvIdx = -1;
  const totalStops = trainData.stations.length;
  const mergedStations = trainData.stations.map((st, idx) => {
    const codeUpper = toCleanString(st?.station_code)?.toUpperCase() || null;
    const strictName = normalizeStationNameStrict(st?.station_name);
    const isOrigin = Boolean(st?.is_origin) || idx === 0;
    const isDest = Boolean(st?.is_destination) || idx === totalStops - 1;

    let liveStop = null;
    if (codeUpper && liveByCodeQueue.has(codeUpper)) {
      const cands = liveByCodeQueue.get(codeUpper);
      const picked = cands.find((c) => c.evIdx > lastLiveEvIdx) || null;
      if (picked) {
        liveStop = picked.ev;
        lastLiveEvIdx = picked.evIdx;
      }
    }
    if (!liveStop && strictName && liveByStrictNameQueue.has(strictName)) {
      const cands = liveByStrictNameQueue.get(strictName);
      const picked =
        cands.find((c) => {
          if (c.evIdx <= lastLiveEvIdx) return false;
          const evCode = toCleanString(c.ev?.station_code)?.toUpperCase();
          return !codeUpper || !evCode || areStationCodesEquivalent(codeUpper, evCode);
        }) || null;
      if (picked) {
        liveStop = picked.ev;
        lastLiveEvIdx = picked.evIdx;
      }
    }

    if (!liveStop) return st;

    const prevArrActual = isValidActualTimingBlock(st.arrival?.actual)
      ? st.arrival.actual
      : null;
    const prevDepActual = isValidActualTimingBlock(st.departure?.actual)
      ? st.departure.actual
      : null;
    const freshArrActual = !isOrigin && isValidActualTimingBlock(liveStop.actual_arrival)
      ? liveStop.actual_arrival
      : null;
    const freshDepActual = !isDest && isValidActualTimingBlock(liveStop.actual_departure)
      ? liveStop.actual_departure
      : null;

    // Never overwrite valid existing actuals with missing/ETA values
    const mergedArrActual = freshArrActual || prevArrActual || null;
    const mergedDepActual = freshDepActual || prevDepActual || null;
    const arrRetainedUnconfirmed = Boolean(prevArrActual && !freshArrActual);
    const depRetainedUnconfirmed = Boolean(prevDepActual && !freshDepActual);

    const pairChronValid = areActualTimingsChronologicallyValid(
      mergedArrActual,
      mergedDepActual,
      trainData.journey_date
    );
    const finalArrActual = pairChronValid ? mergedArrActual : (prevArrActual || null);
    const finalDepActual = pairChronValid ? mergedDepActual : (prevDepActual || null);

    const arrWithMeta = finalArrActual
      ? arrRetainedUnconfirmed && finalArrActual === prevArrActual
        ? { ...finalArrActual, retained_unconfirmed: true }
        : { ...finalArrActual, retained_unconfirmed: false }
      : null;
    const depWithMeta = finalDepActual
      ? depRetainedUnconfirmed && finalDepActual === prevDepActual
        ? { ...finalDepActual, retained_unconfirmed: true }
        : { ...finalDepActual, retained_unconfirmed: false }
      : null;

    const pairComplete = isAtomicActualPairComplete(
      {
        is_origin: isOrigin,
        is_destination: isDest,
        is_stopping: st.is_stopping,
        station_type: st.station_type,
        arrival: { actual: arrWithMeta },
        departure: { actual: depWithMeta },
      },
      { isOrigin, isDest }
    );
    const hasAnyActual =
      isValidActualTimingBlock(arrWithMeta) || isValidActualTimingBlock(depWithMeta);

    const arrSched = st.arrival?.scheduled || liveStop.scheduled_arrival || null;
    const depSched = st.departure?.scheduled || liveStop.scheduled_departure || null;
    const arrDelayMins = arrWithMeta
      ? (freshArrActual ? liveStop.delay_in_arrival : st.arrival?.delay_minutes) ??
        (arrSched?.time
          ? computeDateAwareDelayMinutes(arrSched, arrWithMeta, trainData.journey_date)
          : null)
      : null;
    const depDelayMins = depWithMeta
      ? (freshDepActual ? liveStop.delay_in_departure : st.departure?.delay_minutes) ??
        (depSched?.time
          ? computeDateAwareDelayMinutes(depSched, depWithMeta, trainData.journey_date)
          : null)
      : null;

    const actualHaltMins =
      pairComplete && !isOrigin && !isDest && arrWithMeta?.time && depWithMeta?.time
        ? computeHaltMinutes(
            arrWithMeta.time,
            arrWithMeta.date,
            depWithMeta.time,
            depWithMeta.date,
            trainData.journey_date
          )
        : null;

    return {
      ...st,
      journey_day: st.journey_day || liveStop.journey_day || 1,
      platform: liveStop.platform || st.platform || null,
      departed: liveStop.departed ?? st.departed ?? null,
      halt_minutes: actualHaltMins ?? st.halt_minutes ?? null,
      halt_is_actual: actualHaltMins !== null,
      arrival_source: arrWithMeta?.source || null,
      departure_source: depWithMeta?.source || null,
      observation_timestamp: liveStatus.source_updated_at || st.observation_timestamp || null,
      freshness_status: pairComplete
        ? (arrWithMeta?.retained_unconfirmed || depWithMeta?.retained_unconfirmed ? "RETAINED" : "COMPLETE")
        : hasAnyActual
        ? "PARTIAL"
        : "UNAVAILABLE",
      actual_timing_status: pairComplete
        ? "COMPLETE"
        : hasAnyActual
        ? "PARTIAL"
        : st.actual_timing_status || "UNRESOLVED",
      arrival: {
        ...st.arrival,
        scheduled: arrSched,
        actual: arrWithMeta,
        expected: arrWithMeta ? null : (liveStop.expected_arrival || st.arrival?.expected || null),
        delay_minutes: arrDelayMins,
        delay: formatDelayLabel(arrDelayMins),
        expected_delay_minutes: !arrWithMeta
          ? (liveStop.expected_arrival ? liveStop.delay_in_arrival : st.arrival?.expected_delay_minutes ?? null)
          : null,
      },
      departure: {
        ...st.departure,
        scheduled: depSched,
        actual: depWithMeta,
        expected: depWithMeta ? null : (liveStop.expected_departure || st.departure?.expected || null),
        delay_minutes: depDelayMins,
        delay: formatDelayLabel(depDelayMins),
        expected_delay_minutes: !depWithMeta
          ? (liveStop.expected_departure ? liveStop.delay_in_departure : st.departure?.expected_delay_minutes ?? null)
          : null,
      },
    };
  });

  const nextCurCode =
    liveStatus.current_station_code || trainData.current_position?.station_code || null;
  const nextUpCode =
    liveStatus.next_station_code || trainData.upcoming_station?.station_code || null;
  const nextStatus =
    liveStatus.journey_status || trainData.journey_status || "SCHEDULED";
  const currentIdx = findRouteValidatedStationIndex(mergedStations, {
    currentCode: nextCurCode,
    currentName: liveStatus.current_station_name || trainData.current_position?.station_name,
    nextCode: nextUpCode,
    currentDistanceKm: liveStatus.current_distance_km ?? trainData.current_distance_km,
  });
  const currentStop = currentIdx >= 0 ? mergedStations[currentIdx] : null;
  const nextStop =
    currentIdx >= 0 && nextUpCode
      ? mergedStations.find(
          (s, i) =>
            i > currentIdx &&
            areStationCodesEquivalent(s?.station_code, nextUpCode)
        ) || resolveStationStop(mergedStations, nextUpCode)
      : resolveStationStop(mergedStations, nextUpCode);

  const nextDelay =
    typeof liveStatus.delay_minutes === "number"
      ? liveStatus.delay_minutes
      : trainData.delay_minutes;
  const nextCovered =
    typeof liveStatus.current_distance_km === "number"
      ? trainData.total_distance_km
        ? Math.max(0, Math.min(trainData.total_distance_km, Math.round(liveStatus.current_distance_km)))
        : Math.max(0, Math.round(liveStatus.current_distance_km))
      : trainData.current_distance_km;
  const nextProgressPct =
    trainData.total_distance_km > 0 && typeof nextCovered === "number"
      ? Math.max(0, Math.min(100, Math.round((nextCovered / trainData.total_distance_km) * 100)))
      : trainData.progress_percentage;

  const finalStations =
    trainData.data_mode !== "HISTORICAL" && nextStatus === "RUNNING"
      ? populateUpcomingStationEstimates(mergedStations, {
          journeyDate: trainData.journey_date || liveStatus.journey_date || null,
          journeyStatus: nextStatus,
          currentStationIdx: currentIdx,
          observedDelayMinutes: nextDelay,
        })
      : mergedStations;

  return {
    ...trainData,
    journey_status: nextStatus,
    delay_minutes: nextDelay,
    speed_kmph:
      typeof liveStatus.speed === "number" ? liveStatus.speed : trainData.speed_kmph,
    bearing:
      typeof liveStatus.bearing === "number" ? liveStatus.bearing : trainData.bearing,
    current_distance_km: nextCovered,
    progress_percentage: nextProgressPct,
    current_position:
      currentStop || nextCurCode
        ? {
            station_code: currentStop?.station_code || nextCurCode,
            station_name:
              currentStop?.station_name ||
              liveStatus.current_station_name ||
              trainData.current_position?.station_name ||
              nextCurCode,
            updated_at:
              liveStatus.source_updated_at ||
              trainData.current_position?.updated_at ||
              null,
          }
        : trainData.current_position,
    upcoming_station:
      nextStop || nextUpCode
        ? {
            station_code: nextStop?.station_code || nextUpCode,
            station_name:
              nextStop?.station_name ||
              liveStatus.next_station_name ||
              trainData.upcoming_station?.station_name ||
              nextUpCode,
          }
        : trainData.upcoming_station,
    stations: finalStations,
  };
}
