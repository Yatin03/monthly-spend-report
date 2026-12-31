import { useCallback, useState } from "react";
import type { Flow, Flows, FlowView, Item } from "./api";
import { fold, place, type Band, type Node } from "./flow";
import { format, fromPaise, monthName, share, toPaise } from "./money";
import { Amount, Choice, Drill, useApp } from "./ui";

export const SLICES = 6;
const PEOPLE = "Payments to people";
const UNKNOWN = "Uncategorised";
const GREY = "var(--muted)";

/** The biggest names get a colour each. What is unknown or joined together stays grey. */
export function coloursFor(items: Item[]): Map<string, string> {
  const named = items.filter((i) => i.name !== UNKNOWN && toPaise(i.amount) > 0n);
  return new Map(named.slice(0, SLICES).map((i, n) => [i.name, `var(--s${n + 1})`]));
}

export const Dot = ({ colour = GREY }: { colour?: string }) => (
  <span
    aria-hidden="true"
    className="mr-2 inline-block size-3 shrink-0 rounded-[3px]"
    style={{ background: colour }}
  />
);

/** A ring of shares. The list beside it has the same names and amounts, for reading. */
export function Pie({
  items,
  colours,
  onOpen,
}: {
  items: Item[];
  colours: Map<string, string>;
  onOpen: (item: Item) => void;
}) {
  const { hidden } = useApp();
  const [over, setOver] = useState<string>();
  const paid = items.filter((i) => toPaise(i.amount) > 0n);
  const all = paid.reduce((sum, i) => sum + toPaise(i.amount), 0n);
  if (all === 0n) return null;
  const own = paid.filter((i) => colours.has(i.name) || i.name === UNKNOWN);
  const small = paid.filter((i) => !own.includes(i));
  const rest = small.reduce((sum, i) => sum + toPaise(i.amount), 0n);
  const slices = rest
    ? [...own, { name: `${small.length} others`, amount: fromPaise(rest) }]
    : own;
  let start = 0;
  const arcs = slices.map((item) => {
    const size = (Number(toPaise(item.amount)) / Number(all)) * 100;
    const arc = { item, start, size };
    start += size;
    return arc;
  });
  const shown = slices.find((s) => s.name === over);
  const percent = shown && share(toPaise(shown.amount), all);
  return (
    <div className="relative mx-auto my-2 size-52 shrink-0">
      <svg viewBox="0 0 200 200" aria-hidden="true" className="size-full -rotate-90">
        {arcs.map(({ item, start, size }) => {
          const real = own.includes(item);
          return (
            <circle
              key={item.name}
              cx="100"
              cy="100"
              r="82"
              fill="none"
              pathLength="100"
              stroke={colours.get(item.name) ?? (real ? GREY : "var(--strong-line)")}
              strokeWidth={over === item.name ? 34 : 28}
              strokeDasharray={`${slices.length > 1 ? Math.max(0.3, size - 0.5) : 100} 100`}
              strokeDashoffset={-start}
              pointerEvents="stroke"
              className={real ? "cursor-pointer" : ""}
              onMouseEnter={() => setOver(item.name)}
              onMouseLeave={() => setOver(undefined)}
              onClick={() => real && onOpen(item)}
            />
          );
        })}
      </svg>
      <p
        aria-hidden="true"
        className="pointer-events-none absolute inset-11 flex flex-col items-center justify-center text-center text-sm leading-tight"
      >
        <span className="line-clamp-2 text-soft">{shown?.name ?? "Total"}</span>
        <span className="num mt-0.5 font-semibold">
          {hidden ? "₹••••" : format(shown?.amount ?? fromPaise(all))}
        </span>
        {shown && <span className="num text-soft">{percent || "under 1"}%</span>}
      </p>
    </div>
  );
}

const VIEWS: [FlowView, string][] = [
  ["in_out", "Money in and out"],
  ["accounts", "Account to category"],
  ["merchants", "Category to merchant"],
];
const BAR = 10;

export function FlowPanel({ data, categories }: { data: Flows; categories: Item[] }) {
  const { month, account } = useApp();
  const [view, setView] = useState<FlowView>("in_out");
  const colours = coloursFor(categories);
  const flows = data[view];
  const refunded = view === "in_out" ? [] : data[`${view}_refunded`];
  const into = flows.filter((f) => f.target === month);
  const out = flows.filter((f) => f.source === month);
  const stages =
    view === "in_out"
      ? [fold(into, "source", 5), fold(out, "target", 9, ["Left over", PEOPLE, UNKNOWN])]
      : view === "accounts"
        ? [fold(fold(flows, "target", 8, [UNKNOWN]), "source", 8)]
        : [fold(fold(flows, "source", 7, [UNKNOWN]), "target", 11)];
  const colour = (b: Band) => {
    const name = view === "merchants" || b.target.name === month ? b.source.name : b.target.name;
    if (name === PEOPLE) return "var(--s7)";
    if (name === "Left over" || name === "Income") return "var(--accent)";
    return colours.get(name) ?? GREY;
  };
  const label = (name: string) => (name === month ? monthName(month) : name);
  return (
    <section className="panel" aria-labelledby="flow-h">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="flow-h">Where your money went</h2>
        <p className="text-sm font-medium">
          {monthName(month)}, {account || "all accounts"}
        </p>
      </div>
      <div className="mt-3">
        <Choice label="Flow" value={view} options={VIEWS} onChange={setView} />
      </div>
      {flows.length === 0 ? (
        <p className="py-8 text-soft">Nothing to draw in {monthName(month)}.</p>
      ) : (
        <Picture key={view} stages={stages} colour={colour} label={label} />
      )}
      <details className="mt-4 text-sm">
        <summary className="font-medium">See every amount as a list</summary>
        <ul className="mt-2">
          {[...flows, ...refunded].map((f) => (
            <li
              key={`${f.source}>${f.target}`}
              className="flex items-baseline justify-between gap-4 border-t border-line py-2"
            >
              <span className="min-w-0 break-words">
                {label(f.source)} <span aria-hidden="true">→</span>
                <span className="sr-only">to</span> {label(f.target)}
              </span>
              {f.query ? (
                <Drill value={f.amount} title={title(f.source, f.target, month)} query={f.query} />
              ) : (
                <Amount value={f.amount} />
              )}
            </li>
          ))}
        </ul>
        {refunded.length > 0 && (
          <p className="mt-2 text-soft">
            Amounts with a minus were refunded, so they are listed here and not drawn.
          </p>
        )}
      </details>
    </section>
  );
}

