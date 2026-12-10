"use client";

import { useSearchParams } from "next/navigation";

import type { EnquiryPayload } from "@/lib/enquiry";
import { getProductBySlug, isProductCategory, productCategories, products } from "@/lib/products";
import { maxLength, optionalPhone, requiredText, validEmail, type FormErrors } from "@/lib/validation";
import { SelectField, TextAreaField, TextField } from "./fields";
import { EnquiryNote, ErrorSummary, HoneypotField, SubmissionResult, SubmitButton } from "./FormFeedback";
import { useEnquiryForm } from "./useEnquiryForm";

type QuoteValues = {
  name: string;
  company: string;
  email: string;
  phone: string;
  country: string;
  countryOther: string;
  product: string;
  quantity: string;
  message: string;
};

const EMPTY: QuoteValues = {
  name: "",
  company: "",
  email: "",
  phone: "",
  country: "",
  countryOther: "",
  product: "",
  quantity: "",
  message: "",
};

const COUNTRIES = [
  { value: "nepal", label: "Nepal" },
  { value: "kenya", label: "Kenya" },
  { value: "other", label: "Other country" },
];

const MESSAGE_MAX = 2000;

function validate(v: QuoteValues): FormErrors<QuoteValues> {
  return {
    name: requiredText(v.name, "Enter your full name."),
    company: requiredText(v.company, "Enter your company name."),
    email: validEmail(v.email),
    phone: optionalPhone(v.phone),
    country: requiredText(v.country, "Select the destination country."),
    countryOther: v.country === "other" ? requiredText(v.countryOther, "Enter the destination country.") : undefined,
    product: requiredText(v.product, "Select the product or category you are interested in."),
    quantity:
      requiredText(v.quantity, "Enter the quantity you need, for example 50,000 tablets.") ??
      maxLength(v.quantity, 120, "Quantity"),
    message: maxLength(v.message, MESSAGE_MAX, "Message"),
  };
}

function productLabel(value: string): string {
  if (value.startsWith("category:")) {
    const key = value.slice("category:".length);
    return isProductCategory(key) ? `${productCategories[key].label} (category)` : value;
  }
  if (value === "other") return "Other / not listed";
  const product = getProductBySlug(value);
  return product ? `${product.name} ${product.strength}` : value;
}

function countryLabel(v: QuoteValues): string {
  return v.country === "other" ? v.countryOther : COUNTRIES.find((c) => c.value === v.country)?.label ?? "";
}

function toPayload(v: QuoteValues): EnquiryPayload {
  return {
    kind: "quote",
    name: v.name,
    company: v.company,
    email: v.email,
    phone: v.phone,
    country: countryLabel(v),
    product_interests: [productLabel(v.product)],
    quantity: v.quantity,
    message: v.message,
  };
}

const SERVER_FIELDS: Record<string, keyof QuoteValues> = {
  name: "name", company: "company", email: "email", phone: "phone", country: "country", product_interests: "product",
  quantity: "quantity", message: "message",
};

/** Reads `?product=`, `?category=` and `?country=` so links from product and market pages prefill the form. */
function prefillFromParams(params: URLSearchParams): Partial<QuoteValues> {
  const prefill: Partial<QuoteValues> = {};
  const product = params.get("product");
  const category = params.get("category");
  const country = params.get("country");
  if (product && getProductBySlug(product)) prefill.product = product;
  else if (isProductCategory(category)) prefill.product = `category:${category}`;
  if (country === "nepal" || country === "kenya") prefill.country = country;
  return prefill;
}

export function QuoteFormFromParams() {
  const params = useSearchParams();
  // Re-mount when the prefill changes so the form starts from the new values.
  return <QuoteForm key={params.toString()} prefill={prefillFromParams(params)} />;
}

