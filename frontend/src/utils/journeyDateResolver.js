function getIndiaCalendarParts(referenceInput) {
  const dateObj =
    referenceInput instanceof Date
      ? referenceInput
      : referenceInput
      ? new Date(referenceInput)
      : new Date();
  const safeDate = Number.isNaN(dateObj.getTime()) ? new Date() : dateObj;

  const values = Object.fromEntries(
    new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    })
      .formatToParts(safeDate)
      .filter((part) => part.type !== "literal")
      .map((part) => [part.type, part.value])
  );
  return {
    date: `${values.year}-${values.month}-${values.day}`,
    minutes: Number(values.hour) * 60 + Number(values.minute),
  };
}

export function getTodayISTDate(now = new Date()) {
  return getIndiaCalendarParts(now).date;
}

export function classifyJourneyDateRelation(journeyDate, now = new Date()) {
  const cleaned = parseValidDateOnly(journeyDate);
  if (!cleaned) return "UNKNOWN";
  const today = getTodayISTDate(now);
  if (cleaned < today) return "PAST";
  if (cleaned > today) return "FUTURE";
  return "TODAY";
}

export function computeJourneyInstanceKey(trainOrNumber, journeyDate = null, dayOffset = null) {
  if (trainOrNumber && typeof trainOrNumber === "object") {
    const tn = String(
      trainOrNumber.train_number ?? trainOrNumber.trainNumber ?? ""
    ).trim();
    const jd = parseValidDateOnly(
      trainOrNumber.journey_date ?? trainOrNumber.journeyDate
    );
    const off = parseNonNegativeInt(
      trainOrNumber.day_offset ?? trainOrNumber.dayOffset
    );
    if (jd) return `${tn}:${jd}`;
    if (off !== null) return `${tn}:offset_${off}`;
    return `${tn}:active`;
  }
  const tn = String(trainOrNumber ?? "").trim();
  const jd = parseValidDateOnly(journeyDate);
  const off = parseNonNegativeInt(dayOffset);
  if (jd) return `${tn}:${jd}`;
  if (off !== null) return `${tn}:offset_${off}`;
  return `${tn}:active`;
}

export function addCalendarDays(value, amount) {
  const [year, month, day] = String(value).split("-").map(Number);
  const shifted = new Date(Date.UTC(year, month - 1, day + amount));
  return `${shifted.getUTCFullYear()}-${String(shifted.getUTCMonth() + 1).padStart(
    2,
    "0"
  )}-${String(shifted.getUTCDate()).padStart(2, "0")}`;
}

function stationKey(value) {
  return String(value || "").trim().toLocaleUpperCase("en-IN");
}

function findMatchingStops(stops, value) {
  const key = stationKey(value);
  if (!key) return [];
  return stops.filter((stop) =>
    [stop.station_code, stop.station_name].some(
      (candidate) => stationKey(candidate) === key
    )
  );
}

function parseClock(value) {
  const match = /^(\d{1,2}):(\d{2})(?::\d{2})?$/.exec(String(value || "").trim());
  if (!match) return null;
  const hour = Number(match[1]);
  const minute = Number(match[2]);
  if (hour > 23 || minute > 59) return null;
  return hour * 60 + minute;
}

function parseValidDateOnly(value) {
  const cleaned = String(value || "").trim();
  return /^\d{4}-\d{2}-\d{2}$/.test(cleaned) ? cleaned : null;
}

function parseNonNegativeInt(value) {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isInteger(n) && n >= 0 ? n : null;
}

