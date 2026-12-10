import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { AuthShell } from "@/components/auth/AuthShell";
import { RegisterWizard } from "@/components/auth/RegisterWizard";
import { authRoutes } from "@/lib/auth/options";
import { getMe } from "@/lib/auth/server";
import { pageMetadata } from "@/lib/seo";

export const metadata: Metadata = pageMetadata({
  title: "Register as a Buyer",
  description:
    "Register your pharmaceutical import or distribution company. Accounts are verified by our compliance team before the private catalogue opens.",
  path: authRoutes.register,
});

async function RedirectIfSignedIn() {
  const me = await getMe().catch(() => null);
  if (me) redirect(me.user.is_staff ? authRoutes.admin : authRoutes.account);
  return null;
}

export default function RegisterPage() {
  return (
    <AuthShell
      width="wide"
      eyebrow="Buyer registration"
      title="Register your company"
      description="Four short steps. Our compliance team verifies every buyer company before granting access to the private catalogue."
      footer={
        <>
          Already registered?{" "}
          <Link href={authRoutes.login} className="font-semibold text-brand-800 underline-offset-2 hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <Suspense fallback={null}>
        <RedirectIfSignedIn />
      </Suspense>
      <RegisterWizard />
    </AuthShell>
  );
}
