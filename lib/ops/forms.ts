/** Field definitions shared by the product and manufacturer create and edit forms. */

import type { FieldSpec } from "@/components/admin/ApiForm";
import {
  enquiryAttachmentLabels, enquiryKindLabels, enquiryPriorityLabels, enquiryStatusLabels, enquiryTypeLabels, manufacturerDocLabels, opts,
} from "@/lib/ops/labels";
import { rfqDocumentLabels } from "@/lib/rfq/labels";

type Option = { value: string; label: string };
const PRODUCT_DOCS = ["coa", "specification", "gmp", "copp", "dossier", "stability"];

export type ProductValues = Partial<{
  slug: string; name: string; generic_name: string; strength: string; dosage_form: string; therapeutic_category: string; category: string;
  description: string; packaging: string; storage: string; documentation: string[]; manufacturer_id: string; eligible_countries: string[];
  reorder_level: number | null; status: string;
}>;

export function productFields(terms: { dosage: Option[]; therapeutic: Option[]; manufacturers: Option[] }, v: ProductValues = {}): FieldSpec[] {
  return [
    { name: "name", label: "Product name", defaultValue: v.name ?? "" },
    { name: "generic_name", label: "Generic name", defaultValue: v.generic_name ?? "" },
    { name: "strength", label: "Strength", defaultValue: v.strength ?? "" },
    { name: "slug", label: "Web address (slug)", placeholder: "paracetamol-tablets-500-mg", defaultValue: v.slug ?? "" },
    { name: "dosage_form", label: "Dosage form", type: "select", options: terms.dosage, defaultValue: v.dosage_form ?? "" },
    { name: "therapeutic_category", label: "Therapeutic category", type: "select", options: terms.therapeutic, defaultValue: v.therapeutic_category ?? "" },
    { name: "category", label: "Category", type: "select", options: [{ value: "general", label: "General" }, { value: "specialized", label: "Specialized" }], defaultValue: v.category ?? "" },
    { name: "manufacturer_id", label: "Manufacturer", type: "select", options: terms.manufacturers, defaultValue: v.manufacturer_id ?? "" },
    { name: "packaging", label: "Packaging", defaultValue: v.packaging ?? "" },
    { name: "storage", label: "Storage", defaultValue: v.storage ?? "" },
    { name: "reorder_level", label: "Low-stock alert level", type: "int", optional: true, defaultValue: v.reorder_level != null ? String(v.reorder_level) : "" },
    { name: "status", label: "Status", type: "select", options: [{ value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }], defaultValue: v.status === "inactive" ? "inactive" : "active" },
    { name: "eligible_countries", label: "Offered for", type: "multiselect", options: [{ value: "Nepal", label: "Nepal" }, { value: "Kenya", label: "Kenya" }], defaultValue: v.eligible_countries ?? [], wide: true },
    { name: "documentation", label: "Documentation available", type: "multiselect", options: PRODUCT_DOCS.map((d) => ({ value: d, label: rfqDocumentLabels[d] ?? d })), defaultValue: v.documentation ?? [], wide: true },
    { name: "description", label: "Description", type: "textarea", wide: true, defaultValue: v.description ?? "" },
  ];
}

export const productDocTypes: Option[] = PRODUCT_DOCS.map((d) => ({ value: d, label: rfqDocumentLabels[d] ?? d }));
export const manufacturerDocTypes: Option[] = opts(manufacturerDocLabels);

export type ManufacturerValues = Partial<{
  name: string; legal_name: string | null; country: string; disclosure: string;
  contact: { name?: string | null; email?: string | null; phone?: string | null; address?: string | null; website?: string | null };
}>;

