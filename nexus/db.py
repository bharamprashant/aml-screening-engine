"""Persistence (SQLAlchemy 2). SQLite locally and in CI; PostgreSQL via Docker Compose.

Two kinds of data, kept apart (master prompt §4):
* Reference intelligence (snapshots, source health): shared, not tenant data.
* Tenant data (customers, screenings, cases, suppressions, audit): every query is
  scoped by tenant_id in code (see `scoped`). Postgres row-level security is M2.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint,
                        create_engine, select)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON, list: JSON}


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    hmac_key_hex: Mapped[str] = mapped_column(String(128))
    policy: Mapped[dict] = mapped_column(JSON)


class ApiKey(Base):
    __tablename__ = "api_keys"
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    user: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20))   # analyst | reviewer | mlro | auditor | admin


class SnapshotRow(Base):
    __tablename__ = "snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authority: Mapped[str] = mapped_column(String(32), index=True)
    version: Mapped[str] = mapped_column(String(64))
    published_at: Mapped[str] = mapped_column(String(40))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(20))          # PUBLISHED | QUARANTINED
    checksum: Mapped[str] = mapped_column(String(64))
    record_count: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("authority", "version"),)


class RecordVersion(Base):
    """One version of one listing, stored once. Snapshots point at record versions, so a
    daily download that changes ten entries adds ten rows, not a full copy of the list."""
    __tablename__ = "record_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authority: Mapped[str] = mapped_column(String(32), index=True)
    source_ref: Mapped[str] = mapped_column(String(128), index=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    record: Mapped[dict] = mapped_column(JSON)
    first_snapshot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    __table_args__ = (UniqueConstraint("authority", "content_hash"),)


class SourceHealthRow(Base):
    __tablename__ = "source_health"
    authority: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))             # snapshot | live
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # last successful fetch/check
    note: Mapped[str] = mapped_column(Text, default="")


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_ref: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(300))
    dob: Mapped[str | None] = mapped_column(String(10), nullable=True)
    nationality: Mapped[str | None] = mapped_column(String(2), nullable=True)
    identifiers: Mapped[list] = mapped_column(JSON, default=list)  # [{type, issuer, masked, bidx, verified, valid, kind}]
    dob_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    monitored: Mapped[bool] = mapped_column(Boolean, default=True)
    fingerprint: Mapped[str] = mapped_column(String(32))
    __table_args__ = (UniqueConstraint("tenant_id", "customer_ref"),)


class Screening(Base):
    __tablename__ = "screenings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_id: Mapped[int] = mapped_column(Integer, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    trigger: Mapped[str] = mapped_column(String(32))          # onboarding | list_change | retry | replay
    job_health: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(32))
    policy_version: Mapped[str] = mapped_column(String(12))
    policy: Mapped[dict] = mapped_column(JSON)
    snapshot_ids: Mapped[dict] = mapped_column(JSON)          # authority -> snapshot row id used
    result: Mapped[dict] = mapped_column(JSON)
    engine_version: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)


class Case(Base):
    __tablename__ = "cases"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    screening_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(20))             # SCREENING_ALERT | LIST_CHANGE
    status: Mapped[str] = mapped_column(String(30))           # OPEN | PENDING_SECOND_REVIEW | CLOSED | ESCALATED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    items: Mapped[list] = mapped_column(JSON)                 # per candidate: entity_ref, state, decisions[]
    note: Mapped[str] = mapped_column(Text, default="")


class FilingReport(Base):
    """A suspicious-activity report drafted from a case. SIMULATION ONLY: nothing is ever sent to an authority;
    'submitting' produces a clearly labelled mock receipt (see nexus/reports.py)."""
    __tablename__ = "filing_reports"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    case_id: Mapped[str] = mapped_column(String(16), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    report_type: Mapped[str] = mapped_column(String(30))        # SUSPICIOUS_ACTIVITY | CONTINUING_ACTIVITY
    status: Mapped[str] = mapped_column(String(24), index=True)  # DRAFT | APPROVED | SUBMITTED_MOCK
    destination: Mapped[str] = mapped_column(String(30))
    narrative: Mapped[str] = mapped_column(Text, default="")
    fields: Mapped[dict] = mapped_column(JSON)
    drafted_by: Mapped[str] = mapped_column(String(100))
    approvals: Mapped[list] = mapped_column(JSON)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    receipt: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    prior_report_id: Mapped[str | None] = mapped_column(String(16), nullable=True)


class Suppression(Base):
    __tablename__ = "suppressions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_id: Mapped[int] = mapped_column(Integer, index=True)
    entity_ref: Mapped[str] = mapped_column(String(64))
    customer_fp: Mapped[str] = mapped_column(String(32))
    designation_fp: Mapped[str] = mapped_column(String(32))
    policy_version: Mapped[str] = mapped_column(String(12))
    case_id: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_reason: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)  # "system" for reference-data events
    ts: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(100))
    event: Mapped[str] = mapped_column(String(50))
    data: Mapped[dict] = mapped_column(JSON)
    prev: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


def normalise_url(url: str) -> str:
    """Accept the plain URLs hosts hand out (Neon, Render, Heroku-style).

    `postgres://` and `postgresql://` would make SQLAlchemy look for psycopg2,
    which we don't ship, so both are pointed at psycopg 3. Remote Postgres
    hosts get `sslmode=require` unless the URL already sets an sslmode.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
            break
    if url.startswith("postgresql+psycopg://") and "sslmode=" not in url:
        host = url.split("@", 1)[-1].split("/", 1)[0].split(":", 1)[0]
        if host not in ("localhost", "127.0.0.1", "postgres", "db", ""):
            url += ("&" if "?" in url else "?") + "sslmode=require"
    return url


