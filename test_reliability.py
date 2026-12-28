from contextlib import closing
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from reliability import Actor, book, initialize


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        initialize(self.conn)
        self.actor = Actor("subject-1", "tenant-1", frozenset({"booking:create"}))
        self.valid = {"starts_at": "2027-01-02T15:00:00-03:00"}

    def tearDown(self):
        self.conn.close()

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]

    def test_valid_write(self):
        self.assertEqual(book(self.conn, self.actor, "req-1", self.valid).status, "committed")
        self.assertEqual(self.count(), 1)

    def test_ambiguous_timezone_requires_review(self):
        self.assertEqual(book(self.conn, self.actor, "req-1", {**self.valid, "starts_at": "2027-01-02T15:00:00"}).status, "review")
        self.assertEqual(self.count(), 0)

    def test_duplicate_replays_original(self):
        first = book(self.conn, self.actor, "req-1", self.valid)
        replay = book(self.conn, self.actor, "req-1", self.valid)
        self.assertEqual((replay.status, replay.booking_id), ("replayed", first.booking_id))
        self.assertEqual(self.count(), 1)

    def test_changed_payload_same_id_is_denied(self):
        book(self.conn, self.actor, "req-1", self.valid)
        decision = book(self.conn, self.actor, "req-1", {**self.valid, "starts_at": "2027-01-03T15:00:00-03:00"})
        self.assertEqual(decision.reason, "idempotency_conflict")
        self.assertEqual(self.count(), 1)

    def test_permissions_held_outside_model(self):
        actor = Actor("subject-1", "tenant-1", frozenset())
        decision = book(self.conn, actor, "req-1", {**self.valid, "permission": "booking:create"})
        self.assertEqual(decision.reason, "permission_missing")
        self.assertEqual(self.count(), 0)

    def test_untrusted_extra_fields_are_not_admitted(self):
        self.assertEqual(book(self.conn, self.actor, "req-1", {**self.valid, "tenant": "other"}).status, "review")
        self.assertEqual(self.count(), 0)

    def test_malformed_input_does_not_write(self):
        for value in [None, [], {}, {**self.valid, "starts_at": "tomorrow"}, {**self.valid, "request_id": "model-attempt"}]:
            with self.subTest(value=value):
                self.assertEqual(book(self.conn, self.actor, "req-1", value).status, "review")
        self.assertEqual(self.count(), 0)

    def test_invalid_trusted_request_id(self):
        self.assertEqual(book(self.conn, self.actor, "invalid with spaces", self.valid).status, "review")
        self.assertEqual(self.count(), 0)

    def test_open_transaction_is_not_rolled_back(self):
        self.conn.execute("BEGIN")
        self.assertEqual(book(self.conn, self.actor, "req-1", self.valid).reason, "transaction_already_open")
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()

    def test_tenant_isolation(self):
        book(self.conn, self.actor, "req-1", self.valid)
        other = Actor("subject-2", "tenant-2", self.actor.permissions)
        self.assertEqual(book(self.conn, other, "req-1", self.valid).status, "committed")
        self.assertEqual(self.count(), 2)

    def test_subject_conflict_is_denied(self):
        book(self.conn, self.actor, "req-1", self.valid)
        other = Actor("subject-2", "tenant-1", self.actor.permissions)
        self.assertEqual(book(self.conn, other, "req-1", self.valid).reason, "idempotency_conflict")
        self.assertEqual(self.count(), 1)

    def test_equivalent_offsets_replay(self):
        book(self.conn, self.actor, "req-1", self.valid)
        equivalent = {**self.valid, "starts_at": "2027-01-02T18:00:00+00:00"}
        self.assertEqual(book(self.conn, self.actor, "req-1", equivalent).status, "replayed")
        self.assertEqual(self.count(), 1)

    def test_two_concurrent_connections_only_write_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "bookings.sqlite"
            with closing(sqlite3.connect(db)) as conn, conn:
                initialize(conn)
            gate = threading.Barrier(2)
            out = []
            def deliver():
                with closing(sqlite3.connect(db)) as conn, conn:
                    gate.wait()
                    out.append(book(conn, self.actor, "req-1", self.valid).status)
            threads = [threading.Thread(target=deliver) for _ in range(2)]
            for thread in threads: thread.start()
            for thread in threads: thread.join(timeout=10)
            self.assertFalse(any(t.is_alive() for t in threads))
            self.assertCountEqual(out, ["committed", "replayed"])
            with closing(sqlite3.connect(db)) as conn, conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
