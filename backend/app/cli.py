"""Operator commands.

    python -m app.cli init-db
    python -m app.cli create-staff --email you@company.example --name "Full Name" --role super_admin

The password is read from an interactive prompt (or one line on stdin with
--password-stdin); it is never accepted as a command-line argument.
"""

import argparse
import asyncio
import getpass
import sys
from datetime import UTC, datetime

from .config import get_settings
from .db import connect, init_db
from .security.passwords import hash_password, password_problems
from .security.rbac import STAFF_ROLES


async def _init_db() -> None:
    settings = get_settings()
    client = connect(settings.mongodb_uri)
    try:
        await init_db(client[settings.mongodb_db])
        print(f"Collections, validators and indexes are ready in '{settings.mongodb_db}'.")
    finally:
        await client.close()


async def _create_staff(email: str, name: str, role: str, password: str) -> None:
    settings = get_settings()
    client = connect(settings.mongodb_uri)
    try:
        db = client[settings.mongodb_db]
        await init_db(db)
        email = email.strip().lower()
        if await db.users.find_one({"email": email}):
            sys.exit("An account with this email already exists.")
        now = datetime.now(UTC)
        await db.users.insert_one(
            {
                "email": email, "password_hash": hash_password(password), "full_name": name.strip(), "phone": None,
                "role": role, "status": "active",
                # The operator running this command vouches for the address.
                "email_verified": True, "email_verified_at": now,
                "organization_id": None, "last_login_at": None, "password_changed_at": now, "created_by": None,
                "created_at": now, "updated_at": now,
            }
        )
        await db.audit_logs.insert_one(
            {"action": "staff.created", "actor": None, "target": {"type": "user", "id": None}, "ip": None,
             "user_agent": "cli", "metadata": {"role": role, "via": "cli"}, "created_at": now}
        )
        print(f"Created {role} account for {email}.")
    finally:
        await client.close()


async def _seed_demo() -> None:
    from .demo_seed import seed_demo_catalogue

    settings = get_settings()
    client = connect(settings.mongodb_uri)
    try:
        db = client[settings.mongodb_db]
        await init_db(db)
        counts = await seed_demo_catalogue(db, environment=settings.environment)
        print("Demonstration catalogue loaded (replaces earlier demo records):", counts)
    finally:
        await client.close()


async def _recover_audits(retry_failed: bool = False) -> int:
    """Finish covered business changes whose audit record is still pending (app/audited.py), then run their due
    follow-ups (app/followups.py). Safe to run any time and repeatedly: it inserts each missing audit event and follow-up
    once (fixed ids) and removes its marker; each follow-up is idempotent. `retry_failed`: make follow-ups that ran out of
    attempts due again first (after fixing their cause)."""
    from . import followups
    from .audited import recover_all

    settings = get_settings()
    client = connect(settings.mongodb_uri)
    try:
        db = client[settings.mongodb_db]
        counts = await recover_all(db)
        again = await followups.retry_failed(db) if retry_failed else 0
        ran = await followups.run_due(db, settings)
        failed_total = await db.follow_ups.count_documents({"status": "failed"})
    finally:
        await client.close()
    print(f"Recovered {counts['recovered']}; refused (needs a person) {counts['invalid']}; failed (retry later) {counts['failed']}.")
    print(f"Follow-ups: {ran['done']} done, {ran['skipped']} skipped (no longer apply), {ran['retry']} to retry later, "
          f"{ran['failed']} newly failed; {failed_total} failed in total" + (f" ({again} made due again)" if retry_failed else "") + ".")
    return 1 if counts["invalid"] or counts["failed"] or ran["retry"] or failed_total else 0


async def _expire_quotations() -> None:
    from .quotations import expire_due

    settings = get_settings()
    client = connect(settings.mongodb_uri)
    try:
        total = 0
        while True:
            n = await expire_due(client[settings.mongodb_db])
            total += n
            if n == 0:
                break
        print(f"Expired {total} quotation(s).")
    finally:
        await client.close()


