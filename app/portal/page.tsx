import { redirect } from "next/navigation";

import { authRoutes } from "@/lib/auth/options";

export default function PortalIndex() {
  redirect(authRoutes.dashboard);
}
