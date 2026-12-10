import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { AuthCardSkeleton, AuthShell } from "@/components/auth/AuthShell";
import { LoginForm } from "@/components/auth/LoginForm";
import { authRoutes } from "@/lib/auth/options";
import { getMe } from "@/lib/auth/server";

export const metadata: Metadata = {
  title: "Buyer Login",
  description: "Sign in to your verified buyer account to follow your application and open the private catalogue.",
  robots: { index: false, follow: false },
};

/** Already signed in? Go straight to the right area. */
async function RedirectIfSignedIn() {
  const me = await getMe().catch(() => null);
  if (me) redirect(me.user.is_staff ? authRoutes.admin : authRoutes.account);
  return null;
}

export default function LoginPage() {
  return (
    <AuthShell
      eyebrow="Buyer portal"
      title="Sign in to your account"
      description="For registered pharmaceutical buyers and our staff. Product pricing and availability are shared only with verified buyers."
      footer={
        <>
          New buyer?{" "}
          <Link href={authRoutes.register} className="font-semibold text-brand-800 underline-offset-2 hover:underline">
            Register your company
          </Link>
        </>
      }
    >
      <Suspense fallback={<AuthCardSkeleton rows={2} />}>
        <RedirectIfSignedIn />
        <LoginForm />
      </Suspense>
    </AuthShell>
  );
}