async def _reset_mfa(email: str) -> None:
    """Break-glass: turn off two-step sign-in for a staff account when no super administrator can sign in
    (for example after SECRET_KEY was rotated without MFA_ENCRYPTION_KEY). Needs shell access to the API host."""
    from . import audit, mfa, sessions

    settings = get_settings()
    client = connect(settings.mongodb_uri)
    try:
        db = client[settings.mongodb_db]
        user = await db.users.find_one({"email": email.strip().lower()})
        if user is None or user["role"] not in STAFF_ROLES:
            sys.exit("No staff account with that email address.")
        await mfa.disable(db, user["_id"])
        await sessions.revoke_all(db, [user["_id"]])
        await audit.record(db, "staff.mfa_reset", target_type="user", target_id=user["_id"], reason="Reset from the command line (break-glass).")
        print("Two-step sign-in reset; the user sets it up again at the next sign-in.")
    finally:
        await client.close()


async def _maintenance() -> None:
    """Scheduled housekeeping (run every 15-60 minutes): the same expiries the API also applies lazily on reads,
    then a heartbeat and the system check (app/monitoring.py)."""
    settings = get_settings()
    client = connect(settings.mongodb_uri)
    try:
        db = client[settings.mongodb_db]
        from . import audited as _audited

        await _audited.ensure_production_topology(db, settings.environment)  # P8: never run production on standalone
        from . import monitoring

        started = datetime.now(UTC)
        try:
            await _maintenance_tasks(db, settings)
        except Exception as exc:
            await monitoring.beat(db, started=started, ok=False, detail=f"{type(exc).__name__}: {exc}")
            raise
        await monitoring.beat(db, started=started, ok=True, detail="completed")
        snap = await monitoring.snapshot(db, settings)
        alerted = await monitoring.alert_if_needed(db, settings, snap)
        print(f"System check: {snap['status']}" + (f" ({len(snap['problems'])} problem(s); staff notified)" if alerted else ""))
    finally:
        await client.close()


async def _maintenance_tasks(db, settings) -> None:
    """The scheduled work itself; the caller records the heartbeat and runs the system check."""
    from . import compliance, quotations
    expired_quotes = 0
    while (n := await quotations.expire_due(db)):
        expired_quotes += n
    expired_approvals = await compliance.expire_due(db)
    print(f"Maintenance done: {expired_quotes} quotation(s) and {expired_approvals} eligibility approval(s) expired.")
    # Audit records and follow-ups still pending after an interrupted change, and follow-ups due for a retry.
    from . import audited, followups

    recovered = await audited.recover_all(db)
    ran = await followups.run_due(db, settings)
    print(f"Audit recovery: {recovered}; follow-ups: {ran}.")
    from . import receivables

    digest = await receivables.staff_digest(db, settings)
    print(f"Receivables: overdue summary sent to {digest} finance user(s)." if digest else
          "Receivables: no overdue summary (none overdue, already sent today, or RECEIVABLE_DUE_DAYS not set).")