function pickBestStopPair(ordered, liveTrain) {
  const curMatches = findMatchingStops(ordered, liveTrain?.current_station);
  const nextMatches = findMatchingStops(ordered, liveTrain?.next_station);
  const curKm =
    liveTrain?.current_kilometre !== null &&
    liveTrain?.current_kilometre !== undefined &&
    liveTrain?.current_kilometre !== ""
      ? Number(liveTrain.current_kilometre)
      : null;

  let bestCur = curMatches[0] || null;
  let bestNext = nextMatches[0] || null;

  // Resolve repeated station visits using sequence progression & distance km
  if (curMatches.length > 0 && nextMatches.length > 0) {
    let bestScore = Infinity;
    for (const c of curMatches) {
      for (const n of nextMatches) {
        const cSeq = Number(c.sequence || 0);
        const nSeq = Number(n.sequence || 0);
        if (nSeq <= cSeq) continue;
        const seqGap = nSeq - cSeq;
        const kmDiff =
          Number.isFinite(curKm) && Number.isFinite(Number(c.distance_km))
            ? Math.abs(curKm - Number(c.distance_km))
            : 0;
        const score = seqGap * 100 + kmDiff;
        if (score < bestScore) {
          bestScore = score;
          bestCur = c;
          bestNext = n;
        }
      }
    }
  } else if (curMatches.length > 1 && Number.isFinite(curKm)) {
    bestCur = [...curMatches].sort(
      (a, b) =>
        Math.abs(curKm - Number(a.distance_km || 0)) -
        Math.abs(curKm - Number(b.distance_km || 0))
    )[0];
  }

  return { currentStop: bestCur, nextStop: bestNext };
}

