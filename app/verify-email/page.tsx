import type { Metadata } from "next";

import { AuthShell } from "@/components/auth/AuthShell";
import { VerifyEmail } from "@/components/auth/PasswordForms";

export const metadata: Metadata = {
  title: "Confirm your email",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function VerifyEmailPage() {
  return (
    <AuthShell eyebrow="Buyer registration" title="Confirm your email address">
      <VerifyEmail />
    </AuthShell>
  );
}