async def _migrate_legacy_orders(apply: bool, actor_email: str | None, reason: str | None, expected: str | None) -> None:
    """Dry run (default): report what would change, validate it, render the order page from it and check the approval
    rules, and export the original. --apply changes only a record whose fingerprint matches the reviewed dry run."""
    from bson import json_util

    from . import migrations as m
    from .deps import Auth
    from .errors import ApiError
    from .orders import check_step, payment_summary
    from .routers.admin_orders import _order_detail
    from .security.rbac import Role, permissions_for

    settings = get_settings()
    client = connect(settings.mongodb_uri)
    try:
        db = client[settings.mongodb_db]
        actor = None
        if apply:
            actor = await db.users.find_one({"email": (actor_email or "").strip().lower(), "role": Role.SUPER_ADMIN.value, "status": "active"})
            if actor is None:
                sys.exit("--actor-email must be an active super administrator (the person responsible for this migration).")
            if not reason or len(reason.strip()) < 10:
                sys.exit("--reason is required (at least 10 characters).")
        legacy = [o async for o in db.orders.find({"$or": [{"approvals": {"$type": "array"}}, {"status": m.LEGACY_STATUS}]})]
        print(f"{len(legacy)} order(s) in the legacy format.")
        now = datetime.now(UTC)
        for o in legacy:
            plan = m.plan_legacy_order(o, await db.rfqs.find_one({"_id": o.get("rfq_id")}),
                                       await db.quotations.find_one({"_id": o.get("quotation_id")}))
            print(f"\n=== {plan.reference} ({plan.order_id}) version {plan.version} fingerprint {plan.fingerprint}")
            if not plan.safe:
                print("STOP: cannot be mapped safely:")
                for issue in plan.issues:
                    print(f"  - {issue}")
                continue
            if not apply:
                backup = m.write_backup(o, plan.reference, now)
                doc = m.proposed_document(o, plan, actor_id=None, reason="(given when applied)", backup="(written when applied)", now=now)
                proposed = m.write_backup(doc, plan.reference, now, suffix="proposed")
                print(f"Original exported to   {backup}")
                print(f"Proposed record (dry)  {proposed}")
                print("\nChanged fields (old -> new):")
                for name, new in plan.changes.items():
                    old = json_util.dumps(plan.original[name], json_options=m.JSON) if name in o else "(field absent)"
                    print(f"  {name}:\n    old: {old}\n    new: {json_util.dumps(new, json_options=m.JSON)}")
                for name in plan.removals:
                    print(f"  {name}:\n    old: {json_util.dumps(o[name], json_options=m.JSON)}\n    new: (removed; kept in migration.original)")
                print(f"  version: {o['version']} -> {doc['version']}; a 'migration' block records who, when, why and the original values.")
                print("\nNotes:")
                for n in plan.notes:
                    print(f"  - {n}")
                print("\nChecks on the proposed record (nothing written):")
                print(f"  orders schema ($jsonSchema, strict): {'passes' if await m.validate(db, doc) else 'FAILS'}")
                boss = await db.users.find_one({"role": Role.SUPER_ADMIN.value, "status": "active"})
                view = await _order_detail(db, doc, Auth(user=boss, session={}, permissions=permissions_for(Role.SUPER_ADMIN)))
                print(f"  order page data builds: status {view['status']!r}, approvals "
                      f"{ {k: bool(v) for k, v in doc['approvals'].items()} }, actions {view['allowed_actions']}")
                given_by = [a["by"] for a in doc["approvals"].values() if a]
                inv = await db.users.find_one({"role": Role.INVENTORY_ADMIN.value, "status": "active", "_id": {"$nin": given_by}})
                rules = []
                for label, step, user_id, role in (("inventory admin gives the inventory step", "inventory", inv["_id"], Role.INVENTORY_ADMIN),
                                                   ("a previous approver gives the inventory step", "inventory", given_by[0], Role.SUPER_ADMIN),
                                                   ("finance step before inventory", "finance", inv["_id"], Role.FINANCE_ADMIN)):
                    try:
                        check_step(doc, step, user_id, permissions_for(role))
                        rules.append(f"{label}: allowed")
                    except ApiError as e:
                        rules.append(f"{label}: refused ({e.code})")
                for r in rules:
                    print(f"  {r}")
                _print_payment_evidence(doc, await payment_summary(db, doc))
                continue
            if expected != plan.fingerprint:
                sys.exit(f"{plan.reference}: fingerprint {plan.fingerprint} does not match --fingerprint {expected}; review a new dry run first.")
            updated = await m.apply(db, o, plan, actor, reason.strip(), now)
            print(f"Migrated: status {updated['status']}, version {updated['version']}, backup {updated['migration']['backup']}.")
    finally:
        await client.close()


