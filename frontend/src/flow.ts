import type { Flow, Query } from "./api";
import { fromPaise, toPaise } from "./money";

export interface Node {
  name: string;
  total: bigint;
  column: number;
  y: number; // top of the bar
  height: number;
  slot: number; // top of the space kept for the bar and its label
  slotHeight: number;
}
export interface Band {
  source: Node;
  target: Node;
  amount: string;
  query: Query | null;
  y0: number;
  y1: number;
  thick: number;
}

const BARS = 260; // height of the fullest column's bars, together
const LABEL = 36; // two lines of text
const GAP = 8;

const sum = (flows: Flow[]) => flows.reduce((all, f) => all + toPaise(f.amount), 0n);

/** Keep the biggest names on one side and join the rest, so the picture still adds up. */
export function fold(flows: Flow[], side: "source" | "target", limit: number, keep: string[] = []) {
  const totals = new Map<string, bigint>();
  for (const f of flows) totals.set(f[side], (totals.get(f[side]) ?? 0n) + toPaise(f.amount));
  if (totals.size <= limit) return flows;
  const ranked = [...totals].sort((a, b) => (a[1] < b[1] ? 1 : -1)).map(([name]) => name);
  const kept = new Set([...keep, ...ranked.filter((n) => !keep.includes(n)).slice(0, limit - 1)]);
  const rest = `${ranked.filter((n) => !kept.has(n)).length} others`;
  const joined = new Map<string, Flow>();
  for (const f of flows) {
    const small = !kept.has(f[side]);
    const next = small ? { ...f, [side]: rest, query: null } : f;
    const key = JSON.stringify([next.source, next.target]);
    const before = joined.get(key);
    joined.set(
      key,
      before
        ? { ...before, amount: fromPaise(toPaise(before.amount) + toPaise(f.amount)) }
        : next,
    );
  }
  return [...joined.values()];
}

/** Place names in columns, tallest first, and bands between them. `stages` go left to right. */
export function place(stages: Flow[][]) {
  const columns: Node[][] = [];
  for (let c = 0; c <= stages.length; c++) {
    const [out, into] = [stages[c] ?? [], stages[c - 1] ?? []];
    const names = [...new Set([...out.map((f) => f.source), ...into.map((f) => f.target)])];
    columns.push(
      names
        .map((name) => {
          const [a, b] = [
            sum(out.filter((f) => f.source === name)),
            sum(into.filter((f) => f.target === name)),
          ];
          const total = a > b ? a : b;
          return { name, total, column: c, y: 0, height: 0, slot: 0, slotHeight: 0 };
        })
        .sort((a, b) => (a.total < b.total ? 1 : -1)),
    );
  }
  const fullest = columns
    .map((c) => c.reduce((all, n) => all + n.total, 0n))
    .reduce((a, b) => (a > b ? a : b), 1n);
  const size = (paise: bigint) => (Number(paise) / Number(fullest)) * BARS;
  const heights = columns.map((column) => {
    let y = 0;
    for (const n of column) {
      n.height = Math.max(2, size(n.total));
      n.slotHeight = Math.max(n.height, LABEL);
      n.slot = y;
      y += n.slotHeight + GAP;
    }
    return y - GAP;
  });
  const height = Math.max(...heights, 0);
  columns.forEach((column, c) => {
    for (const n of column) {
      n.slot += (height - heights[c]!) / 2;
      n.y = n.slot + (n.slotHeight - n.height) / 2;
    }
  });
  const bands: Band[] = stages.flatMap((flows, c) => {
    const at = (name: string, column: number) => columns[column]!.find((n) => n.name === name)!;
    const made = flows.map((f) => ({
      source: at(f.source, c),
      target: at(f.target, c + 1),
      amount: f.amount,
      query: f.query,
      y0: 0,
      y1: 0,
      thick: size(toPaise(f.amount)),
    }));
    // Leaving and arriving in the order of the other end keeps bands from crossing.
    for (const n of columns[c]!) {
      let y = n.y;
      for (const b of made
        .filter((b) => b.source === n)
        .sort((a, b) => a.target.y - b.target.y)) {
        b.y0 = y;
        y += b.thick;
      }
    }
    for (const n of columns[c + 1]!) {
      let y = n.y;
      for (const b of made
        .filter((b) => b.target === n)
        .sort((a, b) => a.source.y - b.source.y)) {
        b.y1 = y;
        y += b.thick;
      }
    }
    return made;
  });
  return { nodes: columns.flat(), bands, height };
}
