import { ChevronRight } from "lucide-react";
import { useState } from "react";
import type { Changes } from "./api";
import { fromPaise, toPaise } from "./money";
import { Amount, Direction, Drill, useApp } from "./ui";
import { foldSmall, layout, type Bar } from "./steps";

type Ready = Extract<Changes, { available: true }>;

/** One end of the comparison. `field` and `key` filter the transactions behind it. */
export interface Side {
  field: "month" | "statement";
  key: string;
  label: string;
}

export function Waterfall({
  data,
  by,
  from,
  to,
}: {
  data: Ready;
  by: "category" | "merchant";
  from: Side;
  to: Side;
}) {
  const { open } = useApp();
  const [expanded, setExpanded] = useState<string | null>(null);
  const both = { [from.field]: `${from.key},${to.key}` };
  const merchants = new Map<string, bigint>();
  const steps =
    by === "category"
      ? data.steps.map((s) => ({ name: s.category, delta: s.delta }))
      : foldSmall(mergeMerchants(data, merchants));
  const { bars, start, end } = layout(data.from_total, steps);
  const names = new Set(by === "category" ? data.steps.map((s) => s.category) : merchants.keys());

  return (
    <div>
      <Total side={from} value={data.from_total} at={start} />
      <ol aria-label={`Changes by ${by}`}>
        {bars.map((bar) => {
          const step = data.steps.find((s) => by === "category" && s.category === bar.name);
          const isOpen = expanded === bar.name;
          return (
            <li key={bar.name} className="border-t border-line">
              <Row
                bar={bar}
                expanded={step ? isOpen : undefined}
                disabled={!names.has(bar.name)}
                onClick={() =>
                  step
                    ? setExpanded(isOpen ? null : bar.name)
                    : open(bar.name, { ...both, merchant: bar.name, spend: "true" })
                }
              />
              {step && isOpen && (
                <div className="mb-3 rounded-lg bg-sunk p-4 text-sm">
                  <ul className="space-y-2">
                    {step.merchants.map((m) => (
                      <li key={m.merchant} className="flex items-baseline justify-between gap-4">
                        <span className="min-w-0 break-words">{m.merchant}</span>
                        <Drill
                          value={m.delta}
                          signed
                          title={`${m.merchant} in ${step.category}`}
                          query={{
                            ...both,
                            category: step.category,
                            merchant: m.merchant,
                            spend: "true",
                          }}
                        />
                      </li>
                    ))}
                  </ul>
                  <p className="mt-3 border-t border-line pt-3 text-soft">
                    All {step.category} in{" "}
                    {[from, to].map((side, i) => (
                      <span key={side.key}>
                        {i > 0 && " and "}
                        <button
                          type="button"
                          className="link text-ink"
                          onClick={() =>
                            open(`${step.category}, ${side.label}`, {
                              category: step.category,
                              [side.field]: side.key,
                              spend: "true",
                            })
                          }
                        >
                          {side.label}
                        </button>
                      </span>
                    ))}
                  </p>
                </div>
              )}
            </li>
          );
        })}
      </ol>
      <Total side={to} value={data.to_total} at={end} last />
    </div>
  );
}

const GRID =
  "grid w-full grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1.5 sm:grid-cols-[11rem_1fr_8.5rem]";

function Row({
  bar,
  expanded,
  disabled,
  onClick,
}: {
  bar: Bar;
  expanded?: boolean;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={`${GRID} rounded-lg py-2.5 text-left disabled:opacity-100 enabled:hover:bg-sunk`}
      onClick={onClick}
      disabled={disabled}
      aria-expanded={expanded}
      aria-haspopup={expanded === undefined && !disabled ? "dialog" : undefined}
    >
      <span className="flex min-w-0 items-center gap-1.5 font-medium">
        <ChevronRight
          size={16}
          aria-hidden="true"
          className={`shrink-0 text-soft ${expanded ? "rotate-90" : ""} ${disabled ? "invisible" : ""}`}
        />
        <span className="min-w-0 break-words">{bar.name}</span>
      </span>
      <span
        aria-hidden="true"
        className="relative order-last col-span-2 h-5 sm:order-none sm:col-span-1"
      >
        <span
          className={`grow absolute inset-y-0.5 min-w-[3px] rounded-[3px] ${bar.up ? "bg-more" : "bg-less"}`}
          style={{
            left: `${bar.left}%`,
            width: `${bar.width}%`,
            transformOrigin: bar.up ? "left" : "right",
          }}
        />
      </span>
      <span className="flex items-center justify-end gap-1.5">
        <Direction up={bar.up} />
        <Amount value={bar.delta} signed />
      </span>
    </button>
  );
}

function Total({
  side,
  value,
  at,
  last,
}: {
  side: Side;
  value: string;
  at: number;
  last?: boolean;
}) {
  return (
    <div className={`${GRID} py-3 ${last ? "border-t-2 border-ink" : "border-b border-ink"}`}>
      <span className="font-semibold">{side.label}</span>
      <span
        aria-hidden="true"
        className="relative order-last col-span-2 h-5 sm:order-none sm:col-span-1"
      >
        <span className="absolute inset-y-0 w-0.5 bg-ink" style={{ left: `${at}%` }} />
      </span>
      <span className="text-right font-semibold">
        <Drill
          value={value}
          title={`Spending, ${side.label}`}
          query={{ [side.field]: side.key, spend: "true" }}
        />
      </span>
    </div>
  );
}

function mergeMerchants(data: Ready, totals: Map<string, bigint>) {
  for (const step of data.steps)
    for (const m of step.merchants)
      totals.set(m.merchant, (totals.get(m.merchant) ?? 0n) + toPaise(m.delta));
  return [...totals].filter(([, v]) => v !== 0n).map(([name, v]) => ({ name, delta: fromPaise(v) }));
}
