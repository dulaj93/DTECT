import { useStore } from "../store";
import type { Recipe, Winding } from "../types";

/**
 * Auto-drawn transformer: primary windings left of the core, secondary right.
 * Each lead shows its wire number (= relay number, EN+/EN- for the energized
 * winding's mains wires) and its wire colour. `highlight` marks the winding/tap
 * being measured right now.
 */

export type DiagramRecipe = Pick<Recipe, "primary" | "secondary" | "auto_matrix">;

interface Props {
  recipe: DiagramRecipe;
  highlight?: { winding_id: string; tap_index: number | null } | null;
  height?: number | string;
  /** drawing width in SVG units — smaller = taller, bigger drawing in narrow panels */
  width?: number;
}

const COIL_GAP = 46;        // coil centre distance from the core
const TERM_PAD = 56;        // terminal distance from the edge
const BLOCK_H = 176;
const TOP = 30;

export default function Diagram({ recipe, highlight, height = "100%", width = 820 }: Props) {
  const W = width;
  const CORE_X = W / 2;
  const colors = useStore((s) => s.meta?.wire_colors) ?? {};
  const nameOf = (hex: string) => Object.entries(colors).find(([, h]) => h.toLowerCase() === hex?.toLowerCase())?.[0] ?? "";
  const rows = Math.max(recipe.primary.length, recipe.secondary.length, 1);
  const H = TOP * 2 + rows * BLOCK_H;
  const ew = recipe.auto_matrix.energize_winding;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={height} preserveAspectRatio="xMidYMid meet" className="select-none">
      <defs>
        <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
          <feGaussianBlur stdDeviation="4" result="b" />
          <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
        </filter>
      </defs>
      {/* core */}
      <rect x={CORE_X - 14} y={TOP - 10} width={8} height={H - 2 * TOP + 20} rx={2} fill="#94a3b8" />
      <rect x={CORE_X + 6} y={TOP - 10} width={8} height={H - 2 * TOP + 20} rx={2} fill="#94a3b8" />
      <text x={CORE_X} y={H - 6} textAnchor="middle" className="fill-slate-400 text-[11px] font-semibold">CORE</text>
      <text x={60} y={18} className="fill-slate-400 text-[12px] font-bold tracking-widest">PRIMARY</text>
      <text x={W - 60} y={18} textAnchor="end" className="fill-slate-400 text-[12px] font-bold tracking-widest">SECONDARY</text>

      {recipe.primary.map((w, i) => (
        <WindingDraw key={`p${i}`} W={W} w={w} side="left" y0={TOP + i * BLOCK_H} energized={w.id === ew}
                     energizeTap={w.id === ew ? recipe.auto_matrix.energize_tap_index : null}
                     highlight={highlight?.winding_id === w.id ? highlight : null} nameOf={nameOf} />
      ))}
      {recipe.secondary.map((w, i) => (
        <WindingDraw key={`s${i}`} W={W} w={w} side="right" y0={TOP + i * BLOCK_H} energized={w.id === ew}
                     energizeTap={w.id === ew ? recipe.auto_matrix.energize_tap_index : null}
                     highlight={highlight?.winding_id === w.id ? highlight : null} nameOf={nameOf} />
      ))}
    </svg>
  );
}

