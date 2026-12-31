import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  CreditCard,
  Landmark,
  X,
} from "lucide-react";
import { createContext, useContext, useEffect, useRef, type ReactNode } from "react";
import type { Meta, Query } from "./api";
import { format } from "./money";

/** Empty strings mean the default: all accounts, by month, against the one before. */
export interface Compare {
  account: string;
  current: string;
  previous: string;
}
export interface AppState {
  meta: Meta;
  month: string;
  setMonth: (month: string) => void;
  /** One account's name, or "" for all of them together. */
  account: string;
  /** Months that the chosen accounts cover from the first day to the last. */
  complete: string[];
  compare: Compare;
  setCompare: (value: Compare) => void;
  hidden: boolean;
  open: (title: string, query: Query) => void;
  refresh: () => void;
}
export const AppContext = createContext<AppState | null>(null);
export function useApp(): AppState {
  const value = useContext(AppContext);
  if (!value) throw new Error("AppContext is missing");
  return value;
}

export function Amount({
  value,
  signed,
  currency,
}: {
  value: string;
  signed?: boolean;
  currency?: string;
}) {
  const { hidden } = useApp();
  if (hidden)
    return (
      <span className="num">
        <span aria-hidden="true">₹••••</span>
        <span className="sr-only">amount hidden</span>
      </span>
    );
  return <span className="num whitespace-nowrap">{format(value, { signed, currency })}</span>;
}

/** A number that opens the transactions behind it. */
export function Drill({
  value,
  title,
  query,
  signed,
  className = "",
}: {
  value: string;
  title: string;
  query: Query;
  signed?: boolean;
  className?: string;
}) {
  const { open } = useApp();
  return (
    <button
      type="button"
      className={`link text-left ${className}`}
      onClick={() => open(title, query)}
      aria-haspopup="dialog"
    >
      <Amount value={value} signed={signed} />
      <span className="sr-only">, show transactions for {title}</span>
    </button>
  );
}

/** A card or bank account, with an icon for which of the two it is. */
export function AccountName({ name }: { name: string }) {
  const { meta } = useApp();
  const card = meta.accounts.find((a) => a.name === name)?.kind === "card";
  const Icon = card ? CreditCard : Landmark;
  return (
    <span className="inline-flex max-w-full items-center gap-1.5 align-bottom">
      <Icon size={16} aria-hidden="true" className="shrink-0" />
      <span className="min-w-0 break-words">{name}</span>
    </span>
  );
}

export function Direction({ up }: { up: boolean }) {
  const Icon = up ? ArrowUp : ArrowDown;
  return (
    <>
      <Icon size={16} aria-hidden="true" className={up ? "text-more" : "text-less"} />
      <span className="sr-only">{up ? "up" : "down"}</span>
    </>
  );
}

export function Status({ ok, children }: { ok: boolean; children: ReactNode }) {
  const Icon = ok ? CheckCircle2 : AlertTriangle;
  return (
    <span
      className={`inline-flex items-center gap-1.5 text-sm font-medium ${ok ? "text-ok" : "text-warn"}`}
    >
      <Icon size={16} aria-hidden="true" className="shrink-0" />
      <span>{children}</span>
    </span>
  );
}

export function Notice({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex gap-3 rounded-lg bg-warn-bg p-4 text-sm">
      <AlertTriangle size={18} aria-hidden="true" className="mt-0.5 shrink-0 text-warn" />
      <div className="min-w-0">
        <p className="font-semibold">{title}</p>
        {children && <div className="mt-1 text-soft">{children}</div>}
      </div>
    </div>
  );
}

export function Loading({ error }: { error?: string }) {
  if (error) return <Notice title="This did not load">{error}</Notice>;
  return (
    <p role="status" className="py-10 text-soft">
      Loading…
    </p>
  );
}

export function Dialog({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onClose={(e) => e.target === ref.current && onClose()}
      onClick={(e) => e.target === ref.current && onClose()}
      className="m-0 ml-auto h-dvh max-h-none w-full max-w-2xl bg-card text-ink"
    >
      <div className="flex min-h-full flex-col p-5 sm:p-6">
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 className="text-xl">{title}</h2>
          <button type="button" className="btn px-2.5" onClick={onClose} aria-label="Close">
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}

export function Choice<T extends string>({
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
    <fieldset className="mr-3 mb-4 inline-flex max-w-full flex-wrap gap-1 rounded-lg bg-sunk p-1 text-sm">
      <legend className="sr-only">{label}</legend>
      {options.map(([key, text]) => (
        <label
          key={key}
          className="flex min-h-8 cursor-pointer items-center rounded-md border border-transparent px-3 text-soft hover:text-ink has-checked:border-line has-checked:bg-card has-checked:font-semibold has-checked:text-ink has-focus-visible:outline-2 has-focus-visible:outline-accent"
        >
          <input
            type="radio"
            name={label}
            checked={value === key}
            onChange={() => onChange(key)}
            className="sr-only"
          />
          {text}
        </label>
      ))}
    </fieldset>
  );
}
