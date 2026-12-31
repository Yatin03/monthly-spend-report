import { useCallback, useEffect, useState } from "react";

export interface Txn {
  id: number;
  date: string;
  account: string;
  description: string;
  amount: string;
  currency: string;
  category: string;
  merchant: string;
  kind: string;
  note: string;
  splits: { category: string; amount: string }[];
}
export interface AccountInfo {
  name: string;
  kind: "bank" | "card";
  complete_months: string[];
}
export interface StatementInfo {
  id: number;
  account: string;
  start: string;
  end: string;
  verified: boolean;
}
export interface Meta {
  demo: boolean;
  months: string[];
  complete_months: string[];
  categories: string[];
  accounts: AccountInfo[];
  statements: StatementInfo[];
}
export interface Due {
  account: string;
  since: string;
  total_due: string;
  remaining: string;
  due_date: string | null;
  verified: boolean;
  gap: string | null;
}
export interface Overview {
  previous: { month: string; income: string; spending: string } | null;
  income: string;
  spending: string;
  people: string;
  fees: string;
  net: string;
  other_credits: string;
  foreign: Record<string, string>;
  complete: boolean;
  missing_accounts: string[];
  dues: Due[];
}
export interface ChangeStep {
  category: string;
  delta: string;
  merchants: { merchant: string; delta: string }[];
}
export type Changes =
  | { available: false; previous: string; missing: Record<string, string[]> }
  | {
      available: true;
      from_total: string;
      to_total: string;
      difference: string;
      steps: ChangeStep[];
    };
/** Payments with one name and no category, or a single payment without a name. */
export interface Unlabelled {
  name: string;
  named: boolean;
  amount: string;
  ids: number[];
  accounts: string[];
  last: string;
  description: string;
}
export interface BackupContents {
  transactions: number;
  accounts: number;
  start: string;
  end: string;
}
export interface MonthReset {
  transactions: number;
  by_hand: number;
  statements: { account: string; start: string; end: string }[];
  emptied: string[];
}
export interface Labelled {
  ids: number[];
  category: string;
  replaced: Record<string, string>;
}
export interface Item {
  name: string;
  amount: string;
}
export interface Charge {
  name: string;
  month: string;
  year: string;
  ids: number[];
  account: string;
  was: string | null;
  was_until: string;
}
export interface ChargeGroup {
  month: string;
  year: string;
  ids: number[];
  items: Charge[];
}
export interface Charges {
  first_month: string;
  subscriptions: ChargeGroup;
  unlabelled: ChargeGroup;
  fees: ChargeGroup;
  hidden: ChargeGroup;
}
export interface Flow {
  source: string;
  target: string;
  amount: string;
  query: Query | null;
}
export type FlowView = "in_out" | "accounts" | "merchants";
export type Flows = Record<FlowView | "accounts_refunded" | "merchants_refunded", Flow[]>;
export interface Found {
  total: string;
  accounts: Item[];
  rows: Txn[];
}
export type Query = Record<string, string>;

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/${path}`, init);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = typeof body.detail === "string" ? body.detail : "Check the details you entered.";
    throw new Error(detail);
  }
  return response.json();
}

export function post<T>(path: string, body: unknown): Promise<T> {
  const form = body instanceof FormData;
  return api<T>(path, {
    method: "POST",
    headers: { "x-spend-report": "1", ...(form ? {} : { "content-type": "application/json" }) },
    body: form ? body : JSON.stringify(body),
  });
}

/** With `keep`, the last answer stays on screen until the next one is ready. */
export function useApi<T>(path: string, keep = false) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>({ path });
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let live = true;
    api<T>(path).then(
      (data) => live && setState({ path, data }),
      (e: Error) => live && setState({ path, error: e.message }),
    );
    return () => {
      live = false;
    };
  }, [path, version]);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  const current = state.path === path ? state : undefined;
  return { data: (keep ? state : current)?.data, error: current?.error, reload };
}

export const queryString = (q: Query) => new URLSearchParams(q).toString();
