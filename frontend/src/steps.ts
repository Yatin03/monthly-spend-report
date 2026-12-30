import { fromPaise, toPaise } from "./money";

export interface Step {
  name: string;
  delta: string;
}
export interface Bar extends Step {
  left: number; // percent of the track
  width: number;
  up: boolean;
}

const LIMIT = 12;

/** Keep the biggest steps and add the rest together, so the steps still sum exactly. */
export function foldSmall(steps: Step[], limit = LIMIT): Step[] {
  if (steps.length <= limit) return steps;
  const sorted = [...steps].sort((a, b) => {
    const [x, y] = [toPaise(a.delta), toPaise(b.delta)];
    const diff = (y < 0n ? -y : y) - (x < 0n ? -x : x);
    return diff > 0n ? 1 : diff < 0n ? -1 : 0;
  });
  const rest = sorted.slice(limit - 1).reduce((sum, s) => sum + toPaise(s.delta), 0n);
  return [
    ...sorted.slice(0, limit - 1),
    { name: `${sorted.length - limit + 1} smaller changes`, delta: fromPaise(rest) },
  ];
}

/** Lay steps end to end between the two totals. The scale fits the path, so totals are markers. */
export function layout(from: string, steps: Step[]) {
  const start = toPaise(from);
  const path = [start];
  for (const s of steps) path.push(path[path.length - 1]! + toPaise(s.delta));
  const low = path.reduce((a, b) => (b < a ? b : a));
  const high = path.reduce((a, b) => (b > a ? b : a));
  const span = Number(high - low) || 1;
  const at = (value: bigint) => 2 + (Number(value - low) / span) * 96;
  const bars: Bar[] = steps.map((s, i) => {
    const [a, b] = [at(path[i]!), at(path[i + 1]!)];
    return { ...s, left: Math.min(a, b), width: Math.abs(b - a), up: b >= a };
  });
  return { bars, start: at(start), end: at(path[path.length - 1]!) };
}
