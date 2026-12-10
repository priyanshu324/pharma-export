"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ActionButton, FormAlert } from "@/components/auth/ui";
import { ApiError, api } from "@/lib/auth/client";
import { roleLabels } from "@/lib/auth/options";
import type { Role } from "@/lib/auth/types";
import type { EnquiryPermissionsMatrix } from "@/lib/ops/types";

export function EnquiryPermissionsEditor({ initial }: { initial: EnquiryPermissionsMatrix }) {
  const router = useRouter();
  const [matrix, setMatrix] = useState<EnquiryPermissionsMatrix>(initial);
  const [selected, setSelected] = useState<Record<string, Set<string>>>(() =>
    Object.fromEntries(initial.roles.map((r) => [r.role, new Set(r.permissions)])),
  );
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [savingRole, setSavingRole] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  const actorAllowed = new Set(matrix.actor_permissions);

  function toggle(role: string, perm: string, checked: boolean) {
    setSelected((prev) => {
      const next = new Set(prev[role] ?? []);
      if (checked) next.add(perm);
      else next.delete(perm);
      return { ...prev, [role]: next };
    });
  }

  async function saveRole(role: string) {
    setSavingRole(role);
    setFeedback(null);
    try {
      const updated = await api<EnquiryPermissionsMatrix>(`/api/admin/enquiries/permissions/${encodeURIComponent(role)}`, {
        method: "PUT",
        json: {
          permissions: Array.from(selected[role] ?? []),
          reason: (reasons[role] ?? "").trim() || null,
        },
      });
      setMatrix(updated);
      setSelected(Object.fromEntries(updated.roles.map((r) => [r.role, new Set(r.permissions)])));
      setReasons((prev) => ({ ...prev, [role]: "" }));
      setFeedback({ tone: "success", text: `Saved enquiry permissions for ${roleLabels[role as Role] ?? role}.` });
      router.refresh();
    } catch (error) {
      setFeedback({
        tone: "error",
        text: error instanceof ApiError ? error.message : "Could not save enquiry permissions.",
      });
    } finally {
      setSavingRole(null);
    }
  }

  return (
    <div className="space-y-6">
      {feedback ? <FormAlert tone={feedback.tone} title={feedback.text} /> : null}

      <div className="grid gap-6 lg:grid-cols-2">
        {matrix.roles.map((roleInfo) => {
          const role = roleInfo.role;
          const label = roleLabels[role as Role] ?? role;
          const locked = new Set(roleInfo.locked);
          const currentSet = selected[role] ?? new Set<string>();
          const serverSet = new Set(roleInfo.permissions);
          const dirty =
            currentSet.size !== serverSet.size || [...currentSet].some((p) => !serverSet.has(p));

          return (
            <section
              key={role}
              aria-labelledby={`perm-role-${role}`}
              className="rounded-3xl border border-line bg-white p-6 shadow-[var(--shadow-card)]"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-4">
                <div>
                  <h2 id={`perm-role-${role}`} className="text-lg font-bold text-brand-900">
                    {label}
                  </h2>
                  <p className="text-xs text-muted">
                    {currentSet.size} of {matrix.permissions.length} enquiry permissions enabled
                  </p>
                </div>
                {dirty ? (
                  <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900">
                    Unsaved changes
                  </span>
                ) : null}
              </div>

              <div className="mt-4 grid gap-2 sm:grid-cols-2">
                {matrix.permissions.map((p) => {
                  const checked = currentSet.has(p.key);
                  const isLocked = locked.has(p.key);
                  const outOfScope = !actorAllowed.has(p.key);
                  const disabled = isLocked || outOfScope || savingRole === role;

                  return (
                    <label
                      key={p.key}
                      className={`flex items-start gap-2.5 rounded-xl border px-3 py-2 text-sm ${
                        disabled ? "border-line/60 bg-surface text-muted" : "border-line bg-white text-ink hover:border-brand-800/40"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={disabled}
                        onChange={(e) => toggle(role, p.key, e.target.checked)}
                        className="mt-0.5 h-4 w-4 accent-accent-600"
                      />
                      <span className="min-w-0">
                        <span className="block font-medium">{p.label}</span>
                        <span className="block text-xs text-muted">
                          {p.key}
                          {isLocked ? " · required" : outOfScope ? " · outside your scope" : ""}
                        </span>
                      </span>
                    </label>
                  );
                })}
              </div>

              <div className="mt-4 flex flex-col gap-3 border-t border-line pt-4 sm:flex-row sm:items-end">
                <label className="min-w-0 flex-1 text-xs font-semibold text-brand-900">
                  Audit reason (optional)
                  <input
                    type="text"
                    value={reasons[role] ?? ""}
                    onChange={(e) => setReasons((prev) => ({ ...prev, [role]: e.target.value }))}
                    maxLength={500}
                    placeholder="Reason for updating this role's enquiry access"
                    className="mt-1 h-10 w-full rounded-xl border border-line bg-white px-3 text-sm font-normal text-ink"
                  />
                </label>
                <ActionButton
                  type="button"
                  busy={savingRole === role}
                  busyLabel="Saving…"
                  disabled={!dirty || savingRole !== null}
                  onClick={() => saveRole(role)}
                >
                  Save {label}
                </ActionButton>
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