def _print_payment_evidence(doc: dict, live: dict) -> None:
    """The payment calculation for a proposed order and how the dispatch check would judge it (pure; nothing written)."""
    from decimal import Decimal

    from . import money
    from .orders import summarize_payments

    sched = doc.get("payment_schedule")
    if not sched:
        return
    code = doc["currency"]
    total, advance, balance = (money.from_bson(sched[k]) for k in ("basis_total", "advance_amount", "balance_amount"))
    print("\nPayment calculation (from the confirmed order total):")
    print(f"  total {money.money_str(total, code)} {code}")
    print(f"  advance {sched['advance_percent']}%: {money.money_str(total, code)} x {sched['advance_percent']}/100 = "
          f"{total * sched['advance_percent'] / 100} -> {money.money_str(advance, code)} (rounded half up to the cent), due {sched['advance_due']}")
    print(f"  balance {sched['balance_percent']}%: total - advance = {money.money_str(balance, code)}, due {sched['balance_due']}")
    print(f"  check: advance + balance = {money.money_str(advance + balance, code)} ({'equals' if advance + balance == total else 'DIFFERS FROM'} the total)")
    print("\nDispatch check (verified payments must reach the advance; the same rule the shipment dispatch API applies):")
    print(f"  now, from the payments recorded for this order: verified {live['verified']}, pending {live['pending']} -> "
          f"{'allowed' if live['prepayment_met'] else 'BLOCKED'}; balance {live['schedule']['balance_status']}")
    cent = Decimal("0.01")
    for label, verified, pending in (("advance reported but not yet verified", Decimal(0), advance),
                                     ("verified one cent short of the advance", advance - cent, cent),
                                     ("advance verified in full", advance, Decimal(0)),
                                     ("advance and balance verified", total, Decimal(0))):
        s = summarize_payments(doc, verified, pending)
        print(f"  {label}: verified {s['verified']}, pending {s['pending']} -> dispatch {'allowed' if s['prepayment_met'] else 'BLOCKED'}; "
              f"advance outstanding {s['schedule']['advance_outstanding']}, balance outstanding {s['schedule']['balance_outstanding']} "
              f"({s['schedule']['balance_status']})")


async def _backup_manifest(out: str) -> None:
    """Manifest (counts, content hashes, index names) of the configured database: keep it with the backup archive."""
    from . import backup_verify

    settings = get_settings()
    client = connect(settings.mongodb_uri)
    try:
        text = backup_verify.dumps(await backup_verify.manifest(client[settings.mongodb_db]))
    finally:
        await client.close()
    if out == "-":
        print(text)
    else:
        with open(out, "x", encoding="utf-8") as fh:  # never overwrite an earlier manifest
            print(text, file=fh)
        print(f"Manifest written: {out}")


async def _verify_restore(manifest_path: str, database: str) -> int:
    """Compare a restored copy with the backup's manifest. Read-only; refuses the live database."""
    import json

    from . import backup_verify

    settings = get_settings()
    with open(manifest_path, encoding="utf-8") as fh:
        expected = json.load(fh)
    client = connect(settings.mongodb_uri)
    try:
        problems = await backup_verify.verify(client[database], expected, live_db_name=settings.mongodb_db)
    except backup_verify.RestoreTargetError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    finally:
        await client.close()
    total = sum(c["count"] for c in expected["collections"].values())
    if problems:
        print(f"Restore verification FAILED for '{database}' against the backup of '{expected['database']}' ({expected['taken_at']}):")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"Restore verified: '{database}' matches the backup of '{expected['database']}' taken {expected['taken_at']} "
          f"({len(expected['collections'])} collections, {total} documents, identical content and indexes).")
    return 0


