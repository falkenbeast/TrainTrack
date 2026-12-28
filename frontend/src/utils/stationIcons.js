/**
 * HoloStation WebGL Marker Icons for Station Explorer
 * Shared lightweight canvas-rendered assets (registered once per MapLibre style).
 * - holostation-capital:  #B58CFF (Capital Hubs - double energy ring, restrained lavender glow)
 * - holostation-tier1:    #36D6FF (Tier 1 Hubs - cyan holographic pin, luminous core)
 * - holostation-tier2:    #36D69A (Tier 2 Hubs - emerald pin, central highlight)
 * - holostation-regional: #F5B94C (Regional Stations - minimal amber marker)
 */

function makeCanvas(size = 64) {
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  return { ctx, size };
}

function toImageData(ctx, size) {
  const img = ctx.getImageData(0, 0, size, size);
  return {
    width: size,
    height: size,
    data: new Uint8Array(img.data.buffer),
  };
}

/**
 * Draws a sleek 3D-inspired holographic beacon pin with:
 * - Subtle circular ground energy ring (double ring for Capital Hubs)
 * - Restrained ambient halo behind core (without excessive neon)
 * - Translucent dark-navy faceted glass interior
 * - Refined illuminated contour & small luminous inner core
 */
function drawHoloStationPin({
  strokeColor = "#75BCE5",
  coreColor = "#22D3EE",
  highlightColor = "#8AD8FF",
  accentTint = "rgba(181, 140, 255, 0.22)",
  glowRgba = null,
  doubleRing = false,
  minimal = false,
  scale = 1.0,
} = {}) {
  const size = 64;
  const { ctx } = makeCanvas(size);
  const cx = size / 2;
  const baseY = size - 9;
  const pinTopY = baseY - 34 * scale;
  const pinMidY = baseY - 20 * scale;
  const halfW = 11.2 * scale;
  const coreY = pinMidY - 1.5 * scale;

  // 1. Subtle ground energy ring(s)
  ctx.strokeStyle = strokeColor;
  ctx.globalAlpha = minimal ? 0.24 : 0.34;
  ctx.lineWidth = 1.2;
  ctx.beginPath();
  ctx.ellipse(cx, baseY, 8.5 * scale, 3.0 * scale, 0, 0, Math.PI * 2);
  ctx.stroke();

  if (doubleRing) {
    ctx.globalAlpha = 0.20;
    ctx.lineWidth = 1.0;
    ctx.beginPath();
    ctx.ellipse(cx, baseY, 12.2 * scale, 4.3 * scale, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.globalAlpha = 1.0;

  // 2. Restrained radial glow behind beacon core (Capital & Tier 1 only)
  if (glowRgba) {
    const glowGrad = ctx.createRadialGradient(cx, coreY, 1, cx, coreY, 15 * scale);
    glowGrad.addColorStop(0, glowRgba);
    glowGrad.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = glowGrad;
    ctx.beginPath();
    ctx.arc(cx, coreY, 15 * scale, 0, Math.PI * 2);
    ctx.fill();
  }

  // 3. Translucent faceted holographic pin silhouette
  const grad = ctx.createLinearGradient(cx, pinTopY, cx, baseY);
  grad.addColorStop(0, "rgba(15, 25, 48, 0.80)");
  grad.addColorStop(0.55, "rgba(11, 18, 34, 0.62)");
  grad.addColorStop(1, "rgba(8, 13, 24, 0.40)");

  ctx.fillStyle = grad;
  ctx.strokeStyle = strokeColor;
  ctx.lineWidth = minimal ? 1.2 : 1.4;
  ctx.beginPath();
  ctx.moveTo(cx, baseY - 1.5);
  ctx.lineTo(cx - halfW, pinMidY);
  ctx.lineTo(cx - halfW * 0.62, pinTopY + 4.0 * scale);
  ctx.lineTo(cx, pinTopY);
  ctx.lineTo(cx + halfW * 0.62, pinTopY + 4.0 * scale);
  ctx.lineTo(cx + halfW, pinMidY);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();

  // 4. Restrained 3D facet sheen on upper-left plane
  if (!minimal) {
    ctx.fillStyle = accentTint;
    ctx.beginPath();
    ctx.moveTo(cx, pinTopY + 1.2);
    ctx.lineTo(cx - halfW * 0.56, pinTopY + 4.4 * scale);
    ctx.lineTo(cx - halfW * 0.85, pinMidY);
    ctx.lineTo(cx, pinMidY + 1.8 * scale);
    ctx.closePath();
    ctx.fill();
  }

  // 5. Inner holographic ring
  ctx.strokeStyle = highlightColor;
  ctx.globalAlpha = minimal ? 0.50 : 0.72;
  ctx.lineWidth = 1.05;
  ctx.beginPath();
  ctx.arc(cx, coreY, 5.0 * scale, 0, Math.PI * 2);
  ctx.stroke();
  ctx.globalAlpha = 1.0;

  // 6. Luminous inner core
  ctx.fillStyle = coreColor;
  ctx.beginPath();
  ctx.arc(cx, coreY, (minimal ? 2.1 : 2.6) * scale, 0, Math.PI * 2);
  ctx.fill();

  // Crisp micro-specular highlight
  ctx.fillStyle = "#F8FAFC";
  ctx.globalAlpha = minimal ? 0.65 : 0.88;
  ctx.beginPath();
  ctx.arc(cx - 0.7 * scale, coreY - 0.8 * scale, 0.85 * scale, 0, Math.PI * 2);
  ctx.fill();
  ctx.globalAlpha = 1.0;

  return toImageData(ctx, size);
}

function drawJunctionIcon() {
  return drawHoloStationPin({
    strokeColor: "#75BCE5",
    coreColor: "#22D3EE",
    highlightColor: "#8AD8FF",
    scale: 1.0,
  });
}

function drawCapitalDiamondIcon() {
  return drawHoloStationPin({
    strokeColor: "#B58CFF",
    coreColor: "#E9DCFF",
    highlightColor: "#CBB0FF",
    accentTint: "rgba(181, 140, 255, 0.30)",
    glowRgba: "rgba(181, 140, 255, 0.28)",
    doubleRing: true,
    scale: 1.18,
  });
}

function drawHighCapacityHexIcon() {
  return drawHoloStationPin({
    strokeColor: "#36D6FF",
    coreColor: "#A5EEFF",
    highlightColor: "#5CE0FF",
    accentTint: "rgba(54, 214, 255, 0.24)",
    glowRgba: "rgba(54, 214, 255, 0.20)",
    scale: 1.02,
  });
}

function drawTouristStarIcon() {
  return drawHoloStationPin({
    strokeColor: "#36D69A",
    coreColor: "#8DF5CD",
    highlightColor: "#4CE3AA",
    accentTint: "rgba(54, 214, 154, 0.20)",
    scale: 0.90,
  });
}

function drawRegionalPinIcon() {
  return drawHoloStationPin({
    strokeColor: "#F5B94C",
    coreColor: "#FFE09E",
    highlightColor: "#F5B94C",
    accentTint: "rgba(245, 185, 76, 0.14)",
    minimal: true,
    scale: 0.80,
  });
}

export function registerStationExplorerIcons(map) {
  if (!map || typeof document === "undefined") return;
  const defs = [
    ["holostation-ordinary", drawJunctionIcon],
    ["holostation-capital", drawCapitalDiamondIcon],
    ["holostation-tier1", drawHighCapacityHexIcon],
    ["holostation-tier2", drawTouristStarIcon],
    ["holostation-regional", drawRegionalPinIcon],
    ["station-junction", drawJunctionIcon],
    ["station-capital", drawCapitalDiamondIcon],
    ["station-tourist", drawTouristStarIcon],
    ["station-high-capacity", drawHighCapacityHexIcon],
  ];
  for (const [id, builder] of defs) {
    if (!map.hasImage(id)) {
      map.addImage(id, builder(), { pixelRatio: 2 });
    }
  }
}
