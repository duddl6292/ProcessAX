"""Transactional repository for requests, inventory and audit events."""
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from threading import RLock
from uuid import uuid4

from .domain import Actor, DomainError, ITEMS, MAX_BY_ITEM, SEED_INVENTORY, SITES, TERMINAL
from .receipts import RECEIPT_FIELDS
from .retrieval import WIDTH, corpus, embedding, section_records

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS inventory (
        site TEXT NOT NULL, sku TEXT NOT NULL, on_hand INTEGER NOT NULL CHECK(on_hand >= 0),
        reserved INTEGER NOT NULL CHECK(reserved >= 0 AND reserved <= on_hand),
        PRIMARY KEY(site,sku)
    )""",
    """CREATE TABLE IF NOT EXISTS requests (
        id TEXT PRIMARY KEY, request_key TEXT NOT NULL, actor TEXT NOT NULL, question TEXT NOT NULL,
        fingerprint TEXT NOT NULL, analysis TEXT NOT NULL, status TEXT NOT NULL
          CHECK(status IN ('draft','pending','reserved','purchase_review','rejected','stock_conflict')),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, reviewed_by TEXT, review_note TEXT,
        UNIQUE (actor,request_key)
    )""",
    """CREATE TABLE IF NOT EXISTS reservations (
        request_id TEXT PRIMARY KEY REFERENCES requests(id), site TEXT NOT NULL, sku TEXT NOT NULL,
        quantity INTEGER NOT NULL CHECK(quantity > 0), created_at TEXT NOT NULL,
        FOREIGN KEY(site,sku) REFERENCES inventory(site,sku)
    )""",
    """CREATE TABLE IF NOT EXISTS audit_events (
        id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
        actor TEXT NOT NULL, event TEXT NOT NULL, created_at TEXT NOT NULL, metadata TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS inventory_receipts (
        receipt_id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
        site TEXT NOT NULL, sku TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0),
        actor TEXT NOT NULL, created_at TEXT NOT NULL,
        FOREIGN KEY(site,sku) REFERENCES inventory(site,sku)
    )""",
    """CREATE TABLE IF NOT EXISTS supplemental_documents (
        id TEXT PRIMARY KEY, family TEXT NOT NULL, version TEXT NOT NULL,
        current INTEGER NOT NULL CHECK(current IN (0,1)), document TEXT NOT NULL,
        UNIQUE(family,version)
    )""",
    """CREATE TABLE IF NOT EXISTS weekly_reports (
        week_start TEXT PRIMARY KEY, draft_id TEXT NOT NULL, snapshot TEXT NOT NULL,
        created_at TEXT NOT NULL, finalized_at TEXT, finalized_by TEXT,
        finalized_name TEXT, edits TEXT NOT NULL DEFAULT '{}', note TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS weekly_notifications (
        week_start TEXT PRIMARY KEY REFERENCES weekly_reports(week_start),
        status TEXT NOT NULL CHECK(status IN ('queued','sending','sent','failed')),
        attempts INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL, claim TEXT,
        failure TEXT, http_status INTEGER
    )""",
    "CREATE INDEX IF NOT EXISTS idx_requests_actor_time ON requests(actor,updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_audit_request_time ON audit_events(request_id,created_at)",
    "CREATE INDEX IF NOT EXISTS idx_audit_event_time ON audit_events(event,created_at)",
    "CREATE INDEX IF NOT EXISTS idx_inventory_receipts_request ON inventory_receipts(request_id)",
)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def json_value(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class Store:
    def __init__(self, root: Path, dsn: str | None = None):
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.dsn = dsn
        self.path = root / "operations.sqlite3"
        self.locks = [RLock() for _ in range(64)]
        self.pgvector = False
        if not self.dsn:
            with self.connection() as con:
                con.execute("PRAGMA journal_mode=WAL")
        with self.connection(write=True) as con:
            for statement in SCHEMA:
                self.execute(con,statement)
            for inventory in SEED_INVENTORY:
                self.execute(con,"INSERT INTO inventory VALUES (?,?,?,?) ON CONFLICT DO NOTHING",inventory)
        if self.dsn:
            self.install_vectors()

    @property
    def engine(self):
        return "PostgreSQL" if self.dsn else "SQLite"

    @contextmanager
    def connection(self, write=False):
        if self.dsn:
            import psycopg
            from psycopg.rows import dict_row
            with psycopg.connect(self.dsn,row_factory=dict_row) as con:
                yield con
        else:
            con = sqlite3.connect(self.path,timeout=12)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys=ON")
            try:
                with con:
                    if write:
                        con.execute("BEGIN IMMEDIATE")
                    yield con
            finally:
                con.close()

    def execute(self, con, statement, values=()):
        if self.dsn:
            statement = statement.replace("?","%s")
        return con.execute(statement,values)

    @contextmanager
    def workflow_lock(self, request_id):
        if self.dsn:
            with self.connection() as con:
                self.execute(con,"SELECT pg_advisory_xact_lock(hashtextextended(?,0))",
                             ("opsworkbench:" + request_id,))
                yield
        else:
            with self.locks[hash(request_id) % len(self.locks)]:
                yield

    def install_vectors(self):
        import psycopg
        try:
            with self.connection(write=True) as con:
                self.execute(con,"CREATE EXTENSION IF NOT EXISTS vector")
                self.execute(con,f"CREATE TABLE IF NOT EXISTS policy_vectors (ref TEXT PRIMARY KEY, value vector({WIDTH}) NOT NULL)")
                self.upsert_vectors(con,corpus()[1])
                rows = self.execute(con,"SELECT document FROM supplemental_documents").fetchall()
                self.upsert_vectors(con,section_records([json.loads(row["document"]) for row in rows]))
            self.pgvector = True
        except (psycopg.errors.FeatureNotSupported,psycopg.errors.InsufficientPrivilege,
                psycopg.errors.UndefinedFile):
            # A plain PostgreSQL installation can still run the same exact ranker in Python.
            self.pgvector = False

    def upsert_vectors(self, con, sections):
        for section in sections:
            value = "[" + ",".join(str(n) for n in embedding(section.text())) + "]"
            self.execute(con,"""INSERT INTO policy_vectors VALUES (?, CAST(? AS vector))
                               ON CONFLICT (ref) DO UPDATE SET value=excluded.value""",(section.ref,value))

    def supplemental_documents(self):
        with self.connection() as con:
            rows = self.execute(con,"SELECT document,current FROM supplemental_documents ORDER BY family,current DESC").fetchall()
        return [json.loads(row["document"]) | {"current":bool(row["current"])} for row in rows]

    def publish(self, document):
        family = document["family"]
        with self.workflow_lock("publication:"+family),self.connection(write=True) as con:
            earlier = self.execute(con,"SELECT id FROM supplemental_documents WHERE family=? AND version=?",
                                   (family,document["version"])).fetchone()
            if earlier:
                raise DomainError("version_exists","이미 등록된 문서 버전입니다.")
            self.execute(con,"UPDATE supplemental_documents SET current=0 WHERE family=?",(family,))
            self.execute(con,"INSERT INTO supplemental_documents VALUES (?,?,?,?,?)",
                         (document["id"],family,document["version"],1,json_value(document)))
            if self.pgvector:
                self.upsert_vectors(con,section_records([document]))
        return document

    def vector_scores(self, values, refs):
        if not self.pgvector:
            return None
        if not refs or not any(values):
            return {}
        value = "[" + ",".join(str(n) for n in values) + "]"
        with self.connection() as con:
            results = self.execute(con,
                """SELECT ref, 1 - (value <=> CAST(? AS vector)) AS score
                   FROM policy_vectors WHERE ref = ANY(?)""",(value,refs)).fetchall()
        return {row["ref"]:row["score"] for row in results}

    def stock(self, site, sku):
        with self.connection() as con:
            row = self.execute(con,"SELECT * FROM inventory WHERE site=? AND sku=?",(site,sku)).fetchone()
        return self.stock_view(row) if row else None

    def inventory(self):
        with self.connection() as con:
            rows = self.execute(con,"SELECT * FROM inventory ORDER BY site,sku").fetchall()
        return [self.stock_view(row) for row in rows]

    @staticmethod
    def stock_view(row):
        return dict(row) | {"site_name":SITES[row["site"]][0],"item_name":ITEMS[row["sku"]][0],
                            "available":row["on_hand"]-row["reserved"]}

    def event(self, con, req_id, actor, name, metadata=None):
        self.execute(con,"INSERT INTO audit_events VALUES (?,?,?,?,?,?)",
                     (uuid4().hex,req_id,actor,name,now(),json_value(metadata or {})))

    @staticmethod
    def request_view(row):
        view = dict(row)
        view["analysis"] = json.loads(view["analysis"])
        view.pop("fingerprint")
        view.pop("request_key")
        return view

    def draft(self, actor: Actor, request_key, fingerprint, question, analyze):
        # The same client key produces exactly one draft and one creation audit event.
        with self.workflow_lock("client:" + actor.id + ":" + request_key):
            with self.connection() as con:
                row = self.execute(con,"SELECT * FROM requests WHERE actor=? AND request_key=?",
                                   (actor.id,request_key)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint:
                    raise DomainError("idempotency_conflict","동일 요청 키에 다른 입력이 등록되어 있습니다.")
                return self.request_view(row)
            result = analyze()
            req_id, created = uuid4().hex, now()
            with self.connection(write=True) as con:
                self.execute(con,"""INSERT INTO requests
                  (id,request_key,actor,question,fingerprint,analysis,status,created_at,updated_at)
                  VALUES (?,?,?,?,?,?,?,?,?)""",
                  (req_id,request_key,actor.id,question,fingerprint,json_value(result),"draft",created,created))
                self.event(con,req_id,actor.id,"draft_created",{"route":result["route"]})
            return self.get(req_id,actor)

    def allowed_row(self, con, req_id, actor: Actor, lock=False):
        suffix = " FOR UPDATE" if lock and self.dsn else ""
        row = self.execute(con,"SELECT * FROM requests WHERE id=?"+suffix,(req_id,)).fetchone()
        if row is None or (row["actor"] != actor.id and actor.role != "reviewer"):
            raise DomainError("request_missing","요청을 찾을 수 없습니다.",404)
        return row

    def get(self, req_id, actor: Actor):
        with self.connection() as con:
            row = self.allowed_row(con,req_id,actor)
        return self.request_view(row)

    def list(self, actor: Actor):
        if actor.role == "reviewer":
            query, params = "SELECT * FROM requests WHERE status <> 'draft' ORDER BY updated_at DESC LIMIT 100", ()
        else:
            query, params = "SELECT * FROM requests WHERE actor=? ORDER BY updated_at DESC LIMIT 100", (actor.id,)
        with self.connection() as con:
            return [self.request_view(row) for row in self.execute(con,query,params).fetchall()]

    def submit(self, req_id, actor: Actor):
        with self.connection(write=True) as con:
            row = self.allowed_row(con,req_id,actor,lock=True)
            if row["actor"] != actor.id:
                raise DomainError("submit_forbidden","신청자만 요청을 제출할 수 있습니다.",403)
            if row["status"] != "draft":
                return self.request_view(row)
            outcome = json.loads(row["analysis"])["route"]
            if outcome not in {"allocate","purchase"}:
                raise DomainError("not_submittable","요청 정보가 부족하거나 규정 한도를 초과했습니다.")
            self.execute(con,"UPDATE requests SET status='pending', updated_at=? WHERE id=?",(now(),req_id))
            self.event(con,req_id,actor.id,"submitted",{"route":outcome})
        return self.get(req_id,actor)

    def decide(self, req_id, actor, approve, note):
        if actor.role != "reviewer":
            raise DomainError("review_forbidden","운영 승인자만 처리할 수 있습니다.",403)
        with self.connection(write=True) as con:
            row = self.allowed_row(con,req_id,actor,lock=True)
            if row["status"] in TERMINAL:
                return self.request_view(row)
            if row["status"] != "pending":
                raise DomainError("not_pending","제출된 요청만 검토할 수 있습니다.")
            analysis = json.loads(row["analysis"])
            info = analysis["intent"]
            status, delta = "rejected", 0
            metadata = {"requested_approval": approve}
            if approve and analysis["route"] == "purchase":
                status = "purchase_review"
            elif approve:
                sku, site, quantity = info["sku"],info["site"],info["quantity"]
                if sku not in MAX_BY_ITEM or not 1 <= quantity <= MAX_BY_ITEM[sku]:
                    raise DomainError("rules_changed","현재 장비 지급 한도를 확인해 주세요.")
                # Capture the availability that the reservation will actually test.
                query = "SELECT on_hand-reserved AS available FROM inventory WHERE site=? AND sku=?"
                if self.dsn:
                    query += " FOR UPDATE"
                before = self.execute(con,query,(site,sku)).fetchone()
                update = self.execute(con,
                    """UPDATE inventory SET reserved=reserved+?
                       WHERE site=? AND sku=? AND on_hand-reserved>=?""",(quantity,site,sku,quantity))
                if update.rowcount == 1:
                    self.execute(con,"INSERT INTO reservations VALUES (?,?,?,?,?)",(req_id,site,sku,quantity,now()))
                    status,delta = "reserved",quantity
                else:
                    status = "stock_conflict"
                available = before["available"] if before is not None else None
                metadata["inventory_check"] = {
                    "available_before": available,
                    "available_after": available - delta if available is not None else None,
                }
            self.execute(con,"UPDATE requests SET status=?, updated_at=?, reviewed_by=?, review_note=? WHERE id=?",
                         (status,now(),actor.id,note,req_id))
            self.event(con,req_id,actor.id,status,metadata | {"reserved_qty":delta})
        return self.get(req_id,actor)

    def audit(self, actor, req_id=None):
        values = []
        clause = ["1=1"]
        if actor.role != "reviewer":
            clause.append("r.actor=?")
            values.append(actor.id)
        elif req_id is None:
            clause.append("r.status <> 'draft'")
        if req_id:
            clause.append("r.id=?")
            values.append(req_id)
        with self.connection() as con:
            rows = self.execute(con,"""SELECT e.* FROM audit_events e JOIN requests r ON r.id=e.request_id
                                      WHERE """+" AND ".join(clause)+ " ORDER BY e.created_at DESC LIMIT 75",values).fetchall()
        return [dict(row) | {"metadata":json.loads(row["metadata"])} for row in rows]

    def review_receipts(self, rows, actor, *, confirm=False):
        if actor.role != "reviewer":
            raise DomainError("receipt_forbidden", "운영 승인자만 입고 CSV를 검토할 수 있습니다.", 403)

        ready = []
        staged = {}
        # Serialize receipt confirmations so concurrent files cannot over-receive the same request.
        lock = self.workflow_lock("inventory-receipts") if confirm else nullcontext()
        with lock, self.connection(write=confirm) as con:
            for row in rows:
                row["status"] = "invalid"
                if row["errors"]:
                    continue
                error = self._receipt_error(con, row, staged)
                if error:
                    row["errors"].append(error)
                elif row["status"] != "duplicate":
                    row["status"] = "ready"
                    ready.append(row)
                    request_id = row["request_id"]
                    staged[request_id] = staged.get(request_id, 0) + row["quantity"]

            invalid_count = sum(row["status"] == "invalid" for row in rows)
            if confirm and not invalid_count:
                for row in ready:
                    self._post_receipt(con, row, actor)
                    row["status"] = "confirmed"

        return {
            "rows": rows,
            "ready_count": sum(row["status"] == "ready" for row in rows),
            "invalid_count": invalid_count,
            "duplicate_count": sum(row["status"] == "duplicate" for row in rows),
            "confirmed_count": sum(row["status"] == "confirmed" for row in rows),
        }

    def _receipt_error(self, con, row, staged):
        receipt = self.execute(con, "SELECT * FROM inventory_receipts WHERE receipt_id=?",
                               (row["receipt_id"],)).fetchone()
        if receipt is not None:
            if any(receipt[key] != row[key] for key in RECEIPT_FIELDS):
                return "이미 사용한 입고 ID의 내용과 다릅니다."
            row["status"] = "duplicate"
            return None

        request = self.execute(con, """
            SELECT status, analysis, (SELECT COALESCE(SUM(quantity),0)
               FROM inventory_receipts WHERE request_id=requests.id) AS received
            FROM requests WHERE id=?
        """, (row["request_id"],)).fetchone()
        if request is None or request["status"] != "purchase_review":
            return "구매 검토 접수 상태인 요청만 입고할 수 있습니다."

        intent = json.loads(request["analysis"])["intent"]
        if any(row[key] != intent[key] for key in ("site", "sku")):
            return "구매 요청의 사업장 또는 장비 코드와 다릅니다."

        remaining = intent["quantity"] - request["received"] - staged.get(row["request_id"], 0)
        if row["quantity"] > remaining:
            return f"남은 입고 가능 수량 {remaining}개를 초과했습니다."
        return None

    def _post_receipt(self, con, row, actor):
        updated = self.execute(con, """
            UPDATE inventory SET on_hand=on_hand+? WHERE site=? AND sku=? RETURNING on_hand
        """, (row["quantity"],row["site"],row["sku"])).fetchone()
        if updated is None:
            raise DomainError("receipt_inventory_missing", "입고할 재고 항목을 확인해 주세요.")
        entry = tuple(row[key] for key in RECEIPT_FIELDS)
        self.execute(con,"""
            INSERT INTO inventory_receipts (receipt_id,request_id,site,sku,quantity,actor,created_at)
            VALUES (?,?,?,?,?,?,?)
        """, (*entry,actor.id,now()))
        self.event(con,row["request_id"],actor.id,"stock_received",{
            "receipt_id":row["receipt_id"],"received_qty":row["quantity"],"on_hand_after":updated["on_hand"],
        })

    def weekly_activity(self, start_utc: str, end_utc: str):
        decisions = tuple(sorted(TERMINAL))
        parameters = ",".join("?" for _ in decisions)
        # One statement keeps activity and the closing backlog in the same database snapshot.
        query = f"""
            SELECT id, request_id, event, created_at
            FROM audit_events
            WHERE event IN ('submitted',{parameters}) AND created_at >= ? AND created_at < ?
            UNION ALL
            SELECT submitted.id, submitted.request_id, 'pending', submitted.created_at
            FROM audit_events AS submitted
            WHERE submitted.event = 'submitted' AND submitted.created_at < ?
              AND NOT EXISTS (
                SELECT 1 FROM audit_events AS decision
                WHERE decision.request_id = submitted.request_id
                  AND decision.event IN ({parameters}) AND decision.created_at < ?
              )
            ORDER BY created_at DESC, request_id, event
        """
        with self.connection() as con:
            rows = self.execute(con,query,(*decisions,start_utc,end_utc,end_utc,*decisions,end_utc)).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def weekly_review_view(row):
        report = json.loads(row["snapshot"])
        edits = json.loads(row["edits"])
        for action in report["draft"]["actions"]:
            action["text"] = edits.get(action["topic"], action["text"])
        report["review"] = {name: row[name] for name in (
            "draft_id", "created_at", "finalized_at", "finalized_by", "finalized_name", "note",
        )}
        return report

    def weekly_review(self, week_start: str):
        with self.connection() as con:
            row = self.execute(con, "SELECT * FROM weekly_reports WHERE week_start=?", (week_start,)).fetchone()
        return self.weekly_review_view(row) if row is not None else None

    def save_weekly_review(self, report):
        with self.connection(write=True) as con:
            row = self.execute(con, """
                INSERT INTO weekly_reports (week_start,draft_id,snapshot,created_at) VALUES (?,?,?,?)
                ON CONFLICT (week_start) DO UPDATE SET draft_id=excluded.draft_id,
                    snapshot=excluded.snapshot, created_at=excluded.created_at
                WHERE weekly_reports.finalized_at IS NULL
                RETURNING *
            """, (report["week_start"],uuid4().hex,json_value(report),now())).fetchone()
            if row is None:
                raise DomainError("weekly_finalized", "이미 확정된 주간보고입니다.")
            return self.weekly_review_view(row)

    def finalize_weekly_review(self, week_start: str, draft_id: str, edits, note: str, actor: Actor,
                               *, notify=False):
        with self.connection(write=True) as con:
            query = "SELECT * FROM weekly_reports WHERE week_start=?"
            if self.dsn:
                query += " FOR UPDATE"
            row = self.execute(con, query, (week_start,)).fetchone()
            if row is None or row["draft_id"] != draft_id:
                raise DomainError("weekly_draft_changed", "초안이 변경되었습니다. 다시 조회해 주세요.")
            if row["finalized_at"] is not None:
                if row["edits"] == json_value(edits) and row["note"] == note:
                    return self.weekly_review_view(row)
                raise DomainError("weekly_finalized", "이미 확정된 주간보고입니다.")
            actions = json.loads(row["snapshot"])["draft"]["actions"]
            if set(edits) - {action["topic"] for action in actions}:
                raise DomainError("invalid_weekly_edits", "이 초안에 있는 후속 조치만 편집할 수 있습니다.", 422)
            updated = self.execute(con, """
                UPDATE weekly_reports SET finalized_at=?,finalized_by=?,finalized_name=?,edits=?,note=?
                WHERE week_start=? RETURNING *
            """, (now(),actor.id,actor.name,json_value(edits),note,week_start)).fetchone()
            if notify:
                self.queue_weekly_notification(con, week_start, now())
            return self.weekly_review_view(updated)

    def queue_weekly_notification(self, con, week_start, timestamp):
        self.execute(con, """
            INSERT INTO weekly_notifications (week_start,status,updated_at) VALUES (?,'queued',?)
            ON CONFLICT (week_start) DO NOTHING
        """, (week_start,timestamp))

    def weekly_notification(self, week_start):
        with self.connection() as con:
            row = self.execute(con, """
                SELECT status,attempts,updated_at,failure,http_status FROM weekly_notifications WHERE week_start=?
            """, (week_start,)).fetchone()
            return dict(row) if row is not None else {"status":"ready","attempts":0}

    def claim_weekly_notification(self, week_start, *, retry=False):
        claim, timestamp = uuid4().hex, now()
        expired = (datetime.fromisoformat(timestamp)-timedelta(seconds=30)).isoformat(timespec="microseconds")
        with self.connection(write=True) as con:
            if retry:
                self.queue_weekly_notification(con, week_start, timestamp)
            row = self.execute(con, """
                UPDATE weekly_notifications SET status='sending', attempts=attempts+1, updated_at=?,
                    claim=?, failure=NULL, http_status=NULL
                WHERE week_start=? AND (status='queued' OR (? AND
                    (status='failed' OR (status='sending' AND updated_at<?))))
                RETURNING claim
            """, (timestamp,claim,week_start,retry,expired)).fetchone()
            return row["claim"] if row is not None else None

    def finish_weekly_notification(self, week_start, claim, failure, http_status):
        with self.connection(write=True) as con:
            self.execute(con, """
                UPDATE weekly_notifications SET status=?, updated_at=?, claim=NULL, failure=?, http_status=?
                WHERE week_start=? AND claim=?
            """, ("failed" if failure else "sent",now(),failure,http_status,week_start,claim))
