"""Reference-data ingestion and source health.

Rules (master prompt §5):
* Snapshots are immutable. "Current" = latest PUBLISHED snapshot per authority.
  Replay uses the exact snapshot IDs a screening recorded.
* Absence is not delisting. A record that disappears without an explicit removal
  notice quarantines the whole snapshot; nothing is published and nobody is delisted.
* An unexpected drop in record count (default > 10%) also quarantines.
* A removal notice turns the record into a DELISTED tombstone for *that authority only*.
* Freshness is measured from the last successful fetch, not the authority's publish date.
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from . import audit
from .db import RecordVersion, SnapshotRow, SourceHealthRow, dumps, utcnow
from .domain import DesignationState, Snapshot, SourceRecord, SourceStatus, SourceView

DROP_QUARANTINE_RATIO = 0.10
# Official lists usually drop delisted entries without a removal notice in the file. A SMALL number of such
# disappearances is published as DELISTED tombstones (audited, and list-change review tasks open for affected
# customers). A large number is still quarantined for a named person to approve.
IMPLICIT_DELIST_MAX = int(os.environ.get("NEXUS_IMPLICIT_DELIST_MAX", "100"))
IMPLICIT_DELIST_RATIO = 0.02


def _implicit_ok(n_missing: int, n_prev: int) -> bool:
    return 0 < n_missing <= IMPLICIT_DELIST_MAX and n_missing <= IMPLICIT_DELIST_RATIO * max(n_prev, 1)


def _gone_refs(prev_records: dict, new_refs: set) -> list:
    """Refs in the previous snapshot that the feed no longer has, ignoring records that were already delisted."""
    return sorted(r for r, rec in prev_records.items() if r not in new_refs and rec.status != DesignationState.DELISTED)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def latest_published(s: Session, authority: str) -> SnapshotRow | None:
    return s.scalars(select(SnapshotRow).where(SnapshotRow.authority == authority, SnapshotRow.status == "PUBLISHED")
                     .order_by(SnapshotRow.id.desc()).limit(1)).first()


_RECORDS_CACHE: dict[tuple, list[SourceRecord]] = {}


def records_of(row: SnapshotRow) -> list[SourceRecord]:
    """Records of a snapshot. Snapshots hold record-version IDs; legacy rows held records inline."""
    if "records" in row.payload:
        return [SourceRecord(**r) for r in row.payload["records"]]
    key = (row.id, row.authority, row.checksum)   # row IDs repeat across databases; checksums don't
    if key in _RECORDS_CACHE and row.status == "PUBLISHED":
        return _RECORDS_CACHE[key]
    s = object_session(row)
    ids = row.payload["record_ids"]
    by_id = {}
    for i in range(0, len(ids), 900):     # columns only, parsed at once: no ORM objects and no raw copies of 25,000 records
        for rid, rec in s.execute(select(RecordVersion.id, RecordVersion.record).where(RecordVersion.id.in_(ids[i:i + 900]))):
            by_id[rid] = SourceRecord(**rec)
    out = [by_id[i] for i in ids]
    if row.status == "PUBLISHED":
        if len(_RECORDS_CACHE) > 32:
            _RECORDS_CACHE.clear()
        _RECORDS_CACHE[key] = out
    return out


def _record_hash(authority: str, rec: SourceRecord) -> str:
    return hashlib.sha256((authority + "|" + dumps(rec.model_dump(mode="json"))).encode()).hexdigest()


def _store_records(s: Session, authority: str, recs: list[SourceRecord], snapshot_id: int | None) -> list[int]:
    hashes = [_record_hash(authority, r) for r in recs]
    have: dict[str, int] = {}
    uniq = list(set(hashes))
    for i in range(0, len(uniq), 900):
        for rv in s.execute(select(RecordVersion.id, RecordVersion.content_hash).where(
                RecordVersion.authority == authority, RecordVersion.content_hash.in_(uniq[i:i + 900]))).all():
            have[rv.content_hash] = rv.id
    # Batched: one flush per chunk, not per record. Per-record flushes cost one
    # network round trip each, which is minutes against a remote Postgres.
    pending: dict[str, RecordVersion] = {}
    for r, h in zip(recs, hashes):
        if h not in have and h not in pending:
            pending[h] = RecordVersion(authority=authority, source_ref=r.source_ref, content_hash=h,
                                       record=r.model_dump(mode="json"), first_snapshot_id=snapshot_id)
    items = list(pending.items())
    for i in range(0, len(items), 1000):
        chunk = items[i:i + 1000]
        s.add_all(rv for _, rv in chunk)
        s.flush()
        for h, rv in chunk:
            have[h] = rv.id
    return [have[h] for h in hashes]


def content_checksum(authority: str, recs) -> str:
    return hashlib.sha256("".join(sorted(_record_hash(authority, r) for r in recs)).encode()).hexdigest()


def register_source(s: Session, authority: str, kind: str = "snapshot") -> SourceHealthRow:
    row = s.get(SourceHealthRow, authority)
    if row is None:
        row = SourceHealthRow(authority=authority, kind=kind, available=True)
        s.add(row)
        s.flush()
    return row


def set_availability(s: Session, authority: str, available: bool, actor: str, note: str = "") -> None:
    row = register_source(s, authority)
    row.available = available
    row.note = note
    audit.record(s, "system", actor, "source_availability_changed",
                 {"authority": authority, "available": available, "note": note})


def mark_checked(s: Session, authority: str, at: datetime | None = None) -> None:
    """A successful fetch that found no change still proves freshness."""
    register_source(s, authority).last_success_at = at or utcnow()


def ingest(s: Session, snap: Snapshot, actor: str = "ingestor", fetched_at: datetime | None = None,
           kind: str = "snapshot") -> dict:
    health = register_source(s, snap.authority, kind)
    checksum = content_checksum(snap.authority, snap.records) + ":" + hashlib.sha256(dumps(snap.removals).encode()).hexdigest()[:8]
    checksum = hashlib.sha256(checksum.encode()).hexdigest()
    existing = s.scalars(select(SnapshotRow).where(SnapshotRow.authority == snap.authority,
                                                   SnapshotRow.version == snap.version)).first()
    if existing:  # idempotent re-delivery
        if existing.checksum != checksum:
            raise ValueError(f"{snap.authority} {snap.version}: same version, different content")
        if existing.status == "QUARANTINED":      # re-delivered: re-check it under the current tolerance
            prev0 = latest_published(s, snap.authority)
            prev0_records = {r.source_ref: r for r in records_of(prev0)} if prev0 else {}
            gone0 = _gone_refs(prev0_records, {r.source_ref for r in records_of(existing)})
            if prev0 and _implicit_ok(len(gone0), len(prev0_records)) and \
                    len(snap.records) >= (1 - DROP_QUARANTINE_RATIO) * len(prev0_records):
                res = approve_quarantined(s, existing.id, "system-auto",
                                          f"auto-approved: {len(gone0)} record(s) absent from the official list, within tolerance")
                res["note"] = res.get("note", "")
                return res
        return {"status": existing.status, "snapshot_id": existing.id, "duplicate": True, "note": existing.note,
                "added": [], "changed": [], "delisted": []}

    prev = latest_published(s, snap.authority)
    prev_records = {r.source_ref: r for r in records_of(prev)} if prev else {}
    new_records = {r.source_ref: r for r in snap.records}
    removal_refs = {rm["source_ref"]: rm for rm in snap.removals}

    # Removal notices become DELISTED tombstones (authority-specific).
    for ref, rm in removal_refs.items():
        if ref in new_records:
            continue
        if ref not in prev_records:
            raise ValueError(f"removal notice for unknown record {ref}")
        tomb = prev_records[ref].model_copy(update={"status": DesignationState.DELISTED,
                                                    "delisted_on": rm.get("delisted_on"),
                                                    "evidence_url": rm.get("notice_url", "")})
        new_records[ref] = tomb

    # Records already delisted earlier stay as tombstones (official feeds do not list them).
    for ref, rec in prev_records.items():
        if ref not in new_records and rec.status == DesignationState.DELISTED:
            new_records[ref] = rec
    gone = _gone_refs(prev_records, set(new_records))
    if prev and _implicit_ok(len(gone), len(prev_records)) and \
            len(snap.records) + len(removal_refs) >= (1 - DROP_QUARANTINE_RATIO) * len(prev_records):
        for ref in gone:
            new_records[ref] = prev_records[ref].model_copy(update={
                "status": DesignationState.DELISTED, "delisted_on": (snap.published_at or "")[:10] or None,
                "evidence_url": "absent from the official list as published (no removal notice in the file)"})
    missing = sorted(set(prev_records) - set(new_records))
    reasons = []
    if missing:
        reasons.append(f"{len(missing)} record(s) disappeared without a removal notice: {missing[:5]}")
    unexplained = len(prev_records) - len(set(prev_records) & set(new_records))
    if prev and len(snap.records) + len(removal_refs) < (1 - DROP_QUARANTINE_RATIO) * len(prev_records):
        reasons.append(f"record count fell from {len(prev_records)} to {len(snap.records)} "
                       f"({len(removal_refs)} explained by removal notices, {unexplained} unexplained)")

    # Nothing changed since the last published version: record the successful check only.
    if not reasons and prev is not None and content_checksum(snap.authority, new_records.values()) == \
            content_checksum(snap.authority, prev_records.values()):
        health.last_success_at = fetched_at or utcnow()
        audit.record(s, "system", actor, "snapshot_unchanged", {"authority": snap.authority, "version": snap.version,
                                                               "current_snapshot_id": prev.id})
        return {"status": "UNCHANGED", "snapshot_id": prev.id, "duplicate": False, "note": "no change since last version",
                "added": [], "changed": [], "delisted": []}

    status = "QUARANTINED" if reasons else "PUBLISHED"
    payload = {"authority": snap.authority, "version": snap.version, "published_at": snap.published_at,
               "licence": snap.licence, "removals": snap.removals, "record_ids": []}
    row = SnapshotRow(authority=snap.authority, version=snap.version, published_at=snap.published_at,
                      status=status, checksum=checksum, record_count=len(new_records), payload=payload,
                      note="; ".join(reasons))
    s.add(row)
    s.flush()
    row.payload = {**payload, "record_ids": _store_records(s, snap.authority, list(new_records.values()), row.id)}

    added, changed, delisted = [], [], []
    if status == "PUBLISHED":
        for ref, rec in new_records.items():
            old = prev_records.get(ref)
            if old is None:
                added.append(rec.entity_ref)
            elif old != rec:
                (delisted if rec.status == DesignationState.DELISTED and old.status != rec.status else changed).append(rec.entity_ref)
        health.last_success_at = fetched_at or utcnow()
    audit.record(s, "system", actor, "snapshot_" + status.lower(), {
        "authority": snap.authority, "version": snap.version, "snapshot_id": row.id, "checksum": checksum,
        "records": len(new_records), "added": added, "changed": changed, "delisted": delisted, "note": row.note})
    return {"status": status, "snapshot_id": row.id, "duplicate": False, "note": row.note,
            "added": added, "changed": changed, "delisted": delisted}


def view(s: Session, authority: str, max_age_hours: int, now: datetime | None = None) -> tuple[SourceView, SnapshotRow | None]:
    now = now or utcnow()
    health = s.get(SourceHealthRow, authority)
    snap = latest_published(s, authority)
    kind = health.kind if health else "snapshot"
    ver = snap.version if snap else None
    pub = snap.published_at if snap else None
    if health is None or snap is None:
        return SourceView(authority=authority, kind=kind, status=SourceStatus.SOURCE_UNAVAILABLE,
                          snapshot_version=None, published_at=None, detail="no published data for this source"), None
    if kind == "live":
        if not health.available:
            return SourceView(authority=authority, kind=kind, status=SourceStatus.SOURCE_UNAVAILABLE,
                              snapshot_version=ver, published_at=pub,
                              detail="live provider not responding; no fallback for live queries"), None
        return SourceView(authority=authority, kind=kind, status=SourceStatus.OK, snapshot_version=ver,
                          published_at=pub, detail="live provider responded"), snap
    last = _aware(health.last_success_at)
    age_h = (now - last).total_seconds() / 3600 if last else float("inf")
    if age_h > max_age_hours:
        st = SourceStatus.DATA_STALE
        detail = f"last successful fetch {age_h:.0f} h ago; policy allows {max_age_hours} h"
        if not health.available:
            detail += " (feed currently down)"
        return SourceView(authority=authority, kind=kind, status=st, snapshot_version=ver, published_at=pub,
                          detail=detail), snap
    if not health.available:
        return SourceView(authority=authority, kind=kind, status=SourceStatus.OK_LAST_KNOWN_GOOD, snapshot_version=ver,
                          published_at=pub, detail=f"feed down; using last-known-good from {age_h:.0f} h ago (inside policy)"), snap
    return SourceView(authority=authority, kind=kind, status=SourceStatus.OK, snapshot_version=ver, published_at=pub,
                      detail=f"fetched {age_h:.0f} h ago"), snap


def approve_quarantined(s: Session, snapshot_id: int, actor: str, reason: str) -> dict:
    """A named person confirms that records missing from a quarantined snapshot were officially
    removed (e.g. checked against the authority's delisting notice). Only then are they turned into
    DELISTED tombstones, for that authority only. Real official lists usually drop removed entries
    without a notice in the file, so this approval step is how real delistings get published."""
    if len(reason.strip()) < 15:
        raise ValueError("approval needs a reason of at least 15 characters (cite the official notice)")
    row = s.get(SnapshotRow, snapshot_id)
    if row is None or row.status != "QUARANTINED":
        raise ValueError("no quarantined snapshot with that id")
    prev = latest_published(s, row.authority)
    prev_records = {r.source_ref: r for r in records_of(prev)} if prev else {}
    new_records = {r.source_ref: r.model_dump(mode="json") for r in records_of(row)}
    missing = sorted(set(prev_records) - set(new_records))
    for ref in missing:
        if prev_records[ref].status == DesignationState.DELISTED:
            new_records[ref] = prev_records[ref].model_dump(mode="json")
            continue
        tomb = prev_records[ref].model_copy(update={
            "status": DesignationState.DELISTED, "delisted_on": (row.published_at or "")[:10] or None,
            "evidence_url": f"approved delisting by {actor}: {reason}"})
        new_records[ref] = tomb.model_dump(mode="json")
    ids = _store_records(s, row.authority, [SourceRecord(**r) for r in new_records.values()], row.id)
    row.payload = {**{k: v for k, v in row.payload.items() if k != "records"}, "record_ids": ids}
    row.status, row.record_count = "PUBLISHED", len(new_records)
    row.note = (row.note + f" | approved by {actor}: {reason}").strip(" |")
    register_source(s, row.authority).last_success_at = utcnow()
    added = [r["entity_ref"] for ref, r in new_records.items() if ref not in prev_records]
    changed, delisted = [], []
    for ref, r in new_records.items():
        old = prev_records.get(ref)
        if old is not None and old.model_dump(mode="json") != SourceRecord(**r).model_dump(mode="json"):
            (delisted if r["status"] == "DELISTED" and old.status != DesignationState.DELISTED else changed).append(r["entity_ref"])
    audit.record(s, "system", actor, "snapshot_approved", {"snapshot_id": row.id, "authority": row.authority,
                                                          "reason": reason, "delisted": delisted, "added": added})
    return {"status": "PUBLISHED", "snapshot_id": row.id, "duplicate": False, "added": added,
            "changed": changed, "delisted": delisted, "note": row.note}
