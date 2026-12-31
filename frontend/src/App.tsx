import {
  ArrowUpDown,
  ChartColumn,
  CreditCard,
  Eye,
  EyeOff,
  LayoutDashboard,
  List,
  ListChecks,
  LockKeyhole,
  Moon,
  Percent,
  Repeat,
  Settings,
  Sun,
  Tags,
  Upload,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { queryString, useApi, type Found, type Meta, type Query } from "./api";
import { biggestFirst, monthName } from "./money";
import {
  ChangesPage,
  ChecksPage,
  FeesPage,
  FlowPage,
  OverviewPage,
  RecurringPage,
  SpendingPage,
} from "./pages/Analysis";
import { ImportPage } from "./pages/Import";
import { LabelPage } from "./pages/Label";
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

type PageEntry = [path: string, name: string, page: () => ReactNode, icon: LucideIcon];
const GROUPS: [string, PageEntry[]][] = [
  ["", [["", "Overview", OverviewPage, LayoutDashboard]]],
  [
    "Analysis",
    [
      ["changes", "What changed", ChangesPage, ArrowUpDown],
      ["spending", "Spending", SpendingPage, ChartColumn],
      ["flow", "Money flow", FlowPage, Workflow],
      ["recurring", "Recurring", RecurringPage, Repeat],
      ["fees", "Fees", FeesPage, Percent],
      ["label", "Label payments", LabelPage, Tags],
      ["checks", "Check these", ChecksPage, ListChecks],
    ],
  ],
  [
    "Records",
    [
      ["transactions", "Transactions", TransactionsPage, List],
      ["accounts", "Accounts", AccountsPage, CreditCard],
      ["import", "Import", ImportPage, Upload],
      ["settings", "Settings", SettingsPage, Settings],
    ],
  ],
];
const PAGES = GROUPS.flatMap(([, pages]) => pages);
const LAST_MONTH: Compare = { account: "", current: "", previous: "" };
const BY_MONTH = new Set(["", "changes", "spending", "flow"]);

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
  const [only, setOnly] = useState("");
  const own = meta.accounts.find((a) => a.name === only);
  const account = own?.name ?? "";
  const complete = own?.complete_months ?? meta.complete_months;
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
  const page = PAGES.find(([path]) => path === route) ?? PAGES[0]!;
  const [path, name, Page] = page;
  const filter = BY_MONTH.has(path) ? account : "";
  // Every figure opens only the transactions it was made from.
  const open = useCallback(
    (title: string, query: Query) =>
      setDrill(
        filter && !query.account
          ? { title: `${title}, ${filter}`, query: { ...query, account: filter } }
          : { title, query },
      ),
    [filter],
  );
  const setMonth = useCallback((value: string) => {
    setChosen(value);
    setCompare((c) => (c.account ? c : LAST_MONTH));
  }, []);
  const state = useMemo<AppState>(
    () => ({
      meta,
      month,
      setMonth,
      account,
      complete,
      compare,
      setCompare,
      hidden,
      open,
      refresh,
    }),
    [meta, month, setMonth, account, complete, compare, hidden, open, refresh],
  );
  const empty = meta.months.length === 0;
  useEffect(() => {
    document.title = `${name} - Monthly Spend Report`;
    document
      .querySelector("nav [aria-current=page]")
      ?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [name]);

  // Pages with their own working state are not remounted when data changes.
  const key = ["import", "transactions", "checks", "label", "settings"].includes(path) ? path : `${path}-${version}`;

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
      <div className="min-h-dvh lg:grid lg:grid-cols-[14.5rem_minmax(0,1fr)]">
        <div className="border-b border-line bg-card lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col lg:overflow-y-auto lg:border-r lg:border-b-0">
          <a href="#/" className="flex items-center gap-2.5 px-4 pt-4 lg:px-5 lg:pt-6">
            <img src="/icon.svg" alt="" className="size-8" />
            <span className="text-lg leading-tight font-bold tracking-tight">Monthly Spend Report</span>
          </a>
          <nav
            aria-label="Pages"
            className="flex gap-1 overflow-x-auto px-3 py-3 lg:mt-3 lg:flex-col lg:gap-5"
          >
            {GROUPS.map(([group, pages]) => (
              <div key={group} className="shrink-0">
                {group && (
                  <p className="mb-1.5 hidden px-3 text-xs font-medium text-soft lg:block">
                    {group}
                  </p>
                )}
                <ul className="flex gap-1 lg:flex-col lg:gap-0.5">
                  {pages.map(([to, label, , Icon]) => (
                    <li key={to}>
                      <a
                        href={`#/${to}`}
                        aria-current={to === path ? "page" : undefined}
                        className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium whitespace-nowrap text-soft hover:bg-sunk hover:text-ink aria-[current=page]:bg-tint aria-[current=page]:font-semibold aria-[current=page]:text-accent"
                      >
                        <Icon size={18} aria-hidden="true" className="shrink-0" />
                        {label}
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
          <p className="mt-auto hidden items-start gap-2 px-6 py-5 text-xs text-soft lg:flex">
            <LockKeyhole size={14} aria-hidden="true" className="mt-0.5 shrink-0" />
            {meta.demo ? "Kept in memory only" : "Encrypted, and only on this Mac"}
          </p>
        </div>
        <div className="min-w-0">
          {meta.demo && (
            <p className="bg-tint px-4 py-1.5 text-center text-sm">
              Sample data: every name and number here is fictional. Changes are not kept.
            </p>
          )}
          <header className="border-b border-line bg-card">
            <div className="mx-auto flex max-w-[86rem] flex-wrap items-center gap-x-4 gap-y-3 px-4 py-3 sm:px-6 lg:min-h-17">
              <h1 className="mr-auto">{name}</h1>
              {BY_MONTH.has(path) && !empty && !(path === "changes" && compare.account) && (
                <div className="flex gap-2 max-sm:order-last max-sm:w-full">
                  {meta.accounts.length > 1 && (
                    <label className="min-w-0 max-sm:flex-1">
                      <span className="sr-only">Account</span>
                      <select
                        className="field truncate font-medium sm:w-auto sm:max-w-52"
                        value={account}
                        onChange={(e) => {
                          setOnly(e.target.value);
                          setChosen(month); // only the account changes, not the month on screen
                          setCompare(LAST_MONTH);
                        }}
                      >
                        <option value="">All accounts</option>
                        {meta.accounts.map((a) => (
                          <option key={a.name} value={a.name}>
                            {a.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <label className="max-sm:flex-1">
                    <span className="sr-only">Month</span>
                    <select
                      className="field font-medium sm:w-auto"
                      value={month}
                      onChange={(e) => setMonth(e.target.value)}
                    >
                      {[...meta.months].reverse().map((m) => (
                        <option key={m} value={m}>
                          {monthName(m)}
                          {complete.includes(m) ? "" : " (partial)"}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              )}
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  className="btn px-2.5 sm:px-3.5"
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
                  <span className="sr-only sm:not-sr-only">Hide amounts</span>
                </button>
                <ThemeButton />
                {path !== "import" && !empty && (
                  <a href="#/import" className="btn btn-main hidden sm:inline-flex">
                    <Upload size={16} aria-hidden="true" />
                    Import statements
                  </a>
                )}
              </div>
            </div>
          </header>
          <main
            id="main"
            tabIndex={-1}
            className="mx-auto max-w-[86rem] px-4 pt-5 pb-16 outline-none sm:px-6"
          >
            {empty && !["import", "settings"].includes(path) ? <FirstRun /> : <Page key={key} />}
          </main>
        </div>
      </div>
      {drill && (
        // The browser says "closed" a moment late. With its own key, an old dialog cannot close a new one.
        <DrillDialog key={queryString(drill.query)} {...drill} onClose={() => setDrill(null)} />
      )}
    </AppContext>
  );
}

function FirstRun() {
  return (
    <section className="panel py-12 sm:px-10">
      <h2 className="text-2xl">See what changed, and why</h2>
      <p className="mt-3 max-w-xl text-soft">
        Import statements from your bank accounts and cards. With two complete months, Monthly Spend Report
        shows what made your spending go up or down.
      </p>
      <div className="mt-6 flex flex-wrap gap-2">
        <a href="#/import" className="btn btn-main">
          Import statements
        </a>
        <a href="#/settings" className="btn">
          Restore a backup
        </a>
      </div>
      <p className="mt-6 max-w-xl text-sm text-soft">
        Everything stays on this computer, in an encrypted database. Your files are read once and
        not kept. To look around first, choose Sample, then Open Sample Data in the Mac app's menu bar,
        or run <code className="whitespace-nowrap">spendreport --demo</code> in a terminal.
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
          <TransactionList rows={biggestFirst(data.rows, (t) => t.amount)} onChange={reload} />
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