export function manufacturerFields(v: ManufacturerValues = {}): FieldSpec[] {
  const c = v.contact ?? {};
  return [
    { name: "name", label: "Name", defaultValue: v.name ?? "" },
    { name: "legal_name", label: "Legal name", optional: true, defaultValue: v.legal_name ?? "" },
    { name: "country", label: "Country", defaultValue: v.country ?? "" },
    { name: "disclosure", label: "Name shown to approved buyers?", type: "select", options: [{ value: "buyers", label: "Yes" }, { value: "on_request", label: "No, on request" }], defaultValue: v.disclosure ?? "on_request" },
    { name: "contact.name", label: "Contact name", optional: true, defaultValue: c.name ?? "" },
    { name: "contact.email", label: "Contact email", optional: true, defaultValue: c.email ?? "" },
    { name: "contact.phone", label: "Contact phone", optional: true, defaultValue: c.phone ?? "" },
    { name: "contact.website", label: "Website", optional: true, defaultValue: c.website ?? "" },
    { name: "contact.address", label: "Address", type: "textarea", optional: true, wide: true, defaultValue: c.address ?? "" },
  ];
}

export const enquiryAttachmentTypes: Option[] = opts(enquiryAttachmentLabels);

export type EnquiryFormValues = Partial<{
  kind: string;
  name: string;
  contact_person: string | null;
  email: string;
  phone: string | null;
  company: string | null;
  country: string | null;
  city: string | null;
  address: string | null;
  enquiry_type: string | null;
  subject: string | null;
  source_page: string | null;
  quantity: string | null;
  message: string;
  follow_up_date: string | null;
  priority: string;
  status: string;
  assigned_to: string | null;
}>;

export function enquiryFields(
  v: EnquiryFormValues = {},
  options: {
    mode: "create" | "edit";
    assignees?: Option[];
    canAssign?: boolean;
    canStatus?: boolean;
    canPriority?: boolean;
  },
): FieldSpec[] {
  const clearable = options.mode === "edit";
  const fields: FieldSpec[] = [
    { name: "kind", label: "Enquiry channel", type: "select", options: opts(enquiryKindLabels), defaultValue: v.kind ?? "business" },
    { name: "enquiry_type", label: "Enquiry type", type: "select", optional: true, clearable, options: opts(enquiryTypeLabels), defaultValue: v.enquiry_type ?? "" },
    { name: "name", label: "Customer name", defaultValue: v.name ?? "" },
    { name: "contact_person", label: "Contact person", optional: true, clearable, defaultValue: v.contact_person ?? "" },
    { name: "company", label: "Company name", optional: true, clearable, defaultValue: v.company ?? "" },
    { name: "email", label: "Email", defaultValue: v.email ?? "" },
    { name: "phone", label: "Phone", optional: true, clearable, defaultValue: v.phone ?? "", placeholder: "+254 20 1234567" },
    { name: "country", label: "Country", optional: true, clearable, defaultValue: v.country ?? "" },
    { name: "city", label: "City", optional: true, clearable, defaultValue: v.city ?? "" },
    { name: "address", label: "Address", optional: true, clearable, defaultValue: v.address ?? "" },
    { name: "subject", label: "Subject", optional: true, clearable, wide: true, defaultValue: v.subject ?? "" },
    { name: "quantity", label: "Quantity / requirements", optional: true, clearable, defaultValue: v.quantity ?? "" },
    { name: "follow_up_date", label: "Follow-up date", type: "date", optional: true, clearable, defaultValue: v.follow_up_date ?? "" },
    { name: "source_page", label: "Source page / form", optional: true, clearable, defaultValue: v.source_page ?? (options.mode === "create" ? "admin_panel" : "") },
  ];
  if (options.mode === "create") {
    if (options.canPriority) {
      fields.push({ name: "priority", label: "Priority", type: "select", options: opts(enquiryPriorityLabels), defaultValue: v.priority ?? "medium" });
    }
    if (options.canStatus) {
      fields.push({ name: "status", label: "Initial status", type: "select", options: opts(enquiryStatusLabels), defaultValue: v.status ?? "new" });
    }
    if (options.canAssign && options.assignees) {
      fields.push({ name: "assigned_to", label: "Assign to", type: "select", optional: true, options: options.assignees, defaultValue: v.assigned_to ?? "" });
    }
  }
  fields.push({ name: "message", label: "Message", type: "textarea", optional: options.mode === "edit" ? false : true, wide: true, defaultValue: v.message ?? "" });
  return fields;
}
