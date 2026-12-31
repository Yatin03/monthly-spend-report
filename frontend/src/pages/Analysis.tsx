import { useState, type ReactNode } from "react";
import {
  useApi,
  type Changes,
  type Item,
  type Overview,
  type StatementInfo,
  type Txn,
} from "../api";
import { TransactionList } from "../Transactions";
import { AccountName, Amount, Direction, Drill, Loading, Notice, Status, useApp } from "../ui";
import { Waterfall, type Side } from "../Waterfall";
import { dayName, monthName, periodName, share, toPaise } from "../money";

const days = (s: StatementInfo) => (Date.parse(s.end) - Date.parse(s.start)) / 86_400_000 + 1;

/** What the user chose to compare, checked against what has been imported. */
function useComparison() {
  const { meta, month, compare } = useApp();
  const { account } = compare;
  const statements = meta.statements.filter((s) => s.account === account).reverse();
  const sides: Side[] = account
    ? statements.map((s) => ({
        field: "statement",
        key: String(s.id),
        label: periodName(s.start, s.end),
      }))
    : [...meta.months]
        .reverse()
        .map((m) => ({ field: "month", key: m, label: monthName(m) }));
  const wanted = account ? compare.current : month;
  const at = Math.max(
    0,
    sides.findIndex((s) => s.key === wanted),
  );
  const earlier = sides.slice(at + 1);
  const from = earlier.find((s) => s.key === compare.previous) ?? earlier[0];
  const chosen = statements.filter((s) => [from?.key, sides[at]!.key].includes(String(s.id)));
  return { account, sides, earlier, from, to: sides[at]!, chosen };
}

function ChangeStory({ level }: { level: "category" | "merchant" }) {
  const { meta, compare, setCompare } = useApp();
  const { account, sides, earlier, from, to, chosen } = useComparison();
  const path = account
    ? `changes/statements?current=${to.key}&previous=${from?.key}`
    : `changes?month=${to.key}&against=${from?.key ?? ""}`;
  return (
    <>
      <div className="mb-6 grid gap-3 sm:grid-cols-3" role="group" aria-label="What to compare">
        <Pick
          label="Compare"
          value={account}
          onChange={(value) => setCompare({ account: value, current: "", previous: "" })}
        >
          <option value="">Months, all accounts</option>
          {meta.accounts.map((a) => (
            <option key={a.name} value={a.name}>
              {a.name} statements
            </option>
          ))}
        </Pick>
        {account && (
          <Pick
            label="Statement"
            value={to.key}
            onChange={(current) => setCompare({ account, current, previous: "" })}
          >
            <Sides of={sides.length > 1 ? sides.slice(0, -1) : sides} />
          </Pick>
        )}
        {from && (
          <Pick
            label="Compare with"
            value={from.key}
            onChange={(previous) => setCompare({ ...compare, previous })}
          >
            <Sides of={earlier} />
          </Pick>
        )}
      </div>
      {account && !from ? (
        <Notice title="There is only one statement for this account">
          Import another one to compare them.
        </Notice>
      ) : (
        <Story key={path} path={path} level={level} account={account} from={from} to={to} />
      )}
      {chosen.length === 2 && Math.abs(days(chosen[0]!) - days(chosen[1]!)) > 3 && (
        <p className="mt-2 text-sm text-soft">
          These statements cover {days(chosen[0]!)} and {days(chosen[1]!)} days, so part of the
          difference is just time.
        </p>
      )}
      {chosen.some((s) => !s.verified) && (
        <p className="mt-2">
          <Status ok={false}>
            Not verified:{" "}
            {chosen
              .filter((s) => !s.verified)
              .map((s) => periodName(s.start, s.end))
              .join(", ")}
          </Status>
        </p>
      )}
    </>
  );
}

function Sides({ of }: { of: Side[] }) {
  const { meta } = useApp();
  return of.map((s) => (
    <option key={s.key} value={s.key}>
      {s.label}
      {s.field === "month" && !meta.complete_months.includes(s.key) && " (partial)"}
    </option>
  ));
}

