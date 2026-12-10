"use client";

import { useSearchParams } from "next/navigation";

import type { EnquiryPayload } from "@/lib/enquiry";
import { maxLength, optionalPhone, requiredText, validEmail, type FormErrors } from "@/lib/validation";
import { SelectField, TextAreaField, TextField } from "./fields";
import { EnquiryNote, ErrorSummary, HoneypotField, SubmissionResult, SubmitButton } from "./FormFeedback";
import { useEnquiryForm } from "./useEnquiryForm";

type ContactValues = {
  mode: "general" | "business";
  name: string;
  email: string;
  phone: string;
  company: string;
  country: string;
  enquiryType: string;
  message: string;
};

const EMPTY: ContactValues = {
  mode: "general",
  name: "",
  email: "",
  phone: "",
  company: "",
  country: "",
  enquiryType: "",
  message: "",
};

const MODES: { value: ContactValues["mode"]; label: string; description: string }[] = [
  { value: "general", label: "General contact", description: "Questions about our company or website" },
  { value: "business", label: "Business enquiry", description: "Sourcing, documentation, partnerships" },
];

export const ENQUIRY_TYPES = [
  { value: "sourcing", label: "Product sourcing" },
  { value: "documentation", label: "Export documentation" },
  { value: "partnership", label: "Partnership or distribution" },
  { value: "consultation", label: "Consultation request" },
  { value: "other", label: "Other" },
];

const MESSAGE_MAX = 2000;

function validate(v: ContactValues): FormErrors<ContactValues> {
  const business = v.mode === "business";
  return {
    name: requiredText(v.name, "Enter your full name."),
    email: validEmail(v.email, business ? "Enter your business email address." : "Enter your email address."),
    phone: optionalPhone(v.phone),
    company: business ? requiredText(v.company, "Enter your company name.") : undefined,
    country: business ? requiredText(v.country, "Enter your country.") : undefined,
    enquiryType: business ? requiredText(v.enquiryType, "Select the type of enquiry.") : undefined,
    message:
      requiredText(v.message, "Enter your message.") ?? maxLength(v.message, MESSAGE_MAX, "Message"),
  };
}

function toPayload(v: ContactValues): EnquiryPayload {
  const common = { name: v.name, email: v.email, phone: v.phone, message: v.message };
  return v.mode === "business"
    ? { kind: "business", ...common, company: v.company, country: v.country, enquiry_type: v.enquiryType }
    : { kind: "contact", ...common };
}

const SERVER_FIELDS: Record<string, keyof ContactValues> = {
  name: "name", email: "email", phone: "phone", company: "company", country: "country", enquiry_type: "enquiryType", message: "message",
};

/** `?type=consultation` or `?type=business` opens the business enquiry form. */
function prefillFromParams(params: URLSearchParams): Partial<ContactValues> {
  const type = params.get("type");
  if (type === "consultation") return { mode: "business", enquiryType: "consultation" };
  if (type === "business") return { mode: "business" };
  return {};
}

export function ContactFormFromParams() {
  const params = useSearchParams();
  return <ContactForm key={params.toString()} prefill={prefillFromParams(params)} />;
}

function ContactForm({ prefill }: { prefill: Partial<ContactValues> }) {
  const form = useEnquiryForm<ContactValues>({
    idPrefix: "contact",
    initialValues: { ...EMPTY, ...prefill },
    validate,
    toPayload,
    serverFields: SERVER_FIELDS,
  });
  const { values } = form;
  const business = values.mode === "business";

  if (form.status === "sent" || form.status === "error") {
    const summary = [
      { label: "Enquiry", value: business ? "Business enquiry" : "General contact" },
      { label: "Name", value: values.name },
      { label: "Email", value: values.email },
      { label: "Phone", value: values.phone },
      ...(business
        ? [
            { label: "Company", value: values.company },
            { label: "Country", value: values.country },
            { label: "Enquiry type", value: ENQUIRY_TYPES.find((t) => t.value === values.enquiryType)?.label ?? "" },
          ]
        : []),
      { label: "Message", value: values.message },
    ];
    return (
      <SubmissionResult
        titleId={form.resultId}
        status={form.status}
        reference={form.receipt?.reference}
        duplicate={form.receipt?.duplicate}
        errorMessage={form.errorMessage}
        summary={summary}
        onEdit={form.edit}
        onReset={form.reset}
      />
    );
  }

  return (
    <form
      noValidate
      onSubmit={form.handleSubmit}
      aria-labelledby="contact-form-title"
      aria-describedby="contact-enquiry-note"
      className="space-y-6 rounded-3xl border border-line bg-white p-6 shadow-[var(--shadow-card)] sm:p-8"
    >
      <div>
        <h2 id="contact-form-title" className="text-xl font-bold text-brand-900">
          Send us a message
        </h2>
        <p className="mt-1 text-sm text-muted">All fields are required unless marked optional.</p>
      </div>

      <EnquiryNote id="contact-enquiry-note" />
      <HoneypotField idPrefix="contact" />

      <fieldset>
        <legend className="text-sm font-semibold text-brand-900">What would you like to contact us about?</legend>
        <div className="mt-2 grid gap-2 rounded-2xl bg-mist p-1.5 sm:grid-cols-2">
          {MODES.map((mode) => {
            const checked = values.mode === mode.value;
            return (
              <label
                key={mode.value}
                className={`flex cursor-pointer flex-col rounded-xl px-4 py-3 transition-colors has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent-500 ${
                  checked ? "bg-white text-brand-900 shadow-sm" : "text-slate-600 hover:text-brand-800"
                }`}
              >
                <input
                  type="radio"
                  name="contact-mode"
                  value={mode.value}
                  checked={checked}
                  onChange={() => form.set("mode", mode.value)}
                  className="sr-only"
                />
                <span className="text-sm font-semibold">{mode.label}</span>
                <span className="text-xs">{mode.description}</span>
              </label>
            );
          })}
        </div>
      </fieldset>

      {form.showErrorSummary ? <ErrorSummary id={form.summaryId} errors={form.errorList} /> : null}

      <div className="grid gap-6 sm:grid-cols-2">
        <TextField label="Full name" autoComplete="name" {...form.field("name")} />
        <TextField
          label={business ? "Business email" : "Email address"}
          type="email"
          inputMode="email"
          autoComplete="email"
          placeholder="name@company.com"
          {...form.field("email")}
        />
        {business ? (
          <>
            <TextField label="Company name" autoComplete="organization" {...form.field("company")} />
            <TextField label="Country" autoComplete="country-name" {...form.field("country")} />
            <TextField label="Phone number" optional type="tel" autoComplete="tel" hint="Include the country code." {...form.field("phone")} />
            <SelectField label="Enquiry type" {...form.field("enquiryType")}>
              <option value="">Select an enquiry type</option>
              {ENQUIRY_TYPES.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </SelectField>
          </>
        ) : (
          <TextField label="Phone number" optional type="tel" autoComplete="tel" hint="Include the country code." {...form.field("phone")} />
        )}
        <TextAreaField label="Message" maxLength={MESSAGE_MAX} className="sm:col-span-2" {...form.field("message")} />
      </div>

      <div className="flex flex-col gap-3 border-t border-line pt-6 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-muted">
          {values.message.length > 0 ? `${values.message.length} / ${MESSAGE_MAX} characters` : " "}
        </p>
        <SubmitButton status={form.status} label="Send message" />
      </div>
    </form>
  );
}