function WindingDraw({ W, w, side, y0, energized, energizeTap, highlight, nameOf }: {
  W: number; w: Winding; side: "left" | "right"; y0: number; energized: boolean; energizeTap: number | null;
  highlight: { tap_index: number | null } | null; nameOf: (hex: string) => string;
}) {
  const dir = side === "left" ? -1 : 1;                 // outward direction
  const CORE_X = W / 2;
  const cx = CORE_X + dir * COIL_GAP;
  const termX = side === "left" ? TERM_PAD : W - TERM_PAD;
  const yStart = y0 + 24;
  const yEnd = y0 + BLOCK_H - 36;
  const bumps = 6;
  const r = (yEnd - yStart) / bumps / 2;

  // coil: semicircles bulging away from the core
  let d = `M ${cx} ${yStart}`;
  for (let k = 0; k < bumps; k++) d += ` a ${r} ${r} 0 0 ${side === "left" ? 0 : 1} 0 ${2 * r}`;

  // Taps evenly spaced along the coil in order of voltage (exact ratios crowd close taps together).
  const order = w.taps.map((t, i) => ({ v: t.voltage || 0, i })).sort((a, b) => a.v - b.v).map((x) => x.i);
  const tapY = (i: number) => yStart + ((order.indexOf(i) + 1) / (w.taps.length + 1)) * (yEnd - yStart);

  const hiStart = !!highlight;
  const hiEnd = !!highlight && highlight.tap_index == null;
  const coilColor = energized ? "#d97706" : "#334155";
  const label = (v: number | string | null | undefined, fallback: string) => (v == null || v === "" ? fallback : String(v));

  return (
    <g>
      <path d={d} fill="none" stroke={coilColor} strokeWidth={3} />
      {w.dot_polarity && <circle cx={cx + dir * (r + 10)} cy={yStart - 6} r={4} fill={coilColor} />}
      {/* winding title */}
      <text x={cx + dir * (r + 18)} y={(yStart + yEnd) / 2 - 6} textAnchor={side === "left" ? "end" : "start"}
            className="text-[16px] font-bold" fill={coilColor}>{w.id}</text>
      <text x={cx + dir * (r + 18)} y={(yStart + yEnd) / 2 + 12} textAnchor={side === "left" ? "end" : "start"}
            className="fill-slate-500 text-[13px] font-semibold">{w.voltage ? `${w.voltage} V` : "— V"}</text>
      {energized && (
        <text x={cx + dir * (r + 18)} y={(yStart + yEnd) / 2 + 30} textAnchor={side === "left" ? "end" : "start"}
              className="text-[11px] font-bold" fill="#d97706">⚡ ENERGIZED</text>
      )}

      <Lead x1={cx} y={yStart} x2={termX} color={w.wire_color_start} colorName={nameOf(w.wire_color_start)}
            number={energized ? "EN+" : label(w.relay_a, "?")} hot={hiStart} side={side} />
      <Lead x1={cx} y={yEnd} x2={termX} color={w.wire_color_end} colorName={nameOf(w.wire_color_end)}
            number={energized ? "EN-" : label(w.relay_b, "?")} hot={hiEnd} side={side} />
      {w.taps.map((t, i) => (
        <Lead key={i} x1={cx} y={tapY(i)} x2={termX + dir * -26} color={t.wire_color} colorName={nameOf(t.wire_color)}
              number={label(t.relay_b, "?")} hot={!!highlight && highlight.tap_index === i} side={side}
              tapLabel={`${t.label || `T${i + 1}`}${t.voltage ? ` ${t.voltage}V` : ""}${energizeTap === i ? " ⚡" : ""}`} />
      ))}
    </g>
  );
}

function Lead({ x1, y, x2, color, colorName, number, hot, side, tapLabel }: {
  x1: number; y: number; x2: number; color: string; colorName: string; number: string; hot: boolean;
  side: "left" | "right"; tapLabel?: string;
}) {
  const light = ["#ffffff", "#cbd5e1", "#eab308"].includes(color?.toLowerCase());
  // tap labels sit nearer the terminal so they clear the winding name beside the coil
  const mid = tapLabel ? x1 + (x2 - x1) * 0.66 : (x1 + x2) / 2;
  return (
    <g filter={hot ? "url(#glow)" : undefined}>
      {hot && <line x1={x1} y1={y} x2={x2} y2={y} stroke="#22c55e" strokeWidth={12} strokeLinecap="round" opacity={0.45} />}
      <line x1={x1} y1={y} x2={x2} y2={y} stroke="#0f172a" strokeWidth={light ? 7 : 0} strokeLinecap="round" />
      <line x1={x1} y1={y} x2={x2} y2={y} stroke={color} strokeWidth={5} strokeLinecap="round" />
      <circle cx={x1} cy={y} r={5} fill="#0f172a" />
      <text x={mid} y={y - 8} textAnchor="middle" className="fill-slate-500 text-[11px] font-semibold">
        {tapLabel ? `${tapLabel} · ${colorName}` : colorName}
      </text>
      <g transform={`translate(${x2}, ${y})`}>
        <rect x={side === "left" ? -46 : 6} y={-13} width={40} height={26} rx={7}
              fill={hot ? "#16a34a" : "#0f172a"} />
        <text x={side === "left" ? -26 : 26} y={5} textAnchor="middle" className="text-[13px] font-bold" fill="white">{number}</text>
      </g>
    </g>
  );
}