def read_password_line(stream) -> str:
    """One line from stdin, without the line ending or the byte-order mark that
    Windows PowerShell 5.1 adds when piping text into a program."""
    return stream.readline().rstrip("\r\n").lstrip("﻿")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="Create collections, validation schemas and indexes")
    sub.add_parser("seed-demo-catalogue", help="Load clearly labelled demonstration products and batches (not in production)")
    recover = sub.add_parser("recover-audits", help="Write audit records and run follow-ups still pending after an interrupted change "
                                                    "(safe to repeat)")
    recover.add_argument("--retry-failed", action="store_true", help="Also retry follow-ups that ran out of attempts (fix the cause first)")
    sub.add_parser("expire-quotations", help="Mark quotations past their validity as expired (run daily from a scheduler)")
    reset = sub.add_parser("reset-mfa", help="Turn off two-step sign-in for a staff account (break-glass; audited)")
    reset.add_argument("--email", required=True)
    sub.add_parser("maintenance", help="Expire quotations and eligibility approvals that are past their dates (run from a scheduler)")
    migrate = sub.add_parser("migrate-legacy-orders", help="Convert orders saved in the legacy format (dry run unless --apply)")
    migrate.add_argument("--apply", action="store_true", help="Change the records (after reviewing a dry run)")
    migrate.add_argument("--actor-email", help="Active super administrator responsible for the migration (with --apply)")
    migrate.add_argument("--reason", help="Why the migration is run; stored in the audit log (with --apply)")
    migrate.add_argument("--fingerprint", help="Fingerprint printed by the reviewed dry run (with --apply)")
    role = sub.add_parser("db-role", help="Print the least-privilege createRole command for the API's database user (audit log append-only)")
    role.add_argument("--db", help="Database name (default: MONGODB_DB)")
    bm = sub.add_parser("backup-manifest", help="Counts, content hashes and indexes of the database, to keep with a backup (read-only)")
    bm.add_argument("--out", required=True, help="File to create (never overwritten), or - for standard output")
    vr = sub.add_parser("verify-restore", help="Check a restored copy against a backup manifest (read-only; refuses the live database)")
    vr.add_argument("--manifest", required=True)
    vr.add_argument("--db", required=True, help="Name of the separately restored database, never the live one")
    staff = sub.add_parser("create-staff", help="Create a staff account (use super_admin for the first one)")
    staff.add_argument("--email", required=True)
    staff.add_argument("--name", required=True)
    staff.add_argument("--role", required=True, choices=sorted(STAFF_ROLES))
    staff.add_argument("--password-stdin", action="store_true", help="Read the password from one line on stdin")
    args = parser.parse_args()

    if args.command == "init-db":
        asyncio.run(_init_db())
        return
    if args.command == "seed-demo-catalogue":
        asyncio.run(_seed_demo())
        return
    if args.command == "recover-audits":
        sys.exit(asyncio.run(_recover_audits(args.retry_failed)))
    if args.command == "expire-quotations":
        asyncio.run(_expire_quotations())
        return
    if args.command == "reset-mfa":
        asyncio.run(_reset_mfa(args.email))
        return
    if args.command == "maintenance":
        asyncio.run(_maintenance())
        return
    if args.command == "db-role":
        import json

        from . import db_roles

        print(json.dumps(db_roles.create_role_command(args.db or get_settings().mongodb_db), indent=2))
        return
    if args.command == "backup-manifest":
        asyncio.run(_backup_manifest(args.out))
        return
    if args.command == "verify-restore":
        sys.exit(asyncio.run(_verify_restore(args.manifest, args.db)))
    if args.command == "migrate-legacy-orders":
        asyncio.run(_migrate_legacy_orders(args.apply, args.actor_email, args.reason, args.fingerprint))
        return
    if args.password_stdin:
        password = read_password_line(sys.stdin)
    else:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            sys.exit("Passwords do not match.")
    problems = password_problems(password, email=args.email, full_name=args.name)
    if problems:
        sys.exit(" ".join(problems))
    asyncio.run(_create_staff(args.email, args.name, args.role, password))


if __name__ == "__main__":
    main()
