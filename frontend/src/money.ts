// Money is a string from the API and whole paise (BigInt) here. Never a float.

export function toPaise(text: string): bigint {
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(text.trim());
  if (!match) throw new Error("not an amount");
  const paise = BigInt(match[2]!) * 100n + BigInt((match[3] ?? "").padEnd(2, "0"));
  return match[1] ? -paise : paise;
}

export function fromPaise(paise: bigint): string {
  const abs = paise < 0n ? -paise : paise;
  return `${paise < 0n ? "-" : ""}${abs / 100n}.${String(abs % 100n).padStart(2, "0")}`;
}

/** Indian grouping: 123456.78 becomes ₹1,23,456.78. */
export function format(text: string, { signed = false, currency = "INR" } = {}): string {
  const paise = toPaise(text);
  const [whole, fraction] = fromPaise(paise < 0n ? -paise : paise).split(".") as [string, string];
  const inr = currency === "INR";
  const grouped = inr
    ? whole.replace(/(\d)(?=(\d\d)+\d$)/g, "$1,")
    : whole.replace(/(\d)(?=(\d{3})+$)/g, "$1,");
  const sign = paise < 0n ? "−" : signed && paise > 0n ? "+" : "";
  return `${sign}${inr ? "₹" : `${currency} `}${grouped}.${fraction}`;
}

const MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");

export function monthName(month: string, year = true): string {
  const name = MONTHS[Number(month.slice(5, 7)) - 1] ?? month;
  return year ? `${name} ${month.slice(0, 4)}` : name;
}

export function dayName(iso: string, year = true): string {
  return `${Number(iso.slice(8, 10))} ${monthName(iso, year)}`;
}

export function periodName(start: string, end: string): string {
  return `${dayName(start, start.slice(0, 4) !== end.slice(0, 4))} to ${dayName(end)}`;
}

/** Whole percent of a total, or null when a share makes no sense (refunds, empty totals). */
export function share(part: bigint, total: bigint): number | null {
  return part > 0n && total >= part ? Number((part * 200n + total) / (total * 2n)) : null;
}

/** A file name as it may be shown: banks put the account or card number in it. */
export const fileTitle = (name: string) =>
  name
    .replace(/(?:[\dXx*•]{4}[ -]){2,}[\dXx*•]{1,4}|[Xx*•]{2,}[ _-]?\d+|\d{5,}/g, "…")
    .replace(/(?<!\d)(?!(?:19|20)\d\d)\d{4}(?!\d)/g, "…");

/** A copy with the largest amounts first, whichever way the money went. */
export function biggestFirst<T>(items: T[], amount: (item: T) => string): T[] {
  const size = (item: T) => {
    const paise = toPaise(amount(item));
    return paise < 0n ? -paise : paise;
  };
  return [...items].sort((a, b) => Number(size(b) - size(a)));
}