function title(source: string, target: string, month: string) {
  const names = [source, target].filter((n) => n !== month);
  return `${names.join(", ")}, ${monthName(month)}`;
}

function Picture({
  stages,
  colour,
  label,
}: {
  stages: Flow[][];
  colour: (band: Band) => string;
  label: (name: string) => string;
}) {
  const { month, open, hidden } = useApp();
  const [width, setWidth] = useState(0);
  const [over, setOver] = useState<Band>();
  const measure = useCallback((element: HTMLDivElement | null) => {
    if (!element) return;
    const watch = new ResizeObserver(([entry]) => setWidth(entry!.contentRect.width));
    watch.observe(element);
    return () => watch.disconnect();
  }, []);
  const { nodes, bands, height } = place(stages);
  const top = stages.length > 1 ? 40 : 4; // the month's own label sits above its bar
  const last = stages.length;
  const x = (n: Node) => ((width - BAR) * n.column) / last;
  const fits = Math.max(10, Math.floor(width / (last > 1 ? 24 : 18)));
  const cut = (name: string) => (name.length > fits ? `${name.slice(0, fits - 1)}…` : name);
  // A bar takes its bands' colour when they share one, and is grey when they do not.
  const nodeColour = (n: Node) => {
    const used = new Set(bands.filter((b) => b.source === n || b.target === n).map(colour));
    return used.size === 1 ? [...used][0] : GREY;
  };
  const money = (value: string) => (hidden ? "₹••••" : format(value));
  return (
    <div ref={measure}>
      <p className="mb-3 min-h-10 text-sm text-soft sm:min-h-5">
        {over ? (
          <>
            {label(over.source.name)} → {label(over.target.name)}:{" "}
            <span className="font-semibold text-ink">
              <Amount value={over.amount} />
            </span>
          </>
        ) : (
          "Thicker bands are more money. Choose one to see its transactions."
        )}
      </p>
      {width > 0 && (
        <svg width={width} height={height + top + 4} aria-hidden="true" className="block">
          {bands.map((b) => {
            const [x0, x1] = [x(b.source) + BAR, x(b.target)];
            const middle = (x0 + x1) / 2;
            const [y0, y1] = [b.y0 + b.thick / 2 + top, b.y1 + b.thick / 2 + top];
            return (
              <path
                key={`${b.source.column}${b.source.name}>${b.target.name}`}
                d={`M${x0},${y0}C${middle},${y0} ${middle},${y1} ${x1},${y1}`}
                fill="none"
                stroke={colour(b)}
                strokeWidth={Math.max(1.5, b.thick)}
                strokeOpacity={over === undefined ? 0.4 : same(over, b) ? 0.75 : 0.15}
                className={b.query ? "cursor-pointer" : ""}
                onMouseEnter={() => setOver(b)}
                onMouseLeave={() => setOver(undefined)}
                onClick={() =>
                  b.query && open(title(b.source.name, b.target.name, month), b.query)
                }
              />
            );
          })}
          {nodes.map((n) => {
            const hub = n.name === month;
            const right = n.column === last;
            const side = right ? x(n) - 8 : x(n) + BAR + 8;
            const middle = n.y + n.height / 2 + top;
            return (
              <g key={`${n.column}${n.name}`} pointerEvents="none">
                <rect
                  x={x(n)}
                  y={n.y + top}
                  width={BAR}
                  height={n.height}
                  rx={Math.min(2, n.height / 2)}
                  fill={hub ? "var(--accent)" : nodeColour(n)}
                />
                <text
                  x={hub ? x(n) + BAR / 2 : side}
                  y={hub ? n.y + top - 24 : middle - 3}
                  textAnchor={hub ? "middle" : right ? "end" : "start"}
                  fill="var(--ink)"
                  stroke="var(--card)"
                  strokeWidth="3"
                  strokeLinejoin="round"
                  paintOrder="stroke"
                  className="text-[13px]"
                >
                  <tspan className="font-semibold">{cut(label(n.name))}</tspan>
                  <tspan x={hub ? x(n) + BAR / 2 : side} dy="16" className="num">
                    {money(fromPaise(n.total))}
                  </tspan>
                </text>
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}

const same = (a: Band, b: Band) =>
  a.source.name === b.source.name && a.target.name === b.target.name;
