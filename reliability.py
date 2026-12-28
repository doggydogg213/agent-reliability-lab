"""A deterministic boundary for untrusted agent-generated booking proposals."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
import sqlite3


@dataclass(frozen=True)
class Decision:
    status: str
    reason: str
    booking_id: int | None = None


@dataclass(frozen=True)
class Actor:
    """Trusted execution context; never construct this from the model's output."""
    subject: str
    tenant: str
    permissions: frozenset[str]


def initialize(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS bookings (
        id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, request_id TEXT NOT NULL,
        fingerprint TEXT NOT NULL, starts_at TEXT NOT NULL,
        UNIQUE(tenant, request_id))""")
    conn.commit()


def book(conn: sqlite3.Connection, actor: Actor, request_id: str, proposal: object) -> Decision:
    """Admit one synthetic booking; host supplies a stable request ID per intent."""
    if "booking:create" not in actor.permissions:
        return Decision("denied", "permission_missing")
    if not isinstance(proposal, dict) or set(proposal) != {"starts_at"}:
        return Decision("review", "invalid_or_extra_fields")
    starts_at = proposal["starts_at"]
    if not isinstance(request_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", request_id):
        return Decision("review", "invalid_trusted_request_id")
    if not isinstance(starts_at, str):
        return Decision("review", "missing_or_invalid_start")
    try:
        parsed = datetime.fromisoformat(starts_at)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return Decision("review", "ambiguous_timezone")
        canonical = parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        return Decision("review", "missing_or_invalid_start")
    # The trusted subject and normalized intent are bound to the request ID.
    fingerprint = hashlib.sha256(json.dumps([actor.subject, canonical], separators=(",", ":")).encode()).hexdigest()
    # The unique constraint and transaction prevent concurrent duplicate writes.
    if conn.in_transaction:
        return Decision("review", "transaction_already_open")
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT id, fingerprint FROM bookings WHERE tenant = ? AND request_id = ?",
                                (actor.tenant, request_id)).fetchone()
        if existing:
            conn.commit()
            if existing[1] != fingerprint:
                return Decision("denied", "idempotency_conflict")
            return Decision("replayed", "already_committed", existing[0])
        cursor = conn.execute("INSERT INTO bookings(tenant, request_id, fingerprint, starts_at) VALUES (?, ?, ?, ?)",
                              (actor.tenant, request_id, fingerprint, canonical))
        conn.commit()
        return Decision("committed", "validated", cursor.lastrowid)
    except sqlite3.Error:
        conn.rollback()
        return Decision("review", "storage_unavailable")


def main() -> None:
    with closing(sqlite3.connect(":memory:")) as conn, conn:
        initialize(conn)
        actor = Actor("synthetic-user", "demo-tenant", frozenset({"booking:create"}))
        valid = {"starts_at": "2027-01-02T15:00:00-03:00"}
        cases = [("valid proposal", "req-001", valid),
                 ("ambiguous proposal", "req-002", {"starts_at": "2027-01-02T15:00:00"}),
                 ("duplicate delivery", "req-001", valid)]
        for label, request_id, proposal in cases:
            decision = book(conn, actor, request_id, proposal)
            print(f"{label:20} {decision.status:10} {decision.reason}")
        print(f"Persisted bookings: {conn.execute('SELECT COUNT(*) FROM bookings').fetchone()[0]}")


if __name__ == "__main__":
    main()
