"""P8: restore verification. Uses only the isolated test database and a throwaway copy of it (dropped afterwards);
never the development or live database. mongodump/mongorestore are not installed on this machine, so the copy is made
document by document with the exact BSON bytes and the same indexes, which is what a faithful restore produces."""

import pytest
from bson.codec_options import CodecOptions
from bson.raw_bson import RawBSONDocument

from app import backup_verify

from .test_orders import create_order, flow  # noqa: F401  (fixture)
from .test_portal import catalogue  # noqa: F401  (fixture)
from .test_rfqs import setup  # noqa: F401  (fixture)

RAW = CodecOptions(document_class=RawBSONDocument)


async def _copy(source, target) -> None:
    for name in await source.list_collection_names():
        if name.startswith("system."):
            continue
        docs = [d async for d in source.get_collection(name, codec_options=RAW).find({})]
        await target.create_collection(name)  # no validator, like mongorestore with --bypassDocumentValidation
        if docs:
            await target.get_collection(name, codec_options=RAW).insert_many(docs, ordered=True)
        async for ix in await source[name].list_indexes():
            if ix["name"] == "_id_":
                continue
            opts = {k: v for k, v in ix.items() if k not in ("v", "key", "ns")}
            await target[name].create_index(list(ix["key"].items()), **opts)


def test_restore_verification_detects_matches_and_differences(flow, h):
    create_order(flow)  # some orders, payments plan, audit events and notifications to back up
    live = h.db
    copy = live.client[f"{live.name}_restore_check"]
    expected = h.run(backup_verify.manifest, live)
    assert expected["collections"]["orders"]["count"] >= 1 and expected["collections"]["audit_logs"]["count"] >= 1
    try:
        h.run(_copy, live, copy)
        assert h.run(backup_verify.verify, copy, expected, live_db_name=live.name) == []
        # A changed document is found even though the count is the same.
        h.run(copy.orders.update_one, {}, {"$set": {"reference": "SO-TAMPERED"}})
        problems = h.run(backup_verify.verify, copy, expected, live_db_name=live.name)
        assert problems == ["orders: same count but different content (hash mismatch)"]
        # A missing document and a missing index are reported too.
        h.run(copy.audit_logs.delete_one, {})
        h.run(copy.orders.drop_indexes)
        problems = h.run(backup_verify.verify, copy, expected, live_db_name=live.name)
        assert any(p.startswith("audit_logs:") and "expected" in p for p in problems)
        assert any(p.startswith("orders: indexes") for p in problems)
    finally:
        h.run(live.client.drop_database, copy.name)
    # The live database is never a restore target, and a database that does not exist cannot be verified.
    with pytest.raises(backup_verify.RestoreTargetError, match="live database"):
        h.run(backup_verify.verify, live, expected, live_db_name=live.name)
    with pytest.raises(backup_verify.RestoreTargetError, match="does not exist"):
        h.run(backup_verify.verify, live.client[f"{live.name}_never_restored"], expected, live_db_name=live.name)


def test_the_app_database_role_covers_every_collection_and_keeps_the_audit_log_append_only(flow, h):
    """P8: the least-privilege role (app/db_roles.py) must cover every collection the application creates, or the API
    would fail under it in production. Its enforcement was rehearsed on an auth-enabled server (docs/SECURITY.md)."""
    import pathlib
    import re

    from app import db_roles

    create_order(flow)
    used = {n for n in h.run(h.db.list_collection_names) if not n.startswith("system.")}
    assert used - set(db_roles.collections()) == set()
    privileges = {p["resource"]["collection"]: set(p["actions"]) for p in db_roles.privileges("x")}
    assert privileges["audit_logs"] == {"find", "insert", "listIndexes"}
    assert privileges["orders"] >= {"find", "insert", "update", "remove"}
    # No application code updates, replaces or deletes audit records.
    mutation = re.compile(r"audit_logs[\"'\]]*\.(update|replace|delete|find_one_and|bulk_write|drop)")
    offenders = [str(p) for p in pathlib.Path("app").rglob("*.py") if mutation.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