def make_engine(url: str | None = None):
    url = normalise_url(url or os.environ.get("NEXUS_DATABASE_URL", "sqlite:///./nexus.db"))
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    if url.startswith("postgresql"):
        kwargs["pool_pre_ping"] = True  # Neon closes idle connections
    engine = create_engine(url, future=True, **kwargs)
    Base.metadata.create_all(engine)
    return engine


def make_sessionmaker(engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False, future=True)


def scoped(model, tenant_id: str):
    """Every tenant-data query starts here, so tenant scope can't be forgotten."""
    return select(model).where(model.tenant_id == tenant_id)


def dumps(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


class FraudApplication(Base):
    """One assessed application. Only blind indexes and coarse attributes are stored: no names, no raw identifiers."""
    __tablename__ = "fraud_applications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    ref: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    entity_type: Mapped[str] = mapped_column(String(20), default="person")
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    company_age_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ids: Mapped[dict] = mapped_column(JSON)                      # kind -> [tenant-keyed blind indexes]
    status: Mapped[str] = mapped_column(String(20), default="OPEN")   # OPEN | CONFIRMED_FRAUD | CLEARED
    score: Mapped[int] = mapped_column(Integer, default=0)
    band: Mapped[str] = mapped_column(String(10), default="CLEAR")
    group_ids: Mapped[dict] = mapped_column(JSON, default=dict)  # group id -> {kind: [group-keyed indexes]} for contributing later
    __table_args__ = (UniqueConstraint("tenant_id", "ref"),)


class FraudGroupMember(Base):
    __tablename__ = "fraud_group_members"
    group_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)


class FraudMarker(Base):
    """A confirmed-fraud identifier shared inside a closed group. Group-keyed blind index only."""
    __tablename__ = "fraud_markers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    idx: Mapped[str] = mapped_column(String(64), index=True)
    reason: Mapped[str] = mapped_column(String(40))           # CONFIRMED_FRAUD | MULE_ACCOUNT | SYNTHETIC_IDENTITY | ACCOUNT_TAKEOVER
    contributor: Mapped[str] = mapped_column(String(64))      # tenant id; never shown to other members
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12), default="ACTIVE")   # ACTIVE | DISPUTED | WITHDRAWN
    dispute_note: Mapped[str] = mapped_column(Text, default="")


# ---------------------------------------------------------------- transaction monitoring (Nexus Monitor)

class TmTransaction(Base):
    """One revision of one transaction event. Revisions are never edited: a correction or reversal is a new row."""
    __tablename__ = "tm_transactions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    event_id: Mapped[str] = mapped_column(String(100), index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(12), default="ACCEPTED")     # ACCEPTED | CORRECTED | REVERSED
    customer_ref: Mapped[str] = mapped_column(String(64), index=True)
    direction: Mapped[str] = mapped_column(String(3))
    amount: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3))
    booked_at: Mapped[str] = mapped_column(String(24))
    counterparty_idx: Mapped[str | None] = mapped_column(String(64), nullable=True)   # tenant-keyed blind index
    counterparty_masked: Mapped[str | None] = mapped_column(String(80), nullable=True)
    counterparty_country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    channel: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tx_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    props: Mapped[list] = mapped_column(JSON, default=list)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    content_hash: Mapped[str] = mapped_column(String(64))
    ingestion_id: Mapped[str] = mapped_column(String(36))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reason: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("tenant_id", "event_id", "revision"),)


class TmIngestion(Base):
    __tablename__ = "tm_ingestions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20), default="single")      # single | batch | correction | reversal
    counts: Mapped[dict] = mapped_column(JSON)
    rejections: Mapped[list] = mapped_column(JSON, default=list)


class TmRule(Base):
    __tablename__ = "tm_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    rule_key: Mapped[str] = mapped_column(String(60), index=True)
    version: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(10))                      # DRAFT | SHADOW | ACTIVE | RETIRED
    definition: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(100))
    approved_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    history: Mapped[list] = mapped_column(JSON, default=list)          # [{ts, actor, from, to, reason}]
    __table_args__ = (UniqueConstraint("tenant_id", "rule_key", "version"),)


class TmRun(Base):
    """One evaluation of one customer, with exactly the inputs and rule versions used, so it can be replayed."""
    __tablename__ = "tm_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_ref: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    score: Mapped[int] = mapped_column(Integer)
    band: Mapped[str] = mapped_column(String(12))
    inputs: Mapped[list] = mapped_column(JSON)                          # [[event_id, revision], ...]
    rules: Mapped[list] = mapped_column(JSON)                           # full definitions with _version/_mode
    result: Mapped[dict] = mapped_column(JSON)
    case_id: Mapped[str | None] = mapped_column(String(16), nullable=True)


class TmCase(Base):
    """One case per customer. Several runs can add evidence to it. Closing needs two different people."""
    __tablename__ = "tm_cases"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_ref: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(30))                    # OPEN | PENDING_SECOND_REVIEW | CLOSED | ESCALATED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    run_ids: Mapped[list] = mapped_column(JSON, default=list)
    decisions: Mapped[list] = mapped_column(JSON, default=list)        # [{user, role, action, reason, ts}]
