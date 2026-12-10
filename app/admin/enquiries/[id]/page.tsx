import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { DocumentList, StatusPill, Timeline } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { enquiryAttachmentTypes, enquiryFields } from "@/lib/ops/forms";
import {
  enquiryAttachmentLabels,
  enquiryChannelLabels,
  enquiryDirectionLabels,
  enquiryEventLabels,
  enquiryKindLabels,
  enquiryNotificationLabels,
  enquiryPriorityLabels,
  enquiryPriorityTone,
  enquiryStatusLabels,
  enquiryTone,
  enquiryTypeLabels,
} from "@/lib/ops/labels";
import type { EnquiryDetail } from "@/lib/ops/types";
import { formatDate, formatDateTime } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Enquiry", robots: { index: false, follow: false } };
export const instant = false;

export default function AdminEnquiryPage({ params }: PageProps<"/admin/enquiries/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading enquiry…" />}>
      <EnquiryView params={params} />
    </Suspense>
  );
}

async function EnquiryView({ params }: { params: PageProps<"/admin/enquiries/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({
    next: `${authRoutes.adminEnquiries}/${id}`,
    staff: true,
    permissions: ["enquiries:view"],
    module: "enquiries",
  });
  const perms = new Set(me.user.permissions);
  const canEdit = perms.has("enquiries:edit");
  const canAssign = perms.has("enquiries:assign");
  const canStatus = perms.has("enquiries:change_status");
  const canPriority = perms.has("enquiries:change_priority");
  const canAddNotes = perms.has("enquiries:add_notes");
  const canViewNotes = perms.has("enquiries:view_notes");
  const canArchive = perms.has("enquiries:archive");
  const canRestore = perms.has("enquiries:restore");
  const canDelete = perms.has("enquiries:delete");

  let e: EnquiryDetail;
  try {
    const data = await backendGet<{ enquiry: EnquiryDetail }>(`/api/admin/enquiries/${encodeURIComponent(id)}`);
    if (!data) notFound();
    e = data.enquiry;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }

  const people = canAssign
    ? (await backendGet<{ items: { id: string; name: string }[] }>("/api/admin/enquiries/assignees"))?.items ?? []
    : [];
  const n = e.notification;
  const archived = e.archived;
  const deletionProtected = e.status === "qualified" || e.status === "converted";
  const deletionNeedsCloseOrArchive = !archived && e.status !== "rejected" && e.status !== "closed";

  const customerRows: [string, ReactNode][] = [
    ["Customer name", e.name],
    ["Contact person", e.contact_person ?? "—"],
    ["Company", e.company ?? "—"],
    [
      "Email",
      <a
        key="email"
        href={`mailto:${e.email}?subject=${encodeURIComponent(`Your enquiry ${e.reference}`)}`}
        className="font-semibold text-brand-800 hover:underline"
      >
        {e.email}
      </a>,
    ],
    [
      "Phone",
      e.phone ? (
        <a key="phone" href={`tel:${e.phone.replace(/[^+0-9]/g, "")}`} className="font-semibold text-brand-800 hover:underline">
          {e.phone}
        </a>
      ) : (
        "—"
      ),
    ],
    ["Country", e.country ?? "—"],
    ["City", e.city ?? "—"],
    ["Address", e.address ?? "—"],
  ];

  const enquiryRows: [string, ReactNode][] = [
    ["Enquiry ID", e.reference],
    ["Channel", enquiryKindLabels[e.kind] ?? e.kind],
    ["Enquiry type", e.enquiry_type ? (enquiryTypeLabels[e.enquiry_type] ?? e.enquiry_type) : "—"],
    ["Subject", e.subject ?? "—"],
    ["Requested products / services", e.product_interests.length ? e.product_interests.join(", ") : "—"],
    ["Quantity / requirements", e.quantity ?? "—"],
    ["Submitted at", formatDateTime(e.created_at)],
    ["Source page / form", e.source_page ?? "—"],
    ["Status", <StatusPill key="st" label={enquiryStatusLabels[e.status] ?? e.status} tone={enquiryTone(e.status)} />],
    ["Priority", <StatusPill key="pr" label={enquiryPriorityLabels[e.priority] ?? e.priority} tone={enquiryPriorityTone(e.priority)} />],
  ];

  const managementRows: [string, ReactNode][] = [
    ["Assigned staff", e.assigned_to?.name ?? "Unassigned"],
    ["Follow-up date", e.follow_up_date ? formatDate(e.follow_up_date) : "—"],
    ["Created by", e.created_by?.name ?? "Website visitor"],
    ["Last updated by", e.updated_by?.name ?? "—"],
    ["Last updated", formatDateTime(e.updated_at)],
    ...(archived
      ? [
          ["Archived at", e.archived_at ? formatDateTime(e.archived_at) : "—"] as [string, ReactNode],
          ["Archived by", e.archived_by?.name ?? "—"] as [string, ReactNode],
          ["Archive reason", e.archive_reason ?? "—"] as [string, ReactNode],
        ]
      : e.restored_at
        ? [
            ["Restored at", formatDateTime(e.restored_at)] as [string, ReactNode],
            ["Restored by", e.restored_by?.name ?? "—"] as [string, ReactNode],
            ["Restore reason", e.restore_reason ?? "—"] as [string, ReactNode],
          ]
        : []),
  ];

  return (
    <AdminFrame
      me={me}
      section="enquiries"
      title={`Enquiry ${e.reference}`}
      header={
        <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
          <StatusPill label={enquiryStatusLabels[e.status] ?? e.status} tone={enquiryTone(e.status)} />
          <StatusPill label={enquiryPriorityLabels[e.priority] ?? e.priority} tone={enquiryPriorityTone(e.priority)} />
          {archived ? <StatusPill label="Archived" tone="muted" /> : null}
          <span className="text-muted">{e.assigned_to ? `Assigned to ${e.assigned_to.name}` : "Unassigned"}</span>
          <Link href={authRoutes.adminEnquiries} className="font-semibold text-brand-800 hover:underline">
            All enquiries
          </Link>
        </div>
      }
    >
      {archived ? (
        <Notice tone="caution" title="Archived enquiry" className="mb-6">
          This enquiry is archived{e.archived_by ? ` by ${e.archived_by.name}` : ""}{e.archived_at ? ` on ${formatDateTime(e.archived_at)}` : ""}. Restore it before editing or updating its status.
        </Notice>
      ) : null}

      {n.status === "failed" || n.status === "partial" ? (
        <Notice tone="caution" title={enquiryNotificationLabels[n.status]} className="mb-6">
          The enquiry is saved, but not every staff notification was delivered ({n.error ?? "unknown reason"}). Check the email settings; nothing needs to be resent.
        </Notice>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Panel title="Customer information" id="customer-info">
            <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              {customerRows.map(([label, value]) => (
                <div key={label}>
                  <dt className="font-semibold text-brand-900">{label}</dt>
                  <dd className="break-words text-ink">{value}</dd>
                </div>
              ))}
            </dl>
          </Panel>

          <Panel title="Enquiry information" id="enquiry-details">
            <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              {enquiryRows.map(([label, value]) => (
                <div key={label}>
                  <dt className="font-semibold text-brand-900">{label}</dt>
                  <dd className="break-words text-ink">{value}</dd>
                </div>
              ))}
            </dl>
            <h3 className="mt-6 text-sm font-semibold text-brand-900">Complete message</h3>
            <p className="mt-1 whitespace-pre-line break-words rounded-2xl bg-surface px-4 py-3 text-sm text-ink">
              {e.message || "No message."}
            </p>
            <div className="mt-6">
              <h3 className="mb-2 text-sm font-semibold text-brand-900">Attachments</h3>
              <DocumentList
                documents={e.attachments}
                hrefBase={`/api/admin/enquiries/${e.id}/attachments`}
                labels={enquiryAttachmentLabels}
              />
              {canEdit && !archived ? (
                <div className="mt-4">
                  <ApiForm
                    key={`att-${e.version}`}
                    endpoint={`/api/admin/enquiries/${e.id}/attachments`}
                    multipart="files"
                    submitLabel="Upload attachment"
                    success="Attachment uploaded."
                    fields={[{ name: "document", label: "Add attachment", type: "file", docTypes: enquiryAttachmentTypes }]}
                  />
                </div>
              ) : null}
            </div>
          </Panel>

          <Panel title="Internal management" id="internal-management">
            <DetailList rows={managementRows} />
          </Panel>

          {canEdit && !archived ? (
            <Panel title="Edit enquiry details" id="enquiry-edit">
              <ApiForm
                key={`edit-${e.version}`}
                endpoint={`/api/admin/enquiries/${e.id}`}
                method="PATCH"
                extra={{ version: e.version }}
                submitLabel="Save changes"
                success="Enquiry updated."
                fields={enquiryFields({ ...e, assigned_to: e.assigned_to?.id ?? null }, { mode: "edit" })}
              />
            </Panel>
          ) : null}

          <Panel title="Internal notes" id="enquiry-notes" description="Only authorized staff see internal notes; visitors and buyers never see them.">
            {canAddNotes && !archived ? (
              <ApiForm
                key={`note-${e.version}`}
                endpoint={`/api/admin/enquiries/${e.id}/notes`}
                submitLabel="Add note"
                success="Note added."
                fields={[{ name: "note", label: "Note", type: "textarea", wide: true, hint: "For example: called them; they will send a product list." }]}
              />
            ) : null}
            {!canViewNotes ? (
              <p className="mt-4 text-sm text-muted">You do not have permission to view internal notes.</p>
            ) : e.notes.length ? (
              <ul className="mt-6 space-y-3">
                {e.notes.map((note, i) => (
                  <li key={`${note.at}-${i}`} className="rounded-2xl border border-line bg-surface px-4 py-3 text-sm">
                    <p className="whitespace-pre-line break-words text-ink">{note.text}</p>
                    <p className="mt-1 text-xs text-muted">
                      {note.by ?? "Staff"} · {formatDateTime(note.at)}
                    </p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-6 text-sm text-muted">No notes yet.</p>
            )}
          </Panel>

          <Panel title="Communication history" id="enquiry-communications" description="Calls, emails and meetings with the enquirer. Internal: shown only to staff who can view notes.">
            {canAddNotes && !archived ? (
              <ApiForm
                key={`comm-${e.version}`}
                endpoint={`/api/admin/enquiries/${e.id}/communications`}
                submitLabel="Log communication"
                success="Communication logged."
                fields={[
                  { name: "channel", label: "Channel", type: "select", options: Object.entries(enquiryChannelLabels).map(([value, label]) => ({ value, label })) },
                  { name: "direction", label: "Direction", type: "select", defaultValue: "outbound", options: Object.entries(enquiryDirectionLabels).map(([value, label]) => ({ value, label })) },
                  { name: "occurred_on", label: "Date", type: "date", optional: true, hint: "Leave empty for today." },
                  { name: "summary", label: "Summary", type: "textarea", wide: true, hint: "What was discussed and agreed." },
                ]}
              />
            ) : null}
            {!canViewNotes ? (
              <p className="mt-4 text-sm text-muted">You do not have permission to view the communication history.</p>
            ) : e.communications.length ? (
              <ul className="mt-6 space-y-3">
                {e.communications.map((c, i) => (
                  <li key={`${c.at}-${i}`} className="rounded-2xl border border-line bg-surface px-4 py-3 text-sm">
                    <p className="font-semibold text-brand-900">
                      {enquiryChannelLabels[c.channel] ?? c.channel} · {enquiryDirectionLabels[c.direction] ?? c.direction} · {formatDate(c.occurred_on)}
                    </p>
                    <p className="mt-1 whitespace-pre-line break-words text-ink">{c.summary}</p>
                    <p className="mt-1 text-xs text-muted">Logged by {c.by ?? "Staff"} · {formatDateTime(c.at)}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-6 text-sm text-muted">No communication logged yet.</p>
            )}
          </Panel>

          <Panel title="Status and activity history" id="enquiry-history">
            <Timeline
              entries={e.history.map((h) => ({
                label: h.detail ? `${enquiryEventLabels[h.event] ?? h.event}: ${h.detail}` : (enquiryEventLabels[h.event] ?? h.event),
                at: h.at,
                actor: h.by,
              }))}
            />
          </Panel>
        </div>

        <aside className="space-y-6">
          {canStatus && !archived ? (
            <Panel title="Status" id="enquiry-status" description="Only validated workflow transitions are offered.">
              {e.allowed_transitions.length ? (
                <ApiForm
                  key={`status-${e.version}`}
                  endpoint={`/api/admin/enquiries/${e.id}/status`}
                  extra={{ version: e.version }}
                  submitLabel="Update status"
                  success="Status updated."
                  fields={[
                    {
                      name: "status",
                      label: "New status",
                      type: "select",
                      wide: true,
                      defaultValue: e.allowed_transitions[0],
                      options: e.allowed_transitions.map((value) => ({ value, label: enquiryStatusLabels[value] ?? value })),
                    },
                    ...(canAddNotes
                      ? [{ name: "note", label: "Note", type: "textarea" as const, optional: true, wide: true, hint: "Saved as an internal note." }]
                      : []),
                  ]}
                />
              ) : (
                <p className="text-sm text-muted">No further status transitions are available from {enquiryStatusLabels[e.status] ?? e.status}.</p>
              )}
            </Panel>
          ) : null}

          {canPriority && !archived ? (
            <Panel title="Priority" id="enquiry-priority">
              <ApiForm
                key={`priority-${e.version}`}
                endpoint={`/api/admin/enquiries/${e.id}/priority`}
                extra={{ version: e.version }}
                submitLabel="Update priority"
                success="Priority updated."
                fields={[
                  {
                    name: "priority",
                    label: "Priority level",
                    type: "select",
                    wide: true,
                    defaultValue: e.priority,
                    options: Object.entries(enquiryPriorityLabels)
                      .filter(([value]) => value !== e.priority)
                      .map(([value, label]) => ({ value, label })),
                  },
                  { name: "reason", label: "Reason", type: "textarea", optional: true, wide: true },
                ]}
              />
            </Panel>
          ) : null}

          {canAssign && !archived ? (
            <Panel title="Assignment" id="enquiry-assignment" description="Who handles this enquiry.">
              <ApiForm
                key={`assign-${e.version}`}
                endpoint={`/api/admin/enquiries/${e.id}/assign`}
                extra={{ version: e.version }}
                submitLabel="Save assignment"
                success="Assignment saved."
                fields={[
                  {
                    name: "user_id",
                    label: "Assigned to",
                    type: "select",
                    optional: true,
                    wide: true,
                    defaultValue: e.assigned_to?.id ?? "",
                    hint: "Choose “Not specified” to unassign.",
                    options: people.map((p) => ({ value: p.id, label: p.id === me.user.id ? `${p.name} (you)` : p.name })),
                  },
                ]}
              />
            </Panel>
          ) : null}

          <Panel title="Staff notification" id="enquiry-notification">
            <p className="text-sm text-ink">{enquiryNotificationLabels[n.status] ?? n.status}</p>
            <p className="mt-1 text-xs text-muted">
              {n.in_app} in the back office · {n.emails_sent} email{n.emails_sent === 1 ? "" : "s"} sent
              {n.emails_failed ? ` · ${n.emails_failed} failed` : ""}
              {n.at ? ` · ${formatDateTime(n.at)}` : ""}
            </p>
          </Panel>

          {(canArchive && !archived) || (canRestore && archived) ? (
            <Panel
              title={archived ? "Restore enquiry" : "Archive enquiry"}
              id="enquiry-archive"
              description={
                archived
                  ? "Restores this enquiry to the active queue and records who restored it."
                  : "Moves this enquiry out of the active queue without deleting any history."
              }
            >
              {archived ? (
                <ApiForm
                  key={`restore-${e.version}`}
                  endpoint={`/api/admin/enquiries/${e.id}/restore`}
                  extra={{ version: e.version }}
                  variant="secondary"
                  submitLabel="Restore enquiry"
                  success="Enquiry restored."
                  confirm={`Restore enquiry ${e.reference} to the active queue?`}
                  fields={[
                    { name: "reason", label: "Reason (audit log)", type: "textarea", wide: true, hint: "At least 5 characters." },
                  ]}
                />
              ) : (
                <ApiForm
                  key={`archive-${e.version}`}
                  endpoint={`/api/admin/enquiries/${e.id}/archive`}
                  extra={{ version: e.version }}
                  variant="danger"
                  submitLabel="Archive enquiry"
                  success="Enquiry archived."
                  confirm={`Archive enquiry ${e.reference}? It will leave the active queue but all records remain preserved.`}
                  fields={[
                    { name: "reason", label: "Reason (audit log)", type: "textarea", wide: true, hint: "At least 5 characters." },
                  ]}
                />
              )}
            </Panel>
          ) : null}

          {canDelete ? (
            <Panel
              title="Delete enquiry"
              id="enquiry-delete"
              description="Soft-deletes the enquiry from lists while retaining the audit trail. Qualified or converted enquiries cannot be deleted."
            >
              {deletionProtected ? (
                <p className="text-sm text-muted">
                  Protected by retention policy: {enquiryStatusLabels[e.status]} enquiries must be preserved for business history.
                </p>
              ) : deletionNeedsCloseOrArchive ? (
                <p className="text-sm text-muted">
                  Active enquiries cannot be deleted directly. Close, reject, or archive this enquiry first.
                </p>
              ) : (
                <ApiForm
                  key={`delete-${e.version}`}
                  endpoint={`/api/admin/enquiries/${e.id}`}
                  method="DELETE"
                  extra={{ version: e.version }}
                  variant="danger"
                  submitLabel="Delete enquiry"
                  redirectTo={authRoutes.adminEnquiries}
                  confirm={`Soft-delete enquiry ${e.reference}? It will be hidden from all queues while preserving audit history.`}
                  fields={[
                    { name: "reason", label: "Deletion reason (audit log)", type: "textarea", wide: true, hint: "At least 5 characters." },
                  ]}
                />
              )}
            </Panel>
          ) : null}
        </aside>
      </div>
    </AdminFrame>
  );
}
