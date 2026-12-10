import { ChevronDown, CircleAlert } from "lucide-react";
import type {
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";

type FieldMeta = {
  id: string;
  label: string;
  error?: string;
  hint?: ReactNode;
  /** Optional fields are labelled "(optional)"; everything else is required. */
  optional?: boolean;
  className?: string;
};

const control =
  "block w-full rounded-xl border bg-white text-[0.9375rem] text-ink shadow-sm transition-[border-color,box-shadow] duration-150 placeholder:text-muted/70 focus:outline-none focus:ring-4 disabled:cursor-not-allowed disabled:bg-surface";
const valid = "border-line hover:border-brand-800/30 focus:border-accent-500 focus:ring-accent-500/15";
const invalid = "border-red-600 focus:border-red-600 focus:ring-red-600/15";

function a11yProps(id: string, error?: string, hint?: ReactNode, optional?: boolean) {
  const describedBy = [hint ? `${id}-hint` : null, error ? `${id}-error` : null].filter(Boolean).join(" ");
  return {
    id,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": describedBy || undefined,
    "aria-required": optional ? undefined : true,
  } as const;
}

function FieldShell({ id, label, error, hint, optional, className, children }: FieldMeta & { children: ReactNode }) {
  return (
    <div className={className}>
      <label htmlFor={id} className="block text-sm font-semibold text-brand-900">
        {label}
        {optional ? <span className="ml-1 font-normal text-muted">(optional)</span> : null}
      </label>
      {hint ? (
        <p id={`${id}-hint`} className="mt-1 text-sm text-muted">
          {hint}
        </p>
      ) : null}
      <div className="relative mt-2">{children}</div>
      {error ? (
        <p id={`${id}-error`} className="mt-2 flex items-start gap-1.5 text-sm font-medium text-red-700">
          <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          {error}
        </p>
      ) : null}
    </div>
  );
}

type TextFieldProps = FieldMeta &
  Omit<InputHTMLAttributes<HTMLInputElement>, "id" | "className"> & {
    /** Optional control inside the input's right edge (e.g. a show-password toggle). */
    trailing?: ReactNode;
  };

export function TextField({ id, label, error, hint, optional, className, trailing, ...input }: TextFieldProps) {
  return (
    <FieldShell id={id} label={label} error={error} hint={hint} optional={optional} className={className}>
      <input
        {...a11yProps(id, error, hint, optional)}
        className={`${control} h-12 px-4 ${trailing ? "pr-12" : ""} ${error ? invalid : valid}`}
        {...input}
      />
      {trailing ? <div className="absolute inset-y-0 right-1 flex items-center">{trailing}</div> : null}
    </FieldShell>
  );
}

type SelectFieldProps = FieldMeta &
  Omit<SelectHTMLAttributes<HTMLSelectElement>, "id" | "className"> & { children: ReactNode };

export function SelectField({ id, label, error, hint, optional, className, children, ...select }: SelectFieldProps) {
  return (
    <FieldShell id={id} label={label} error={error} hint={hint} optional={optional} className={className}>
      <select
        {...a11yProps(id, error, hint, optional)}
        className={`${control} h-12 appearance-none pl-4 pr-11 ${error ? invalid : valid}`}
        {...select}
      >
        {children}
      </select>
      <ChevronDown
        className="pointer-events-none absolute right-4 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
        aria-hidden="true"
      />
    </FieldShell>
  );
}

type TextAreaFieldProps = FieldMeta & Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "id" | "className">;

export function TextAreaField({ id, label, error, hint, optional, className, ...textarea }: TextAreaFieldProps) {
  return (
    <FieldShell id={id} label={label} error={error} hint={hint} optional={optional} className={className}>
      <textarea
        {...a11yProps(id, error, hint, optional)}
        className={`${control} min-h-36 resize-y px-4 py-3 leading-relaxed ${error ? invalid : valid}`}
        {...textarea}
      />
    </FieldShell>
  );
}
