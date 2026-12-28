import { useEffect, useState } from "react";
import { getLokoTrainCoaches } from "../../services/lokoApiService";
import { ProviderAttribution } from "./TravelToolsShared";

/**
 * CoachPositionSection — STRICT VISIBILITY RULE:
 * Renders ONLY when a real, verified coach composition array is returned
 * by Loko's browser-origin /api/v1/train/{train_no}/coaches endpoint.
 *
 * When unavailable, empty, invalid, or restricted, returns `null` so NO
 * empty card, "unavailable" message, or placeholder rake is ever displayed.
 */
export default function CoachPositionSection({
  trainNumber,
  date,
  stationCode,
}) {
  const [rake, setRake] = useState(null);

  useEffect(() => {
    const tn = String(trainNumber || "").replace(/\D+/g, "");
    if (!/^\d{4,6}$/.test(tn)) {
      setRake(null);
      return undefined;
    }

    const controller = new AbortController();
    setRake(null);

    getLokoTrainCoaches(tn, {
      date: date || undefined,
      station: stationCode || undefined,
      signal: controller.signal,
    })
      .then((payload) => {
        if (controller.signal.aborted) return;
        const data = payload?.data || payload;
        const coaches = Array.isArray(data?.coaches) ? data.coaches : [];
        // Require at least one coach with a real code/name label.
        const validCoaches = coaches.filter(
          (c) =>
            c &&
            typeof c === "object" &&
            Boolean(c.code || c.name || c.label || c.position || c.coach)
        );
        if (validCoaches.length === 0) {
          setRake(null);
          return;
        }
        setRake({
          make: data.make || null,
          basis: data.basis || null,
          engine: Boolean(data.engine),
          turned: Boolean(data.turned),
          station: data.station || null,
          coaches: validCoaches,
        });
      })
      .catch(() => {
        // Strict omission rule: silently hide section if unavailable or blocked.
        if (!controller.signal.aborted) {
          setRake(null);
        }
      });

    return () => controller.abort();
  }, [trainNumber, date, stationCode]);

  // STRICT OMISSION: never render empty card, loader stub, or placeholder rake.
  if (!rake) return null;

  return (
    <section
      className="t3-result-card"
      data-testid="coach-position-section"
      aria-label="Verified Coach Position"
    >
      <div className="t3-result-head">
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <strong className="t3-result-title">Coach Position</strong>
          {rake.make && <span className="t3-badge">{rake.make}</span>}
          {rake.basis && (
            <span className="t3-badge t3-badge-neutral">
              {rake.basis === "usual" ? "Usual composition" : rake.basis}
            </span>
          )}
          {rake.turned && (
            <span className="t3-badge t3-badge-warning">
              Direction reversed
            </span>
          )}
        </div>
        {rake.station?.code && (
          <span className="t3-kpi-sub">
            At {rake.station.code} {rake.station.name || ""}
          </span>
        )}
      </div>

      <div className="t3-rake-strip" role="list" aria-label="Coach order from front">
        {rake.engine && (
          <div className="t3-coach-block t3-coach-engine" role="listitem">
            <span className="t3-coach-code">ENG</span>
            <span className="t3-coach-cls">Loco</span>
          </div>
        )}
        {rake.coaches.map((coach, idx) => {
          const code =
            coach.code || coach.label || coach.name || coach.coach || `#${idx + 1}`;
          const cls = coach.class || coach.type || coach.coach_class || "";
          return (
            <div key={`${code}-${idx}`} className="t3-coach-block" role="listitem">
              <span className="t3-coach-code">{code}</span>
              {cls && <span className="t3-coach-cls">{cls}</span>}
              <span className="t3-coach-pos">{idx + 1}</span>
            </div>
          );
        })}
      </div>

      <ProviderAttribution
        label="Train data by Loko"
        url="https://loko.devh.in"
      />
    </section>
  );
}
