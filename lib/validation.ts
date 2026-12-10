/** Field-level validation helpers shared by the public enquiry forms. */

export type FormValues = Record<string, string>;
export type FormErrors<T extends FormValues> = Partial<Record<keyof T, string>>;
export type Validator<T extends FormValues> = (values: T) => FormErrors<T>;

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export function requiredText(value: string, message: string): string | undefined {
  return value.trim() ? undefined : message;
}

export function validEmail(value: string, emptyMessage = "Enter your business email address."): string | undefined {
  if (!value.trim()) return emptyMessage;
  if (!EMAIL_PATTERN.test(value.trim())) return "Enter an email address in the format name@company.com.";
  return undefined;
}

const PHONE_PATTERN = /^\+?[0-9][0-9 ()\-]{6,19}$/;

/** Optional phone number; when given it must look like one (same rule as the API). */
export function optionalPhone(value: string): string | undefined {
  if (!value.trim()) return undefined;
  return PHONE_PATTERN.test(value.trim()) ? undefined : "Enter a phone number with the country code, for example +977 1 4000000.";
}

export function maxLength(value: string, max: number, label: string): string | undefined {
  return value.length > max ? `${label} must be ${max} characters or fewer.` : undefined;
}

/** Drops `undefined` entries so `Object.keys(errors).length` means "has errors". */
export function compactErrors<T extends FormValues>(errors: FormErrors<T>): FormErrors<T> {
  return Object.fromEntries(
    Object.entries(errors).filter(([, message]) => Boolean(message)),
  ) as FormErrors<T>;
}
