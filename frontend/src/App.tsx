import { Eye, EyeOff, Moon, Sun } from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { queryString, useApi, type Found, type Meta, type Query } from "./api";
import { monthName } from "./money";
import {
  ChangesPage,
  ChecksPage,
  FeesPage,
  OverviewPage,
  RecurringPage,
  SpendingPage,
} from "./pages/Analysis";
import { ImportPage } from "./pages/Import";
import { AccountsPage, SettingsPage, TransactionsPage } from "./pages/Records";
import { TransactionList } from "./Transactions";
import {
  AccountName,
  Amount,
  AppContext,
  Dialog,
  Drill,
  Loading,
  type AppState,
  type Compare,
} from "./ui";

const PAGES: [string, string, () => ReactNode][] = [
  ["", "Overview", OverviewPage],
  ["changes", "What changed", ChangesPage],
  ["spending", "Spending", SpendingPage],
  ["recurring", "Recurring", RecurringPage],
  ["fees", "Fees", FeesPage],
  ["checks", "Check these", ChecksPage],
  ["transactions", "Transactions", TransactionsPage],
  ["accounts", "Accounts", AccountsPage],
  ["import", "Import", ImportPage],
  ["settings", "Settings", SettingsPage],
];
const LAST_MONTH: Compare = { account: "", current: "", previous: "" };
const BY_MONTH = new Set(["", "changes", "spending"]);

