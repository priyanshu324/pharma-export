/** Display labels for portal data. Keys mirror backend/app/domain.py. */

import { documentTypes, productCategories, type DocumentKey, type ProductCategory } from "@/lib/products";

export { quotationStatusLabels, responseStatusLabels, rfqStatusLabels } from "@/lib/rfq/labels";

export const orderStatusLabels: Record<string, string> = {
  confirmed: "Confirmed",
  processing: "Processing",
  ready_to_ship: "Ready to ship",
  shipped: "Shipped",
  delivered: "Delivered",
  cancelled: "Cancelled",
};

export const shipmentStatusLabels: Record<string, string> = {
  booked: "Booked",
  in_transit: "In transit",
  customs_clearance: "Customs clearance",
  out_for_delivery: "Out for delivery",
  delivered: "Delivered",
  exception: "Needs attention",
};

export const documentAvailabilityLabels: Record<string, string> = {
  available: "Available",
  on_request: "On request",
  pending: "Pending",
};

export function documentLabel(key: string): string {
  return documentTypes[key as DocumentKey]?.label ?? key;
}

export function categoryLabel(key: string): string {
  return productCategories[key as ProductCategory]?.label ?? key;
}

const dateFormat = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" });
const dateTimeFormat = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });

/** Formats a backend date ("2027-04-01") or timestamp without shifting the day. */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  return dateFormat.format(new Date(value.length === 10 ? `${value}T00:00:00Z` : value));
}

export function formatDateTime(value: string | null | undefined): string {
  return value ? dateTimeFormat.format(new Date(value)) : "—";
}

export const numberFormat = new Intl.NumberFormat("en-GB");