function QuoteForm({ prefill }: { prefill: Partial<QuoteValues> }) {
  const form = useEnquiryForm<QuoteValues>({
    idPrefix: "quote",
    initialValues: { ...EMPTY, ...prefill },
    validate,
    toPayload,
    serverFields: SERVER_FIELDS,
  });
  const { values } = form;

  if (form.status === "sent" || form.status === "error") {
    const country = countryLabel(values);
    return (
      <SubmissionResult
        titleId={form.resultId}
        status={form.status}
        reference={form.receipt?.reference}
        duplicate={form.receipt?.duplicate}
        errorMessage={form.errorMessage}
        onEdit={form.edit}
        onReset={form.reset}
        summary={[
          { label: "Name", value: values.name },
          { label: "Company", value: values.company },
          { label: "Business email", value: values.email },
          { label: "Phone", value: values.phone },
          { label: "Destination country", value: country },
          { label: "Product interest", value: productLabel(values.product) },
          { label: "Required quantity", value: values.quantity },
          { label: "Message", value: values.message },
        ]}
      />
    );
  }

  return (
    <form
      noValidate
      onSubmit={form.handleSubmit}
      aria-labelledby="quote-form-title"
      aria-describedby="quote-enquiry-note"
      className="space-y-6 rounded-3xl border border-line bg-white p-6 shadow-[var(--shadow-card)] sm:p-8"
    >
      <div>
        <h2 id="quote-form-title" className="text-xl font-bold text-brand-900">
          Quote request details
        </h2>
        <p className="mt-1 text-sm text-muted">All fields are required unless marked optional.</p>
      </div>

      <EnquiryNote id="quote-enquiry-note" />
      <HoneypotField idPrefix="quote" />

      {form.showErrorSummary ? <ErrorSummary id={form.summaryId} errors={form.errorList} /> : null}

      <div className="grid gap-6 sm:grid-cols-2">
        <TextField label="Full name" autoComplete="name" {...form.field("name")} />
        <TextField label="Company name" autoComplete="organization" {...form.field("company")} />
        <TextField
          label="Business email"
          type="email"
          inputMode="email"
          autoComplete="email"
          placeholder="name@company.com"
          {...form.field("email")}
        />
        <TextField label="Phone number" optional type="tel" autoComplete="tel" hint="Include the country code." {...form.field("phone")} />
        <SelectField label="Destination country" {...form.field("country")}>
          <option value="">Select a country</option>
          {COUNTRIES.map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </SelectField>
        {values.country === "other" ? (
          <TextField label="Country name" autoComplete="country-name" {...form.field("countryOther")} />
        ) : (
          <div className="hidden sm:block" aria-hidden="true" />
        )}
        <SelectField
          label="Product interest"
          hint="Products listed are demonstration examples."
          className="sm:col-span-2"
          {...form.field("product")}
        >
          <option value="">Select a product or category</option>
          <optgroup label="Product categories">
            <option value="category:general">{productCategories.general.label}</option>
            <option value="category:specialized">{productCategories.specialized.label}</option>
          </optgroup>
          <optgroup label="Demonstration products">
            {products.map((p) => (
              <option key={p.slug} value={p.slug}>
                {p.name} {p.strength}
              </option>
            ))}
          </optgroup>
          <option value="other">Other / not listed (describe in message)</option>
        </SelectField>
        <TextField
          label="Required quantity"
          hint="Include units and pack size, for example 50,000 tablets or 2,000 vials."
          className="sm:col-span-2"
          {...form.field("quantity")}
        />
        <TextAreaField
          label="Message"
          optional
          hint="Strengths, packaging, documentation needs or delivery timelines."
          maxLength={MESSAGE_MAX}
          className="sm:col-span-2"
          {...form.field("message")}
        />
      </div>

      <div className="flex flex-col gap-3 border-t border-line pt-6 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-muted">
          {values.message.length > 0 ? `${values.message.length} / ${MESSAGE_MAX} characters` : " "}
        </p>
        <SubmitButton status={form.status} label="Submit request" />
      </div>
    </form>
  );
}
