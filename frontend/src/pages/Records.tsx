import { Check, CircleDashed, Download, Minus, TriangleAlert } from "lucide-react";
import { useDeferredValue, useState, type FormEvent } from "react";
import { post, queryString, useApi, type Found, type MonthReset } from "../api";
import { monthName, periodName } from "../money";
import { TransactionList } from "../Transactions";
import { AccountName, Amount, Loading, useApp } from "../ui";
import { Backup, PASSWORD_FIELD, Restore } from "./Backup";

export function TransactionsPage() {
  const { meta } = useApp();
  const [filter, setFilter] = useState({ q: "", month: "", category: "", account: "" });
  const query = useDeferredValue(queryString(filter));
  const { data, error, reload } = useApi<Found>(`transactions?${query}`);
  const [last, setLast] = useState(data);
  if (data && data !== last) setLast(data); // keep the old rows on screen while typing
  const view = data ?? last;
  const set = (key: keyof typeof filter) => (e: { target: { value: string } }) =>
    setFilter({ ...filter, [key]: e.target.value });
  return (
    <section className="panel">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2>Find a payment</h2>
        <a className="btn" href="/api/export.csv" download>
          <Download size={16} aria-hidden="true" />
          Export CSV
        </a>
      </div>
      <div className="mt-4 mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label>
          <span className="label">Search</span>
          <input type="search" className="field" value={filter.q} onChange={set("q")} />
        </label>
        <Select label="Month" value={filter.month} onChange={set("month")}>
          {[...meta.months].reverse().map((m) => (
            <option key={m} value={m}>
              {monthName(m)}
            </option>
          ))}
        </Select>
        <Select label="Category" value={filter.category} onChange={set("category")}>
          {meta.categories.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </Select>
        <Select label="Card or account" value={filter.account} onChange={set("account")}>
          {meta.accounts.map((a) => (
            <option key={a.name}>{a.name}</option>
          ))}
        </Select>
      </div>
      {!view ? (
        <Loading error={error} />
      ) : (
        <>
          <p className="mb-3 text-sm text-soft" role="status">
            {view.rows.length} found, adding up to <Amount value={view.total} />
          </p>
          <TransactionList key={query} rows={view.rows} onChange={reload} />
        </>
      )}
    </section>
  );
}

function Select({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange: (e: { target: { value: string } }) => void;
  children: React.ReactNode;
}) {
  return (
    <label>
      <span className="label">{label}</span>
      <select className="field" value={value} onChange={onChange}>
        <option value="">All</option>
        {children}
      </select>
    </label>
  );
}

interface Coverage {
  months: string[];
  accounts: {
    name: string;
    kind: string;
    months: Record<string, { status: "full" | "partial" | "missing"; verified: boolean }>;
  }[];
}
const STATES = {
  verified: { icon: Check, text: "Complete and verified", tone: "text-ok" },
  full: { icon: TriangleAlert, text: "Complete, not verified", tone: "text-warn" },
  partial: { icon: CircleDashed, text: "Part of the month", tone: "text-warn" },
  missing: { icon: Minus, text: "Statement missing", tone: "text-soft" },
};

export function AccountsPage() {
  const { open } = useApp();
  const { data, error } = useApi<Coverage>("accounts");
  if (!data) return <Loading error={error} />;
  return (
    <section className="panel">
      <h2>Coverage by month</h2>
      <ul className="mt-3 mb-5 flex flex-wrap gap-x-6 gap-y-2 text-sm">
        {Object.values(STATES).map(({ icon: Icon, text, tone }) => (
          <li key={text} className="flex items-center gap-1.5">
            <Icon size={16} aria-hidden="true" className={tone} />
            {text}
          </li>
        ))}
      </ul>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Coverage by month">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr>
              <th scope="col" className="sticky left-0 bg-card py-2 pr-4 text-left font-medium">
                Account
              </th>
              {data.months.map((m) => (
                <th key={m} scope="col" className="px-1 py-2 font-medium whitespace-nowrap">
                  {monthName(m, false)}
                  <span className="block text-xs font-normal text-soft">{m.slice(0, 4)}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.accounts.map((a) => (
              <tr key={a.name} className="border-t border-line">
                <th
                  scope="row"
                  className="sticky left-0 max-w-36 bg-card py-2 pr-4 text-left font-medium"
                >
                  {a.name}
                </th>
                {data.months.map((m) => {
                  const cell = a.months[m]!;
                  const key = cell.status === "full" && cell.verified ? "verified" : cell.status;
                  const { icon: Icon, text, tone } = STATES[key];
                  return (
                    <td key={m} className="p-0.5 text-center">
                      <button
                        type="button"
                        title={text}
                        aria-haspopup="dialog"
                        className="inline-flex size-9 items-center justify-center rounded-lg hover:bg-sunk"
                        onClick={() =>
                          open(`${a.name}, ${monthName(m)}`, { account: a.name, month: m })
                        }
                      >
                        <Icon size={18} aria-hidden="true" className={tone} />
                        <span className="sr-only">{text}, show transactions</span>
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const PHRASE = "DELETE ALL DATA";

export function SettingsPage() {
  const { refresh } = useApp();
  const rules = useApi<{ pattern: string; category: string }[]>("rules");
  const [text, setText] = useState("");
  const [error, setError] = useState("");

  async function wipe(event: FormEvent) {
    event.preventDefault();
    try {
      await post("data/delete", { confirm: text });
      refresh();
      location.hash = "#/";
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="space-y-5">
      <section className="panel">
        <h2>Your category rules</h2>
        <p className="mt-1 text-sm text-soft">
          Added when you label a name, or change a category for all similar transactions. Deleting a
          rule affects future imports only.
        </p>
        {rules.data?.length === 0 && <p className="mt-4 text-sm">No rules of your own yet.</p>}
        <ul className="mt-3">
          {rules.data?.map((r) => (
            <li
              key={r.pattern}
              className="flex items-center justify-between gap-4 border-t border-line py-2"
            >
              <span className="min-w-0 break-words">
                {r.pattern} is {r.category}
              </span>
              <button
                type="button"
                className="btn"
                aria-label={`Delete the rule for ${r.pattern}`}
                onClick={() =>
                  post("rules/delete", { pattern: r.pattern }).then(rules.reload, (e: Error) =>
                    setError(e.message),
                  )
                }
              >
                Delete
              </button>
            </li>
          ))}
        </ul>
      </section>
      <Backup />
      <Restore />
      <ResetMonth />
      <section className="panel">
        <h2>Delete all data</h2>
        <p className="mt-1 text-sm text-soft">
          Removes every account, statement, transaction, note and rule from this computer. This
          cannot be undone. Your original statement files are not touched.
        </p>
        <form onSubmit={wipe} className="mt-4 flex flex-wrap items-end gap-3">
          <label className="w-full sm:w-64">
            <span className="label">Type {PHRASE}</span>
            <input
              className="field"
              autoComplete="off"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </label>
          <button type="submit" className="btn" disabled={text !== PHRASE}>
            Delete all data
          </button>
        </form>
        {error && (
          <p role="alert" className="mt-3 text-sm text-warn">
            {error}
          </p>
        )}
      </section>
    </div>
  );
}

function ResetMonth() {
  const { meta } = useApp();
  const [month, setMonth] = useState("");
  const [done, setDone] = useState<{ month: string; plan: MonthReset }>();
  return (
    <section className="panel" aria-labelledby="reset-h">
      <h2 id="reset-h">Reset a month</h2>
      <p className="mt-1 max-w-2xl text-sm text-soft">
        Deletes one month's transactions from every account, so you can import it again. Your category
        rules and other months stay.
      </p>
      <label className="mt-4 block w-full sm:w-64">
        <span className="label">Month to reset</span>
        <select
          className="field"
          value={month}
          onChange={(e) => {
            setMonth(e.target.value);
            setDone(undefined);
          }}
        >
          <option value="">Choose a month</option>
          {[...meta.months].reverse().map((m) => (
            <option key={m} value={m}>
              {monthName(m)}
            </option>
          ))}
        </select>
      </label>
      {month && (
        <ResetPlan
          key={month}
          month={month}
          onDone={(plan) => {
            setDone({ month, plan });
            setMonth("");
          }}
        />
      )}
      <div role="status">
        {done && (
          <div className="mt-4 rounded-lg bg-sunk p-4 text-sm">
            <p className="font-semibold">
              {monthName(done.month)} is reset. {done.plan.transactions} transactions were deleted.
            </p>
            <p className="mt-2">
              To bring it back,{" "}
              <a href="#/import" className="link">
                import these statements
              </a>{" "}
              again:
            </p>
            <StatementList plan={done.plan} />
          </div>
        )}
      </div>
    </section>
  );
}

const StatementList = ({ plan }: { plan: MonthReset }) => (
  <ul className="mt-2 space-y-1">
    {plan.statements.map((s, i) => (
      <li key={i} className="flex flex-wrap gap-x-2">
        <AccountName name={s.account} /> {periodName(s.start, s.end)}
      </li>
    ))}
  </ul>
);

function ResetPlan({ month, onDone }: { month: string; onDone: (plan: MonthReset) => void }) {
  const { refresh } = useApp();
  const path = `months/${month}/reset`;
  const { data: plan, error } = useApi<MonthReset>(path);
  const [sure, setSure] = useState(false);
  const [problem, setProblem] = useState("");
  if (!plan) return <Loading error={error} />;
  if (plan.statements.length === 0)
    return <p className="mt-4 text-sm">There is nothing saved for {monthName(month)}.</p>;

  async function reset() {
    try {
      onDone(await post<MonthReset>(path, {}));
      refresh();
    } catch (e) {
      setProblem((e as Error).message);
    }
  }

  return (
    <div className="mt-4 rounded-lg bg-sunk p-4 text-sm">
      <p className="font-semibold">
        {plan.transactions} {plan.transactions === 1 ? "transaction" : "transactions"} will be deleted.
      </p>
      {plan.by_hand > 0 && (
        <p className="mt-1">
          {plan.by_hand} of them {plan.by_hand === 1 ? "has" : "have"} a note, a split or a category you
          set by hand. Importing again does not bring those back.
        </p>
      )}
      {plan.emptied.length > 0 && (
        <p className="mt-1">
          Nothing else is saved for {plan.emptied.join(" and ")}, so{" "}
          {plan.emptied.length === 1 ? "that account goes" : "those accounts go"} too.
        </p>
      )}
      <p className="mt-3">
        These statements include {monthName(month)}. Import their files again to bring it back. Until
        then, their other days stay but show as not verified.
      </p>
      <StatementList plan={plan} />
      <p className="mt-3">
        <button
          type="button"
          className="link"
          onClick={() => document.getElementById(PASSWORD_FIELD)?.focus()}
        >
          Make a backup first
        </button>{" "}
        to be able to go back.
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        {sure ? (
          <>
            <button type="button" autoFocus className="btn" onClick={() => setSure(false)}>
              Keep it
            </button>
            <button type="button" className="btn border-warn text-warn" onClick={reset}>
              Yes, delete {monthName(month)}
            </button>
          </>
        ) : (
          <button type="button" className="btn" onClick={() => setSure(true)}>
            Reset {monthName(month)}
          </button>
        )}
      </div>
      {problem && (
        <p role="alert" className="mt-3 font-medium text-warn">
          {problem}
        </p>
      )}
    </div>
  );
}