function useRoute() {
  const read = () => location.hash.replace(/^#\//, "");
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const onChange = () => {
      setRoute(read());
      scrollTo(0, 0);
    };
    addEventListener("hashchange", onChange);
    return () => removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

export function App() {
  const { data: fresh, error, reload } = useApi<Meta>("meta");
  const [meta, setMeta] = useState<Meta>();
  if (fresh && fresh !== meta) setMeta(fresh);
  if (!meta)
    return (
      <main className="mx-auto max-w-5xl p-6">
        <Loading error={error} />
      </main>
    );
  return <Shell meta={meta} reload={reload} />;
}

function Shell({ meta, reload }: { meta: Meta; reload: () => void }) {
  const route = useRoute();
  const [chosen, setChosen] = useState("");
  const [picked, setCompare] = useState(LAST_MONTH);
  const compare =
    !picked.account || meta.accounts.some((a) => a.name === picked.account) ? picked : LAST_MONTH;
  const [hidden, setHidden] = useState(() => localStorage.getItem("hidden") === "1");
  const [drill, setDrill] = useState<{ title: string; query: Query } | null>(null);
  const [version, setVersion] = useState(0);
  const month = meta.months.includes(chosen)
    ? chosen
    : (meta.complete_months.at(-1) ?? meta.months.at(-1) ?? "");
  const refresh = useCallback(() => {
    reload();
    setVersion((v) => v + 1);
  }, [reload]);
  const open = useCallback((title: string, query: Query) => setDrill({ title, query }), []);
  const state = useMemo<AppState>(
    () => ({ meta, month, compare, setCompare, hidden, open, refresh }),
    [meta, month, compare, hidden, open, refresh],
  );
  const page = PAGES.find(([path]) => path === route) ?? PAGES[0]!;
  const [path, name, Page] = page;
  const empty = meta.months.length === 0;
  useEffect(() => {
    document.title = `${name} - BillDiff`;
    document
      .querySelector("nav [aria-current=page]")
      ?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [name]);

  // Pages with their own working state are not remounted when data changes.
  const key = ["import", "transactions", "checks"].includes(path) ? path : `${path}-${version}`;

  return (
    <AppContext value={state}>
      <a
        href="#main"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("main")?.focus();
        }}
        className="btn sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-10"
      >
        Skip to content
      </a>
      {meta.demo && (
        <p className="border-b border-line bg-card px-4 py-2 text-center text-sm text-soft">
          Demo: every name and number here is fictional. Changes are lost when you stop it.
        </p>
      )}
      <div className="mx-auto max-w-6xl px-4 pb-16 sm:px-6 lg:grid lg:grid-cols-[11rem_minmax(0,1fr)] lg:gap-8">
        <header className="pt-5 lg:sticky lg:top-0 lg:h-dvh lg:pt-8">
          <a href="#/" className="text-xl font-bold tracking-tight">
            BillDiff
          </a>
          <nav aria-label="Pages" className="-mx-4 mt-3 overflow-x-auto px-4 lg:mx-0 lg:mt-6 lg:px-0">
            <ul className="flex gap-1 pb-1 lg:flex-col">
              {PAGES.map(([to, label]) => (
                <li key={to}>
                  <a
                    href={`#/${to}`}
                    aria-current={to === path ? "page" : undefined}
                    className="block rounded-lg px-3 py-2 text-sm font-medium whitespace-nowrap text-soft hover:bg-card hover:text-ink aria-[current=page]:bg-card aria-[current=page]:font-semibold aria-[current=page]:text-ink"
                  >
                    {label}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        </header>
        <main id="main" tabIndex={-1} className="min-w-0 pt-4 outline-none lg:pt-8">
          <div className="mb-4 flex min-h-10 flex-wrap items-center gap-2">
            {BY_MONTH.has(path) && !empty && !(path === "changes" && compare.account) && (
              <label className="flex items-center gap-2">
                <span className="text-sm text-soft">Month</span>
                <select
                  className="field w-auto"
                  value={month}
                  onChange={(e) => {
                    setChosen(e.target.value);
                    setCompare({ ...compare, previous: compare.account && compare.previous });
                  }}
                >
                  {[...meta.months].reverse().map((m) => (
                    <option key={m} value={m}>
                      {monthName(m)}
                      {meta.complete_months.includes(m) ? "" : " (partial)"}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <div className="ml-auto flex gap-2">
              <button
                type="button"
                className="btn"
                aria-pressed={hidden}
                onClick={() => {
                  localStorage.setItem("hidden", hidden ? "0" : "1");
                  setHidden(!hidden);
                }}
              >
                {hidden ? (
                  <Eye size={16} aria-hidden="true" />
                ) : (
                  <EyeOff size={16} aria-hidden="true" />
                )}
                Hide amounts
              </button>
              <ThemeButton />
            </div>
          </div>
          {empty && !["import", "settings"].includes(path) ? <FirstRun /> : <Page key={key} />}
        </main>
      </div>
      {drill && <DrillDialog {...drill} onClose={() => setDrill(null)} />}
    </AppContext>
  );
}

function FirstRun() {
  return (
    <section className="panel py-12 sm:px-10">
      <h1 className="text-3xl">See what changed, and why</h1>
      <p className="mt-3 max-w-xl text-soft">
        Import statements from your bank accounts and cards. With two complete months, BillDiff
        shows what made your spending go up or down.
      </p>
      <a href="#/import" className="btn btn-main mt-6">
        Import statements
      </a>
      <p className="mt-6 max-w-xl text-sm text-soft">
        Everything stays on this computer, in an encrypted database. Your files are read once and
        not kept. To look around first, run <code className="whitespace-nowrap">billdiff --demo</code>.
      </p>
    </section>
  );
}

function DrillDialog({
  title,
  query,
  onClose,
}: {
  title: string;
  query: Query;
  onClose: () => void;
}) {
  const { data, error, reload } = useApi<Found>(`transactions?${queryString(query)}`);
  return (
    <Dialog title={title} onClose={onClose}>
      {!data ? (
        <Loading error={error} />
      ) : (
        <>
          <p className="mb-3 text-sm text-soft">
            {data.rows.length} {data.rows.length === 1 ? "transaction" : "transactions"},{" "}
            {query.spend ? "spending" : "adding up to"} <Amount value={data.total} />
            {query.spend && " after refunds"}
          </p>
          {query.spend && data.accounts.length > 1 && (
            <section className="mb-4 rounded-lg bg-sunk p-4 text-sm" aria-labelledby="paid-h">
              <h3 id="paid-h" className="font-semibold">
                Paid with
              </h3>
              <ul className="mt-2 space-y-2">
                {data.accounts.map((a) => (
                  <li key={a.name} className="flex items-center justify-between gap-4">
                    <AccountName name={a.name} />
                    <Drill
                      value={a.amount}
                      title={`${title}, ${a.name}`}
                      query={{ ...query, account: a.name }}
                    />
                  </li>
                ))}
              </ul>
            </section>
          )}
          <TransactionList rows={data.rows} onChange={reload} />
        </>
      )}
    </Dialog>
  );
}

function ThemeButton() {
  const [dark, setDark] = useState(
    () =>
      (document.documentElement.dataset.theme ??
        (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark",
  );
  return (
    <button
      type="button"
      className="btn px-2.5"
      aria-label={dark ? "Use light theme" : "Use dark theme"}
      onClick={() => {
        const next = dark ? "light" : "dark";
        document.documentElement.dataset.theme = next;
        localStorage.setItem("theme", next);
        setDark(!dark);
      }}
    >
      {dark ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
    </button>
  );
}
