"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ApiError, api } from "@/lib/auth/client";
import type { PortalNotification } from "@/lib/auth/types";
import { formatDateTime } from "@/lib/portal/labels";

const levelDot: Record<PortalNotification["level"], string> = {
  info: "bg-accent-500",
  action: "bg-amber-500",
  warning: "bg-red-600",
};

/** `base` is the notifications endpoint: buyers use the portal's, staff the admin area's. */
export function NotificationsPanel({
  initial,
  unread,
  base = "/api/portal/notifications",
}: {
  initial: PortalNotification[];
  unread: number;
  base?: "/api/portal/notifications" | "/api/admin/notifications";
}) {
  const router = useRouter();
  const [items, setItems] = useState(initial);
  const [unreadCount, setUnreadCount] = useState(unread);
  const [problem, setProblem] = useState<string>();

  async function markRead(id: string) {
    try {
      await api(`${base}/${id}/read`, { method: "POST" });
      setItems((all) => all.map((n) => (n.id === id ? { ...n, read: true } : n)));
      setUnreadCount((n) => Math.max(0, n - 1));
      router.refresh();
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "Could not update the notification.");
    }
  }

  async function markAll() {
    try {
      await api(`${base}/read-all`, { method: "POST" });
      setItems((all) => all.map((n) => ({ ...n, read: true })));
      setUnreadCount(0);
      router.refresh();
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "Could not update notifications.");
    }
  }

  if (!items.length) return <p className="text-sm text-muted">No notifications yet. Updates about your account and requests appear here.</p>;

  return (
    <div>
      {problem ? <p role="alert" className="mb-3 text-sm font-medium text-red-700">{problem}</p> : null}
      <ul className="divide-y divide-line">
        {items.map((n) => (
          <li key={n.id} className="flex gap-3 py-3.5 first:pt-0 last:pb-0">
            <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.read ? "bg-line" : levelDot[n.level]}`} aria-hidden="true" />
            <div className="min-w-0 flex-1 text-sm">
              <p className={`font-semibold ${n.read ? "text-muted" : "text-ink"}`}>
                {n.title}
                {n.read ? null : <span className="sr-only"> (unread)</span>}
              </p>
              <p className="mt-0.5 line-clamp-3 whitespace-pre-line break-words text-muted">{n.body}</p>
              <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
                {formatDateTime(n.created_at)}
                {n.link ? (
                  <Link href={n.link} className="font-semibold text-brand-800 underline-offset-2 hover:underline">View</Link>
                ) : null}
                {n.read ? null : (
                  <button type="button" onClick={() => markRead(n.id)} className="font-semibold text-brand-800 underline-offset-2 hover:underline">
                    Mark as read<span className="sr-only">: {n.title}</span>
                  </button>
                )}
              </p>
            </div>
          </li>
        ))}
      </ul>
      {unreadCount > 0 ? (
        <button type="button" onClick={markAll} className="mt-4 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
          Mark all as read
        </button>
      ) : null}
    </div>
  );
}
