import type { Metadata } from "next";

import { AuthShell } from "@/components/auth/AuthShell";
import { AcceptInvitationForm } from "@/components/auth/PasswordForms";

export const metadata: Metadata = {
  title: "Accept your invitation",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function AcceptInvitationPage() {
  return (
    <AuthShell eyebrow="Staff invitation" title="Set up your staff account">
      <AcceptInvitationForm />
    </AuthShell>
  );
}