function inferFromTimetable(liveTrain, routeIntelligence, refNow) {
  const stops = Array.isArray(routeIntelligence?.stops)
    ? routeIntelligence.stops
    : [];
  if (!liveTrain || stops.length < 2) {
    return {
      resolvedJourneyDate: null,
      resolutionSource: "MANUAL_REQUIRED",
      confidence: "NONE",
      evidence: { reason: "INSUFFICIENT_TIMETABLE" },
      resolutionStatus: "UNAVAILABLE",
    };
  }

  const ordered = [...stops].sort(
    (a, b) => Number(a.sequence || 0) - Number(b.sequence || 0)
  );
  const originIndex = Math.max(
    0,
    ordered.findIndex((stop) => stop.is_origin)
  );
  const origin = ordered[originIndex];
  const originDeparture = parseClock(origin?.scheduled_departure);
  const originDay = Number.isInteger(Number(origin?.journey_day))
    ? Number(origin.journey_day)
    : 1;

  if (originDeparture === null) {
    return {
      resolvedJourneyDate: null,
      resolutionSource: "MANUAL_REQUIRED",
      confidence: "NONE",
      evidence: { reason: "MISSING_ORIGIN_DEPARTURE" },
      resolutionStatus: "UNAVAILABLE",
    };
  }

  const { currentStop, nextStop } = pickBestStopPair(ordered, liveTrain);
  const curIdx = currentStop ? ordered.indexOf(currentStop) : -1;
  const nextIdx = nextStop ? ordered.indexOf(nextStop) : -1;
  const activeIdx = Math.max(curIdx, nextIdx);
  const activeStop = currentStop || nextStop;

  if (activeIdx < 0 || !activeStop) {
    return {
      resolvedJourneyDate: null,
      resolutionSource: "MANUAL_REQUIRED",
      confidence: "NONE",
      evidence: {
        reason: "UNMATCHED_ACTIVE_STATION",
        currentStation: liveTrain.current_station || null,
        nextStation: liveTrain.next_station || null,
      },
      resolutionStatus: "UNAVAILABLE",
    };
  }

  const delayRaw = Number(liveTrain.delay_minutes);
  const delayMins = Number.isFinite(delayRaw)
    ? Math.max(-60, Math.min(2880, delayRaw))
    : 0;
  const hasDepartedOrigin =
    activeIdx > originIndex ||
    liveTrain.departed === true ||
    Number(liveTrain.speed) > 0;

  if (
    liveTrain.is_live === false &&
    liveTrain.departed === false &&
    !(Number(liveTrain.speed) > 0)
  ) {
    return {
      resolvedJourneyDate: null,
      resolutionSource: "MANUAL_REQUIRED",
      confidence: "NONE",
      evidence: { reason: "NO_RUNNING_EVIDENCE" },
      resolutionStatus: "UNAVAILABLE",
    };
  }

  const stopClock =
    parseClock(activeStop.scheduled_departure) ??
    parseClock(activeStop.scheduled_arrival);
  const rawStopDay = Number.isInteger(Number(activeStop.journey_day))
    ? Number(activeStop.journey_day)
    : originDay;
  // Handle overnight timetables where journey_day was not incremented past midnight
  const stopDay =
    rawStopDay === originDay &&
    activeIdx > originIndex &&
    stopClock !== null &&
    stopClock < originDeparture
      ? originDay + 1
      : rawStopDay;

  if (stopClock === null) {
    return {
      resolvedJourneyDate: null,
      resolutionSource: "MANUAL_REQUIRED",
      confidence: "NONE",
      evidence: { reason: "MISSING_ACTIVE_STOP_TIME" },
      resolutionStatus: "UNAVAILABLE",
    };
  }

  const maxJourneyDay = ordered.reduce((max, s) => {
    const d = Number(s.journey_day);
    return Number.isInteger(d) && d > max ? d : max;
  }, originDay);
  const maxCandidateBackDays = Math.max(3, maxJourneyDay - originDay + 2);

  // Expected operational minutes since candidate start date 00:00 IST
  const expectedStopMinsSinceStart =
    (stopDay - originDay) * 1440 + stopClock + delayMins;

  const candidates = [];
  for (let backDays = 0; backDays <= maxCandidateBackDays; backDays += 1) {
    const candidateDate = addCalendarDays(refNow.date, -backDays);
    const actualMinsSinceCandidateStart = backDays * 1440 + refNow.minutes;

    // Train has not reached origin departure window yet for this candidate
    const minsSinceOriginDep = actualMinsSinceCandidateStart - originDeparture;
    if (minsSinceOriginDep < -180) {
      continue;
    }
    if (hasDepartedOrigin && minsSinceOriginDep < -30) {
      continue;
    }

    const timeError = Math.abs(
      actualMinsSinceCandidateStart - expectedStopMinsSinceStart
    );
    candidates.push({
      candidateDate,
      backDays,
      timeErrorMinutes: Math.round(timeError),
    });
  }

  if (candidates.length === 0) {
    return {
      resolvedJourneyDate: null,
      resolutionSource: "MANUAL_REQUIRED",
      confidence: "NONE",
      evidence: { reason: "NO_PLAUSIBLE_CANDIDATE" },
      resolutionStatus: "UNAVAILABLE",
    };
  }

  candidates.sort((a, b) => a.timeErrorMinutes - b.timeErrorMinutes);
  const best = candidates[0];
  const runnerUp = candidates[1] || null;

  // Reject if best match is wildly off (> 8 hours) or ambiguous with runner-up
  if (best.timeErrorMinutes > 480) {
    return {
      resolvedJourneyDate: null,
      resolutionSource: "MANUAL_REQUIRED",
      confidence: "LOW",
      evidence: { reason: "EXCESSIVE_TIMETABLE_DEVIATION", candidates },
      resolutionStatus: "UNAVAILABLE",
    };
  }

  if (runnerUp && runnerUp.timeErrorMinutes - best.timeErrorMinutes < 180) {
    return {
      resolvedJourneyDate: null,
      resolutionSource: "MANUAL_REQUIRED",
      confidence: "LOW",
      evidence: { reason: "AMBIGUOUS_CANDIDATES", candidates },
      resolutionStatus: "AMBIGUOUS",
    };
  }

  return {
    resolvedJourneyDate: best.candidateDate,
    resolutionSource: "TIMETABLE_INFERENCE",
    confidence: best.timeErrorMinutes <= 120 ? "HIGH" : "MEDIUM",
    evidence: {
      bestCandidate: best,
      activeStation: activeStop.station_code || activeStop.station_name,
      activeJourneyDay: stopDay,
      delayMinutes: delayMins,
      referenceDate: refNow.date,
      referenceMinutes: refNow.minutes,
    },
    resolutionStatus: "RESOLVED",
  };
}