function Pick({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  return (
    <label>
      <span className="label">{label}</span>
      <select className="field" value={value} onChange={(e) => onChange(e.target.value)}>
        {children}
      </select>
    </label>
  );
}

function Story({
  path,
  level,
  account,
  from,
  to,
}: {
  path: string;
  level: "category" | "merchant";
  account: string;
  from: Side | undefined;
  to: Side;
}) {
  const { data, error } = useApi<Changes>(path);
  if (!data) return <Loading error={error} />;
  if (!data.available || !from) return data.available ? null : <NotComparable data={data} />;
  const difference = toPaise(data.difference);
  const up = difference >= 0n;
  const pushing = data.steps.filter((s) => toPaise(s.delta) >= 0n === up).slice(0, 2);
  const where = account ? `with ${account}` : `in ${monthName(to.key, false)}`;
  return (
    <>
      <h1 className="text-3xl leading-tight sm:text-4xl">
        {difference === 0n ? (
          `You spent the same ${where}`
        ) : (
          <>
            You spent <Amount value={data.difference.replace("-", "")} /> {up ? "more" : "less"}{" "}
            {where}
          </>
        )}
      </h1>
      <p className="mt-2 mb-6 text-soft">
        {difference !== 0n && pushing.length > 0
          ? `Mostly ${pushing.map((s) => s.category).join(" and ")}, compared with ${from.label}.`
          : `Compared with ${from.label}.`}
      </p>
      <Waterfall key={level} data={data} by={level} from={from} to={to} />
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
          <WhereAndHow>
            <Dues dues={data.dues} />
          </WhereAndHow>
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
        </>
      )}
    </div>
  );
}

/** What the money went on, beside which card paid. Children sit under the shorter column. */
function WhereAndHow({ children }: { children: ReactNode }) {
  const { month } = useApp();
  const { data, error } = useApi<Record<Group, Item[]>>(`spending?month=${month}`);
  const [group, setGroup] = useState<"category" | "merchant">("category");
  if (!data) return <Loading error={error} />;
  const more = data[group].length - TOP;
  return (
    <div className="grid items-start gap-5 lg:grid-cols-2">
      <section className="panel" aria-labelledby="most-h">
        <h2 id="most-h" className="mb-3">
          Where you spent the most in {monthName(month, false)}
        </h2>
        <Choice
          label="Show the most by"
          value={group}
          options={[
            ["category", "Category"],
            ["merchant", "Merchant"],
          ]}
          onChange={setGroup}
        />
        <SpendBars items={data[group]} group={group} limit={TOP} />
        {more > 0 && (
          <a href="#/spending" className="link mt-3 inline-block text-sm font-medium">
            See {more} more in Spending
          </a>
        )}
      </section>
      <div className="space-y-5">
        <section className="panel" aria-labelledby="paid-with-h">
          <h2 id="paid-with-h">Which card or account paid in {monthName(month, false)}</h2>
          <p className="mt-1 mb-4 text-sm text-soft">
            Open an amount to see its payments. Card bills and transfers are not counted twice.
          </p>
          <SpendBars items={data.account} group="account" />
          <a href="#/transactions" className="link mt-3 inline-block text-sm font-medium">
            Find a payment and the card it used
          </a>
        </section>
        {children}
      </div>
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
const TOP = 6;

function SpendBars({ items, group, limit }: { items: Item[]; group: Group; limit?: number }) {
  const { month } = useApp();
  if (items.length === 0) return <p className="py-8 text-soft">No spending in {monthName(month)}.</p>;
  const amounts = items.map((i) => toPaise(i.amount));
  const top = amounts.reduce((max, a) => (a > max ? a : max), 1n);
  const total = amounts.reduce((sum, a) => sum + a, 0n);
  return (
    <ul>
      {items.slice(0, limit).map((i, at) => {
        const name = group === "month" ? monthName(i.name) : i.name;
        const amount = amounts[at]!;
        const width = Math.max(0, Number((amount * 1000n) / top) / 10);
        const percent = group === "month" ? null : share(amount, total);
        return (
          <li
            key={i.name}
            className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1.5 border-t border-line py-3"
          >
            <span className="font-medium break-words">
              {group === "account" ? <AccountName name={name} /> : name}
            </span>
            <span className="flex items-baseline justify-end gap-3">
              {percent !== null && (
                <span className="num text-sm text-soft">
                  {percent === 0 ? "under 1" : percent}%
                  <span className="sr-only"> of spending</span>
                </span>
              )}
              <Drill
                value={i.amount}
                title={group === "month" ? `Spending, ${name}` : `${name}, ${monthName(month)}`}
                query={{ month, spend: "true", [group]: i.name }}
              />
            </span>
            <span aria-hidden="true" className="col-span-2 h-3">
              <span
                className="block h-full rounded-r-[3px] bg-accent"
                style={{ width: `${width}%` }}
              />
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function SpendingPage() {
  const { month } = useApp();
  const [group, setGroup] = useState<Group>("category");
  const { data, error } = useApi<Record<Group, Item[]>>(`spending?month=${month}`);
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
          ["account", "Card or account"],
          ["month", "Month"],
        ]}
        onChange={setGroup}
      />
      {data ? <SpendBars items={data[group]} group={group} /> : <Loading error={error} />}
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
  account: string;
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
                      <span className="flex flex-wrap items-center gap-x-1.5 text-sm">
                        Paid with <AccountName name={s.account} />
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
