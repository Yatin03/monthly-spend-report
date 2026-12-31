import {
  ArrowDown,
  ArrowUp,
  CreditCard,
  Repeat,
  SearchAlert,
  type LucideIcon,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import {
  queryString,
  useApi,
  type Changes,
  type Charge,
  type ChargeGroup,
  type Charges,
  type Flows,
  type Item,
  type Overview,
  type Query,
  type StatementInfo,
  type Txn,
} from "../api";
import { TransactionList } from "../Transactions";
import { coloursFor, Dot, FlowPanel, Pie } from "../Charts";
import {
  AccountName,
  Amount,
  Choice,
  Direction,
  Drill,
  Loading,
  Notice,
  Status,
  useApp,
} from "../ui";
import { Waterfall, type Side } from "../Waterfall";
import { biggestFirst, dayName, format, fromPaise, monthName, periodName, share, toPaise } from "../money";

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
  const { meta, compare, setCompare, account: only } = useApp();
  const { account, sides, earlier, from, to, chosen } = useComparison();
  const path = account
    ? `changes/statements?current=${to.key}&previous=${from?.key}`
    : `changes?${queryString({ month: to.key, against: from?.key ?? "", account: only })}`;
  return (
    <>
      <div className="mb-5 grid gap-3 sm:grid-cols-3" role="group" aria-label="What to compare">
        <Pick
          label="Compare"
          value={account}
          onChange={(value) => setCompare({ account: value, current: "", previous: "" })}
        >
          <option value="">Months, {only || "all accounts"}</option>
          {meta.accounts
            .filter((a) => !only || a.name === only)
            .map((a) => (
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
  const { complete } = useApp();
  return of.map((s) => (
    <option key={s.key} value={s.key}>
      {s.label}
      {s.field === "month" && !complete.includes(s.key) && " (partial)"}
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
      <h2 className="text-2xl leading-tight tracking-tight text-balance sm:text-[1.75rem]">
        {difference === 0n ? (
          `You spent the same ${where}`
        ) : (
          <>
            You spent <Amount value={data.difference.replace("-", "")} /> {up ? "more" : "less"}{" "}
            {where}
          </>
        )}
      </h2>
      <p className="mt-1.5 mb-5 text-soft">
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
      <h2 className="mb-4">What changed in {monthName(month)}</h2>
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
  const { meta, month, account } = useApp();
  const bank = meta.accounts.find((a) => a.name === account)?.kind === "bank";
  const query = queryString({ month, account });
  const { data, error } = useApi<Overview>(`overview?${query}`, true);
  const spending = useApi<Record<Group, Item[]>>(`spending?${query}`, true);
  const charges = useApi<Charges>(`charges?${query}`, true);
  const flows = useApi<Flows>(`flows?${query}`, true);
  if (!data || !spending.data || !charges.data || !flows.data)
    return <Loading error={error ?? spending.error ?? charges.error ?? flows.error} />;
  return (
    <div className="space-y-5">
      {!data.complete && (
        <Notice title={`${monthName(month)} is a partial month`}>
          Not fully covered: {data.missing_accounts.join(", ")}. The figures below may be low.
        </Notice>
      )}
      <Figures data={data} bank={bank} />
      <Trend items={spending.data.month} />
      <FlowPanel data={flows.data} categories={spending.data.category} />
      <CallOuts data={charges.data} />
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
        <section className="panel" aria-label="What changed">
          <ChangeStory level="category" />
        </section>
        <div className="space-y-5">
          <Most data={spending.data} />
          {!account && (
            <section className="panel" aria-labelledby="paid-with-h">
              <h2 id="paid-with-h">Which card or account paid</h2>
              <p className="mt-1 mb-3 text-sm text-soft">
                {monthName(month)}. Card bills and transfers are not counted twice.
              </p>
              <Shares items={spending.data.account} group="account" />
              <a href="#/transactions" className="link mt-3 inline-block text-sm font-medium">
                Find a payment and the card it used
              </a>
            </section>
          )}
          {!bank && <Dues dues={data.dues} />}
        </div>
      </div>
    </div>
  );
}

/** The month at a glance. Changes are shown only when both months are complete. */
function Figures({ data, bank }: { data: Overview; bank: boolean }) {
  const { month } = useApp();
  const next = data.dues
    .filter((d) => toPaise(d.remaining) > 0n)
    .sort((a, b) => (a.due_date ?? "9999").localeCompare(b.due_date ?? "9999"))[0];
  const name = monthName(month);
  return (
    <section aria-label={`${name} in figures`}>
      <dl className="grid grid-cols-1 gap-3 min-[22rem]:grid-cols-2 sm:gap-5 lg:grid-cols-4">
        <Figure
          name="Spending"
          value={data.spending}
          title={`Spending, ${name}`}
          query={{ month, spend: "true" }}
        >
          <Since now={data.spending} before={data.previous?.spending} data={data} />
        </Figure>
        <Figure
          name="Income"
          value={data.income}
          title={`Income, ${name}`}
          query={{ month, kind: "income" }}
        >
          <Since now={data.income} before={data.previous?.income} data={data} />
        </Figure>
        <Figure
          name="Net"
          value={data.net}
          title={`Income and spending, ${name}`}
          query={{ month, kind: "income,spending,fee,refund,emi_principal" }}
        >
          {toPaise(data.people) === 0n ? (
            "Income less spending"
          ) : (
            <>
              After{" "}
              <Drill
                value={data.people}
                title={`Payments to people, ${name}`}
                query={{ month, spend: "true", category: "Payments to people" }}
              />{" "}
              to people
            </>
          )}
        </Figure>
        {next ? (
          <Figure
            name="Next card due"
            value={next.remaining}
            title={`${next.account}, since ${dayName(next.since)}`}
            query={{ account: next.account, since: next.since }}
          >
            {next.due_date ? `${dayName(next.due_date)}, ` : ""}
            {next.account}
          </Figure>
        ) : (
          <Figure name="Next card due">
            {bank
              ? "This is a bank account"
              : data.dues.length > 0
                ? "Every card is paid"
                : "No card totals added yet"}
          </Figure>
        )}
      </dl>
      {toPaise(data.other_credits) > 0n && (
        <p className="mt-3 text-sm text-soft">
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
        <p key={code} className="mt-3 text-sm text-soft">
          <Amount value={value} currency={code} /> spent with no rupee amount printed. It is not in
          these totals.
        </p>
      ))}
    </section>
  );
}

function Figure({
  name,
  value,
  title = name,
  query = {},
  children,
}: {
  name: string;
  value?: string;
  title?: string;
  query?: Query;
  children: ReactNode;
}) {
  return (
    <div className="rounded-xl border border-line bg-card p-4 sm:px-5">
      <dt className="text-sm font-medium text-soft">{name}</dt>
      <dd>
        <p className="mt-1 text-xl font-semibold tracking-tight sm:text-2xl">
          {value === undefined ? (
            "None"
          ) : (
            <Drill value={value} title={title} query={query} className="no-underline" />
          )}
        </p>
        <p className="mt-1 text-sm text-soft">{children}</p>
      </dd>
    </div>
  );
}

function Since({ now, before, data }: { now: string; before?: string; data: Overview }) {
  if (before === undefined || !data.previous) return "No complete month before it";
  const difference = toPaise(now) - toPaise(before);
  const month = monthName(data.previous.month, false);
  if (difference === 0n) return `Same as ${month}`;
  const up = difference > 0n;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1">
      {up ? (
        <ArrowUp size={14} aria-hidden="true" />
      ) : (
        <ArrowDown size={14} aria-hidden="true" />
      )}
      <Amount value={fromPaise(up ? difference : -difference)} /> {up ? "more" : "less"} than {month}
    </span>
  );
}

/** Money that leaves quietly: subscriptions, card fees, and the small print. */
function CallOuts({ data }: { data: Charges }) {
  const { month } = useApp();
  const since = `${monthName(data.first_month)} to ${monthName(month)}`;
  const unlabelled = data.unlabelled.items.length;
  return (
    <section aria-labelledby="quiet-h">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id="quiet-h">Subscriptions, fees and hidden charges</h2>
        <p className="text-sm text-soft">{since}</p>
      </div>
      <div className="grid gap-3 sm:gap-5 lg:grid-cols-3">
        <CallOut
          icon={Repeat}
          name="Subscriptions"
          group={data.subscriptions}
          empty="No subscriptions found."
          more="recurring"
        >
          {unlabelled > 0 && (
            <p className="mt-3 border-t border-line pt-3 text-sm">
              Also charged every month:{" "}
              {data.unlabelled.items.map((u, i) => (
                <span key={u.name}>
                  {i > 0 && ", "}
                  {u.name} <Drill value={u.month} title={u.name} query={{ ids: u.ids.join() }} />
                </span>
              ))}
              . If {unlabelled === 1 ? "it is a subscription" : "these are subscriptions"}, open{" "}
              {unlabelled === 1 ? "it" : "them"} and set the category.
            </p>
          )}
        </CallOut>
        <CallOut
          icon={CreditCard}
          name="Card and bank fees"
          group={data.fees}
          empty="No late fees, annual fees or interest."
          more="fees"
        />
        <CallOut
          icon={SearchAlert}
          name="Hidden charges"
          group={data.hidden}
          empty="None printed on your statements."
          more="fees"
        >
          <p className="mt-3 text-sm text-soft">
            Small charges added to what you bought. Costs mixed into a price or an exchange rate are
            not printed, so they cannot be found.
          </p>
        </CallOut>
      </div>
    </section>
  );
}

const LISTED = 4;

function CallOut({
  icon: Icon,
  name,
  group,
  empty,
  more,
  children,
}: {
  icon: LucideIcon;
  name: string;
  group: ChargeGroup;
  empty: string;
  more: string;
  children?: ReactNode;
}) {
  const { month } = useApp();
  const rest = group.items.length - LISTED;
  return (
    <section className="panel" aria-label={name}>
      <h3 className="flex items-center gap-2 text-sm font-medium">
        <Icon size={18} aria-hidden="true" className="shrink-0 text-accent" />
        {name}
      </h3>
      {group.items.length === 0 ? (
        <p className="mt-3 text-sm text-soft">{empty}</p>
      ) : (
        <>
          <p className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">
            <ChargeDrill value={group.year.replace("-", "")} title={name} ids={group.ids} />
            {group.year.startsWith("-") && " refunded"}
          </p>
          <p className="mt-0.5 text-sm text-soft">
            {toPaise(group.month) === 0n ? "None" : <Amount value={group.month.replace("-", "")} />} of it in{" "}
            {monthName(month, false)}
          </p>
          <ul className="mt-3 border-t border-line pt-1.5">
            {group.items.slice(0, LISTED).map((c) => (
              <ChargeRow key={c.name} charge={c} />
            ))}
          </ul>
          {rest > 0 && (
            <a href={`#/${more}`} className="link mt-2 inline-block text-sm font-medium">
              See {rest} more
            </a>
          )}
        </>
      )}
      {children}
    </section>
  );
}

function ChargeRow({ charge: c }: { charge: Charge }) {
  const up = c.was !== null && toPaise(c.month) > toPaise(c.was);
  return (
    <li className="py-1.5 text-sm">
      <div className="flex items-baseline justify-between gap-4">
        <span className="min-w-0 break-words">{c.name}</span>
        <ChargeDrill value={c.year} title={c.name} ids={c.ids} />
      </div>
      {c.was !== null && (
        <p className="flex gap-1 text-soft [&>svg]:mt-0.5 [&>svg]:shrink-0">
          <Direction up={up} />
          <span>
            Now <Amount value={c.month} /> a month, {up ? "up" : "down"} from{" "}
            <Amount value={c.was} /> in {monthName(c.was_until)}
          </span>
        </p>
      )}
    </li>
  );
}

const ChargeDrill = ({ value, title, ids }: { value: string; title: string; ids: number[] }) => (
  <Drill value={value} title={title} query={{ ids: ids.join(), spend: "true" }} />
);

const SPAN = 13; // a year, and the same month of the year before

/** Spending for each month, for the chosen accounts. Each bar also picks its month. */
function Trend({ items }: { items: Item[] }) {
  const { complete: whole, account, month, setMonth, hidden } = useApp();
  const at = items.findIndex((i) => i.name === month);
  const end = at < items.length - SPAN ? Math.max(at + 1, SPAN) : items.length;
  const shown = items.slice(Math.max(0, end - SPAN), end);
  const amounts = shown.map((i) => toPaise(i.amount));
  const top = amounts.reduce((max, a) => (a > max ? a : max), 1n);
  const partial = shown.some((i) => !whole.includes(i.name));
  const full = amounts.filter((_, n) => whole.includes(shown[n]!.name));
  const average = full.reduce((sum, a) => sum + a, 0n) / BigInt(full.length || 1);
  return (
    <section className="panel" aria-labelledby="trend-h">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="trend-h">Spending by month</h2>
        <p className="text-sm font-medium">{account || "All accounts"}</p>
      </div>
      <p className="mt-1 text-sm text-soft">
        {full.length > 1 && (
          <>
            <Amount value={fromPaise(average)} /> a month on average
            {partial && ", not counting partial months"}.{" "}
          </>
        )}
        Choose a bar to see that month.{partial && " Dashed bars are partial months."}
      </p>
      <ul className="mt-9 flex gap-1 sm:gap-2.5">
        {shown.map((i, n) => {
          const complete = whole.includes(i.name);
          const height = Math.max(0, Number((amounts[n]! * 1000n) / top) / 10);
          const chosen = i.name === month;
          return (
            <li key={i.name} className="min-w-0 flex-1">
              <button
                type="button"
                aria-pressed={chosen}
                aria-label={`${monthName(i.name)}${complete ? "" : ", partial"}, ${
                  hidden ? "amount hidden" : format(i.amount)
                }`}
                onClick={() => setMonth(i.name)}
                className="group block w-full"
              >
                <span className="flex h-40 items-end border-b border-strong">
                  <span
                    className={`relative mx-auto block w-full max-w-11 rounded-t-[4px] motion-safe:transition-[height] motion-safe:duration-300 ${
                      complete || height === 0 ? "" : "border-2 border-b-0 border-dashed border-strong"
                    } ${chosen ? "bg-accent" : complete ? "bg-muted group-hover:bg-strong" : "bg-tint group-hover:bg-muted"}`}
                    style={{ height: `${height}%` }}
                  >
                    <span
                      className={`num pointer-events-none absolute bottom-full left-1/2 mb-1.5 -translate-x-1/2 rounded bg-card px-1 text-xs font-semibold whitespace-nowrap group-hover:visible group-hover:z-10 group-focus-visible:visible group-focus-visible:z-10 ${
                        chosen ? "" : "invisible"
                      } ${n === 0 ? "left-0 translate-x-0" : ""} ${
                        n === shown.length - 1 ? "right-0 left-auto translate-x-0" : ""
                      }`}
                    >
                      {hidden ? "₹••••" : format(i.amount)}
                    </span>
                  </span>
                </span>
                <span
                  className={`mt-1.5 block text-center text-xs ${chosen ? "font-semibold" : "text-soft"}`}
                >
                  {monthName(i.name, false)}
                  {(n === 0 || i.name.endsWith("-01")) && (
                    <span className="block font-normal text-soft">{i.name.slice(0, 4)}</span>
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Most({ data }: { data: Record<Group, Item[]> }) {
  const { month } = useApp();
  const [group, setGroup] = useState<"category" | "merchant">("category");
  const more = data[group].length - TOP;
  return (
    <section className="panel" aria-labelledby="most-h">
      <h2 id="most-h">Where you spent the most</h2>
      <p className="mt-1 mb-3 text-sm text-soft">{monthName(month)}</p>
      <Choice
        label="Show the most by"
        value={group}
        options={[
          ["category", "Category"],
          ["merchant", "Merchant"],
        ]}
        onChange={setGroup}
      />
      <Shares items={data[group]} group={group} limit={TOP} />
      <Unlabelled items={data.category} />
      {more > 0 && (
        <a href="#/spending" className="link mt-3 inline-block text-sm font-medium">
          See {more} more in Spending
        </a>
      )}
    </section>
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

type Group = "category" | "merchant" | "account" | "month";
const TOP = 6;

const shareTitle = (name: string, month: string) => `${name}, ${monthName(month)}`;

/** Parts of a whole, as a pie or as bars. Both list every name with its amount. */
function Shares({
  items,
  group,
  limit,
  wide = false,
}: {
  items: Item[];
  group: "category" | "merchant" | "account";
  limit?: number;
  wide?: boolean;
}) {
  const { month, open } = useApp();
  const [view, setView] = useState<"pie" | "bars">("pie");
  const colours = coloursFor(items);
  return (
    <>
      <div className="inline-block">
        <Choice
          label={`Show ${group} as`}
          value={view}
          options={[
            ["pie", "Pie"],
            ["bars", "Bars"],
          ]}
          onChange={setView}
        />
      </div>
      {view === "bars" ? (
        <SpendBars items={items} group={group} limit={limit} />
      ) : (
        <div className={wide ? "gap-10 md:flex md:items-start" : ""}>
          <Pie
            items={items}
            colours={colours}
            onOpen={(i) =>
              open(shareTitle(i.name, month), { month, spend: "true", [group]: i.name })
            }
          />
          <div className="min-w-0 flex-1">
            <SpendBars items={items} group={group} limit={limit} colours={colours} />
          </div>
        </div>
      )}
    </>
  );
}

/** Says why most of a chart can be one colour, and where to fix it. */
function Unlabelled({ items }: { items: Item[] }) {
  const total = items.reduce((sum, i) => sum + toPaise(i.amount), 0n);
  const unknown = items.find((i) => i.name === "Uncategorised");
  const percent = unknown && share(toPaise(unknown.amount), total);
  if (!percent || percent < 10) return null;
  return (
    <p className="mt-3 rounded-lg bg-sunk p-3 text-sm">
      {percent}% has no category. The app does not know the name, or the bank did not print who was
      paid.{" "}
      <a href="#/label" className="link font-medium">
        Label payments
      </a>{" "}
      lists them by name, biggest first.
    </p>
  );
}

function SpendBars({
  items,
  group,
  limit,
  colours,
}: {
  items: Item[];
  group: Group;
  limit?: number;
  colours?: Map<string, string>; // the pie above has these, so dots replace the bars
}) {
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
            className="relative grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1.5 rounded-md -mx-2 px-2 py-2.5 hover:bg-sunk"
          >
            <span className="flex min-w-0 items-center font-medium">
              {colours && <Dot colour={colours.get(i.name)} />}
              <span className="min-w-0 break-words">
                {group === "account" ? <AccountName name={name} /> : name}
              </span>
            </span>
            <span className="flex items-baseline justify-end gap-3">
              {amount < 0n && <span className="text-sm text-soft">refunded</span>}
              {percent !== null && (
                <span className="num text-sm text-soft">
                  {percent === 0 ? "under 1" : percent}%
                  <span className="sr-only"> of spending</span>
                </span>
              )}
              <Drill
                value={i.amount}
                title={group === "month" ? `Spending, ${name}` : shareTitle(name, month)}
                query={{ month, spend: "true", [group]: i.name }}
                className="after:absolute after:inset-0" // the whole row opens it
              />
            </span>
            {!colours && (
              <span aria-hidden="true" className="col-span-2 h-2 rounded-r-[3px] bg-sunk">
                <span
                  className="block h-full rounded-r-[3px] bg-accent"
                  style={{ width: `${width}%` }}
                />
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function SpendingPage() {
  const { month, account } = useApp();
  const [group, setGroup] = useState<Group>("category");
  const { data, error } = useApi<Record<Group, Item[]>>(
    `spending?${queryString({ month, account })}`,
    true,
  );
  return (
    <section className="panel">
      <h2 className="mb-4">
        {group === "month" ? "Spending by month" : `Spending in ${monthName(month)}`}
      </h2>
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
      {!data ? (
        <Loading error={error} />
      ) : group === "month" ? (
        <SpendBars items={data.month} group="month" />
      ) : (
        <Shares items={data[group]} group={group} wide />
      )}
      {data && group === "category" && <Unlabelled items={data.category} />}
    </section>
  );
}

export function FlowPage() {
  const { month, account } = useApp();
  const query = queryString({ month, account });
  const flows = useApi<Flows>(`flows?${query}`, true);
  const spending = useApi<Record<Group, Item[]>>(`spending?${query}`, true);
  if (!flows.data || !spending.data) return <Loading error={flows.error ?? spending.error} />;
  return <FlowPanel data={flows.data} categories={spending.data.category} />;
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
      <p className="text-sm text-soft">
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

type FeeGroup = Item & { ids: number[]; hidden: boolean };

export function FeesPage() {
  const { data, error } = useApi<{ total: string; groups: FeeGroup[] }>("fees");
  if (!data) return <Loading error={error} />;
  return (
    <section className="panel">
      <h2>
        {data.groups.length === 0 ? (
          "No fees found"
        ) : (
          <>
            <Amount value={data.total} /> in fees and interest
          </>
        )}
      </h2>
      <p className="mt-1 mb-4 text-sm text-soft">Across every statement you have imported.</p>
      {(
        [
          ["Card and bank fees", data.groups.filter((g) => !g.hidden)],
          ["Hidden charges", data.groups.filter((g) => g.hidden)],
        ] as [string, FeeGroup[]][]
      )
        .filter(([, groups]) => groups.length > 0)
        .map(([title, groups]) => (
          <div key={title} className="mt-6">
            <h3 className="mb-2 font-semibold">{title}</h3>
            <ul>
              {groups.map((g) => (
                <li key={g.name} className="flex justify-between gap-4 border-t border-line py-3">
                  <span>{g.name}</span>
                  <ChargeDrill value={g.amount} title={g.name} ids={g.ids} />
                </li>
              ))}
            </ul>
          </div>
        ))}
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
        <h2>Nothing to check</h2>
        <p className="mt-2 text-soft">Every statement adds up and no charge looks odd.</p>
      </section>
    );
  return (
    <div className="space-y-5">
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
          <p className="mt-1 mb-3 text-sm text-soft">
            {why}{" "}
            {key === "uncategorised" && (
              <a href="#/label" className="link">
                Label them by name
              </a>
            )}
          </p>
          <TransactionList rows={biggestFirst(data[key]!, (t) => t.amount)} onChange={reload} />
        </section>
      ))}
    </div>
  );
}