/**
 * Resolve a train's operational journey-start date using strict evidence priority:
 * 1. PROVIDER_EXPLICIT
 * 2. PROVIDER_DAY_OFFSET
 * 3. OPERATIONAL_JOURNEY_RECORD
 * 4. TIMETABLE_INFERENCE
 * 5. MANUAL_REQUIRED
 */
export function resolveJourneyDate(
  liveTrain,
  {
    operationalRecord = null,
    routeIntelligence = null,
    now = new Date(),
  } = {}
) {
  if (!liveTrain) {
    return {
      resolvedJourneyDate: null,
      resolutionSource: "MANUAL_REQUIRED",
      confidence: "NONE",
      evidence: { reason: "MISSING_LIVE_RECORD" },
      resolutionStatus: "UNAVAILABLE",
    };
  }

  // Reference timestamp in Asia/Kolkata (provider observation/feed time or now)
  const refInput =
    liveTrain.observation_timestamp || liveTrain.feed_timestamp || now;
  const refNow = getIndiaCalendarParts(refInput);
  const dayOffset = parseNonNegativeInt(liveTrain.day_offset);
  const offsetDerivedDate =
    dayOffset !== null ? addCalendarDays(refNow.date, -dayOffset) : null;

  // 1. Explicit provider journey date (with conflict validation against dayOffset + feed timestamp)
  const explicitDate = parseValidDateOnly(liveTrain.journey_date);
  if (explicitDate) {
    const hasConflict =
      Boolean(offsetDerivedDate) && explicitDate !== offsetDerivedDate;
    return {
      resolvedJourneyDate: explicitDate,
      resolutionSource: "PROVIDER_EXPLICIT",
      confidence: hasConflict ? "MEDIUM" : "HIGH",
      evidence: {
        providerDate: explicitDate,
        offsetDerivedDate,
        dayOffset,
        referenceDate: refNow.date,
        conflict: hasConflict
          ? {
              explicitDate,
              offsetDerivedDate,
              resolutionRule: "PROVIDER_EXPLICIT_TAKES_PRECEDENCE",
            }
          : null,
      },
      resolutionStatus: "RESOLVED",
    };
  }

  // 2. Documented Loko dayOffset (0 = started today IST, 1 = yesterday IST, etc.)
  if (dayOffset !== null && offsetDerivedDate) {
    return {
      resolvedJourneyDate: offsetDerivedDate,
      resolutionSource: "PROVIDER_DAY_OFFSET",
      confidence: "HIGH",
      evidence: {
        dayOffset,
        referenceDate: refNow.date,
        referenceSource: liveTrain.observation_timestamp
          ? "observation_timestamp"
          : liveTrain.feed_timestamp
          ? "feed_timestamp"
          : "local_clock",
        conflict: null,
      },
      resolutionStatus: "RESOLVED",
    };
  }

  // 3. Existing operational journey record in TrainTrack DB
  if (
    operationalRecord?.journey_status === "RUNNING" &&
    parseValidDateOnly(operationalRecord?.journey_date)
  ) {
    return {
      resolvedJourneyDate: operationalRecord.journey_date,
      resolutionSource: "OPERATIONAL_JOURNEY_RECORD",
      confidence: "HIGH",
      evidence: {
        lastScrapedAt: operationalRecord.last_scraped_at || null,
      },
      resolutionStatus: "RESOLVED",
    };
  }

  // 4. Timetable-based operational journey inference
  return inferFromTimetable(liveTrain, routeIntelligence, refNow);
}

/**
 * Backwards-compatible wrapper returning only the resolved YYYY-MM-DD string or null.
 */
export function deriveJourneyStartDate(
  liveTrain,
  routeIntelligence,
  now = new Date()
) {
  return resolveJourneyDate(liveTrain, { routeIntelligence, now })
    .resolvedJourneyDate;
}
