/**
 * Decimal-safe money in the browser, for display and live previews only.
 * The server (backend/app/money.py) computes and stores the authoritative amounts;
 * this mirrors its rules exactly using BigInt, never binary floats:
 * unit prices up to 4 decimal places, line totals rounded half-up to the cent.
 */

const PRICE_PLACES = 4;
const MINOR_UNITS: Record<string, number> = { USD: 2 };

const grouping = new Intl.NumberFormat("en-GB");

export const priceInputPattern = /^\d{1,7}(\.\d{1,4})?$/;
export const chargeInputPattern = /^\d{1,8}(\.\d{1,2})?$/;

/** "12.3456" -> BigInt(123456) (scaled by 10^places). Returns null for anything that is not a plain decimal. */
export function toScaled(value: string, places: number): bigint | null {
  const v = value.trim();
  const match = /^(\d+)(?:\.(\d+))?$/.exec(v);
  if (!match || (match[2]?.length ?? 0) > places) return null;
  return BigInt(match[1] + (match[2] ?? "").padEnd(places, "0"));
}

function fromScaled(value: bigint, places: number): string {
  const negative = value < BigInt(0);
  const abs = negative ? -value : value;
  const s = abs.toString().padStart(places + 1, "0");
  const whole = s.slice(0, s.length - places);
  const frac = s.slice(s.length - places);
  return `${negative ? "-" : ""}${whole}${places ? `.${frac}` : ""}`;
}

/** quantity x unit price, rounded half-up to the currency's minor unit. Returns the amount in minor units. */
export function lineTotalMinor(quantity: number, unitPrice: string, currency = "USD"): bigint | null {
  const price = toScaled(unitPrice, PRICE_PLACES);
  if (price === null || !Number.isInteger(quantity) || quantity < 1) return null;
  const minor = MINOR_UNITS[currency] ?? 2;
  const divisor = BigInt(10) ** BigInt(PRICE_PLACES - minor);
  const raw = BigInt(quantity) * price;
  return (raw + divisor / BigInt(2)) / divisor;
}

/** The advance of a percentage payment split, in minor units: total x percent / 100 rounded half-up, as the server
 *  computes it (backend/app/payment_terms.py). The balance is always total - advance. */
export function advanceMinor(totalMinor: bigint, percent: number): bigint {
  if (!Number.isInteger(percent) || percent < 0 || percent > 100 || totalMinor < BigInt(0)) throw new RangeError("percent must be 0-100");
  return (totalMinor * BigInt(percent) + BigInt(50)) / BigInt(100);
}

export function minorToString(value: bigint, currency = "USD"): string {
  return fromScaled(value, MINOR_UNITS[currency] ?? 2);
}

/** "1234.5" in USD -> "USD 1,234.50"; unit prices keep up to four decimals ("USD 0.0345"). */
export function formatMoney(amount: string | null | undefined, currency: string): string {
  if (amount === null || amount === undefined || amount === "") return "—";
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(amount);
  if (!match) return `${currency} ${amount}`;
  const minor = MINOR_UNITS[currency] ?? 2;
  const frac = (match[3] ?? "").padEnd(minor, "0");
  return `${currency} ${match[1]}${grouping.format(BigInt(match[2]))}.${frac}`;
}
