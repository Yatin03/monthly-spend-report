import { useState } from "react";
import { useApi, type Changes, type Item, type Overview, type Txn } from "../api";
import { TransactionList } from "../Transactions";
import { Amount, Direction, Drill, Loading, Notice, Status, useApp } from "../ui";
import { Waterfall } from "../Waterfall";
import { dayName, monthName, toPaise } from "../money";

function useChanges() {
  const { month } = useApp();
  return useApi<Changes>(`changes?month=${month}`);
}

function ChangeStory({ level }: { level: "category" | "merchant" }) {
  const { month } = useApp();
  const { data, error } = useChanges();
  if (!data) return <Loading error={error} />;
  if (!data.available) return <NotComparable data={data} />;
  const up = toPaise(data.difference) >= 0n;
  const pushing = data.steps.filter((s) => toPaise(s.delta) >= 0n === up).slice(0, 2);
  return (
    <>
      <h1 className="text-3xl leading-tight sm:text-4xl">
        {toPaise(data.difference) === 0n ? (
          "You spent the same as last month"
        ) : (
          <>
            You spent <Amount value={data.difference.replace("-", "")} /> {up ? "more" : "less"} in{" "}
            {monthName(month, false)}
          </>
        )}
      </h1>
      {pushing.length > 0 && (
        <p className="mt-2 mb-6 text-soft">
          Mostly {pushing.map((s) => s.category).join(" and ")}, compared with{" "}
          {monthName(data.previous)}.
        </p>
      )}
      <Waterfall key={`${month}-${level}`} data={data} by={level} />
      <p className="mt-4 text-sm text-soft">
        The steps add up exactly to the difference. The scale is zoomed in to show them.
      </p>
    </>
  );
}

function NotComparable({ data }: { data: Extract<Changes, { available: false }> }) {
  const { month } = useApp();
  return (
    <>
      <h1 className="mb-4">What changed in {monthName(month)}</h1>
      <Notice title="These months cannot be compared yet">
        <p>Only complete months are compared, so a missing statement never looks like a saving.</p>
        <ul className="mt-2 space-y-1">
          {Object.entries(data.missing)
            .filter(([, names]) => names.length > 0)
            .map(([m, names]) => (
              <li key={m}>
                {monthName(m)} needs {names.join(", ")}
              </li>
            ))}
        </ul>
        <a href="#/import" className="link mt-3 inline-block font-medium text-ink">
          Import statements
        </a>
      </Notice>
    </>
  );
}

export function OverviewPage() {
  const { month } = useApp();
  const { data, error } = useApi<Overview>(`overview?month=${month}`);
  return (
    <div className="space-y-5">
      <section className="panel">
        <ChangeStory level="category" />
      </section>
      {!data ? (
        <Loading error={error} />
      ) : (
        <>
          {!data.complete && (
            <Notice title={`${monthName(month)} is a partial month`}>
              Not fully covered: {data.missing_accounts.join(", ")}. The figures below may be low.
            </Notice>
          )}
          <div className="grid items-start gap-5 lg:grid-cols-2">
            <section className="panel" aria-labelledby="month-h">
              <h2 id="month-h">{monthName(month)} in and out</h2>
              <dl className="mt-3">
                <Line name="Income" value={data.income} query={{ month, kind: "income" }} />
                <Line name="Spending" value={data.spending} query={{ month, spend: "true" }} />
                <Line
                  name="Payments to people"
                  value={data.people}
                  query={{ month, spend: "true", category: "Payments to people" }}
                />
                <div className="flex justify-between gap-4 border-t-2 border-ink py-3 font-semibold">
                  <dt>Net</dt>
                  <dd>
                    <Drill
                      value={data.net}
                      title={`Income and spending, ${monthName(month)}`}
                      query={{ month, kind: "income,spending,fee,refund,emi_principal" }}
                    />
                  </dd>
                </div>
              </dl>
              {toPaise(data.other_credits) > 0n && (
                <p className="mt-2 text-sm text-soft">
                  Another{" "}
                  <Drill
                    value={data.other_credits}
                    title="Money in that is not labelled as income"
                    query={{ month, kind: "other_credit" }}
                  />{" "}
                  came in but is not labelled as income, so it is left out.
                </p>
              )}
              {Object.entries(data.foreign).map(([code, value]) => (
                <p key={code} className="mt-2 text-sm text-soft">
                  <Amount value={value} currency={code} /> spent with no rupee amount printed. It is
                  not in these totals.
                </p>
              ))}
            </section>
            <Dues dues={data.dues} />
          </div>
        </>
      )}
    </div>
  );
}

