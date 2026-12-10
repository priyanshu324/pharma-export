import { redirect } from "next/navigation";

import { authRoutes } from "@/lib/auth/options";

/** The admin area opens on the dashboard. */
export default function AdminPage() {
  redirect(authRoutes.adminDashboard);
}