function Line({ name, value, query }: { name: string; value: string; query: Record<string, string> }) {
  const { month } = useApp();
  return (
    <div className="flex justify-between gap-4 border-t border-line py-3">
      <dt>{name}</dt>
      <dd>
        <Drill value={value} title={`${name}, ${monthName(month)}`} query={query} />
      </dd>
    </div>
  );
}

function Dues({ dues }: { dues: Overview["dues"] }) {
  return (
    <section className="panel" aria-labelledby="dues-h">
      <h2 id="dues-h">Card dues</h2>
      <p className="mt-1 text-sm text-soft">From each card's latest statement.</p>
      {dues.length === 0 && (
        <p className="mt-4 text-sm">
          No totals yet. Add the total due and due date when you import a card statement.
        </p>
      )}
      <ul className="mt-3">
        {dues.map((d) => (
          <li key={d.account} className="border-t border-line py-3">
            <div className="flex justify-between gap-4">
              <span className="font-medium">{d.account}</span>
              <Drill
                value={d.remaining}
                title={`${d.account}, since ${dayName(d.since)}`}
                query={{ account: d.account, since: d.since }}
              />
            </div>
            <div className="mt-1 flex flex-wrap justify-between gap-x-4 gap-y-1 text-sm">
              <span className="text-soft">
                {toPaise(d.remaining) === 0n
                  ? "Paid"
                  : d.due_date
                    ? `Due ${dayName(d.due_date)}`
                    : "No due date given"}
              </span>
              <Status ok={d.verified}>
                {d.verified ? (
                  "Verified"
                ) : (
                  <>
                    Not verified
                    {d.gap && (
                      <>
                        , out by <Amount value={d.gap.replace("-", "")} />
                      </>
                    )}
                  </>
                )}
              </Status>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function ChangesPage() {
  const [level, setLevel] = useState<"category" | "merchant">("category");
  return (
    <section className="panel">
      <Choice
        label="Group by"
        value={level}
        options={[
          ["category", "Category"],
          ["merchant", "Merchant"],
        ]}
        onChange={setLevel}
      />
      <ChangeStory level={level} />
    </section>
  );
}

function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: [T, string][];
  onChange: (value: T) => void;
}) {
  return (
    <fieldset className="mb-6 flex flex-wrap gap-x-5 gap-y-2 text-sm">
      <legend className="sr-only">{label}</legend>
      {options.map(([key, text]) => (
        <label key={key} className="flex min-h-8 items-center gap-2">
          <input
            type="radio"
            name={label}
            checked={value === key}
            onChange={() => onChange(key)}
            className="size-4 accent-(--accent)"
          />
          {text}
        </label>
      ))}
    </fieldset>
  );
}

type Group = "category" | "merchant" | "account" | "month";

export function SpendingPage() {
  const { month } = useApp();
  const [group, setGroup] = useState<Group>("category");
  const { data, error } = useApi<Record<Group, Item[]>>(`spending?month=${month}`);
  const items = data?.[group] ?? [];
  const top = items.reduce((max, i) => (toPaise(i.amount) > max ? toPaise(i.amount) : max), 1n);
  return (
    <section className="panel">
      <h1 className="mb-4">
        {group === "month" ? "Spending by month" : `Spending in ${monthName(month)}`}
      </h1>
      <Choice<Group>
        label="Show by"
        value={group}
        options={[
          ["category", "Category"],
          ["merchant", "Merchant"],
          ["account", "Account"],
          ["month", "Month"],
        ]}
        onChange={setGroup}
      />
      {!data ? (
        <Loading error={error} />
      ) : items.length === 0 ? (
        <p className="py-8 text-soft">No spending in {monthName(month)}.</p>
      ) : (
        <ul>
          {items.map((i) => {
            const name = group === "month" ? monthName(i.name) : i.name;
            const width = Math.max(0, Number((toPaise(i.amount) * 1000n) / top) / 10);
            return (
              <li
                key={i.name}
                className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1.5 border-t border-line py-3 sm:grid-cols-[13rem_1fr_8.5rem]"
              >
                <span className="min-w-0 font-medium break-words">{name}</span>
                <span
                  aria-hidden="true"
                  className="order-last col-span-2 h-3 sm:order-none sm:col-span-1"
                >
                  <span
                    className="block h-full rounded-r-[3px] bg-accent"
                    style={{ width: `${width}%` }}
                  />
                </span>
                <span className="text-right">
                  <Drill
                    value={i.amount}
                    title={group === "month" ? `Spending, ${name}` : `${name}, ${monthName(month)}`}
                    query={{ month, spend: "true", [group]: i.name }}
                  />
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

interface Standing {
  merchant: string;
  emi: boolean;
  months: number;
  first: string;
  latest: string;
  rise: string;
  last_seen: string;
  ids: number[];
}

export function RecurringPage() {
  const { data, error } = useApi<Standing[]>("recurring");
  if (!data) return <Loading error={error} />;
  const groups: [string, Standing[]][] = [
    ["Subscriptions and standing payments", data.filter((s) => !s.emi)],
    ["EMIs", data.filter((s) => s.emi)],
  ];
  return (
    <section className="panel">
      <h1>Recurring payments</h1>
      <p className="mt-1 text-sm text-soft">
        Charged once a month for at least three months, at a steady price.
      </p>
      {data.length === 0 && <p className="py-8">Nothing recurring found yet.</p>}
      {groups
        .filter(([, items]) => items.length > 0)
        .map(([title, items]) => (
          <div key={title} className="mt-6">
            <h2>{title}</h2>
            <ul className="mt-2">
              {items.map((s) => {
                const rise = toPaise(s.rise);
                return (
                  <li
                    key={s.merchant}
                    className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 border-t border-line py-3"
                  >
                    <span className="min-w-0">
                      <span className="font-medium break-words">{s.merchant}</span>
                      <span className="block text-sm text-soft">
                        {s.months} payments, last on {dayName(s.last_seen)}
                      </span>
                    </span>
                    <span className="text-right">
                      <Drill value={s.latest} title={s.merchant} query={{ ids: s.ids.join() }} />
                      {rise !== 0n && (
                        <span className="flex items-center gap-1 text-sm">
                          <Direction up={rise > 0n} />
                          <span>
                            {rise > 0n ? "Up" : "Down"} from <Amount value={s.first} />
                          </span>
                        </span>
                      )}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
    </section>
  );
}

export function FeesPage() {
  const { data, error } = useApi<{ total: string; groups: (Item & { ids: number[] })[] }>("fees");
  if (!data) return <Loading error={error} />;
  return (
    <section className="panel">
      <h1>
        {data.groups.length === 0 ? (
          "No fees found"
        ) : (
          <>
            <Amount value={data.total} /> in fees and interest
          </>
        )}
      </h1>
      <p className="mt-1 mb-4 text-sm text-soft">Across every statement you have imported.</p>
      <ul>
        {data.groups.map((g) => (
          <li key={g.name} className="flex justify-between gap-4 border-t border-line py-3">
            <span className="font-medium">{g.name}</span>
            <Drill value={g.amount} title={g.name} query={{ ids: g.ids.join() }} />
          </li>
        ))}
      </ul>
    </section>
  );
}

interface Unverified {
  account: string;
  start: string;
  end: string;
  gap: string | null;
  reason: string;
}
type Checks = Record<string, Txn[]> & { not_verified: Unverified[] };

const CHECKS: [string, string, string][] = [
  ["duplicates", "Possible duplicate charges", "Same merchant and amount within three days."],
  ["unusual", "Unusual amounts", "More than three times what this merchant normally costs."],
  ["new_merchants", "New merchants", "First seen in the latest month."],
  ["unmatched_card_payments", "Card payments missing their other side", "Not counted as spending."],
  ["uncategorised", "Uncategorised", "Nothing is guessed, so these need you."],
];

export function ChecksPage() {
  const { data, error, reload } = useApi<Checks>("checks");
  if (!data) return <Loading error={error} />;
  const found = CHECKS.filter(([key]) => (data[key] ?? []).length > 0);
  if (found.length === 0 && data.not_verified.length === 0)
    return (
      <section className="panel">
        <h1>Nothing to check</h1>
        <p className="mt-2 text-soft">Every statement adds up and no charge looks odd.</p>
      </section>
    );
  return (
    <div className="space-y-5">
      <h1>Worth a second look</h1>
      {data.not_verified.length > 0 && (
        <section className="panel">
          <h2>Statements that are not verified</h2>
          <ul className="mt-3">
            {data.not_verified.map((s) => (
              <li key={`${s.account}${s.start}`} className="border-t border-line py-3">
                <p className="font-medium">
                  {s.account}, {dayName(s.start)} to {dayName(s.end)}
                </p>
                <Status ok={false}>
                  {s.gap ? (
                    <>
                      Out by <Amount value={s.gap.replace("-", "")} />. A row may be missing or
                      misread.
                    </>
                  ) : (
                    `Could not check: ${s.reason}.`
                  )}
                </Status>
              </li>
            ))}
          </ul>
        </section>
      )}
      {found.map(([key, title, why]) => (
        <section key={key} className="panel">
          <h2>{title}</h2>
          <p className="mt-1 mb-3 text-sm text-soft">{why}</p>
          <TransactionList rows={data[key]!} onChange={reload} />
        </section>
      ))}
    </div>
  );
}
