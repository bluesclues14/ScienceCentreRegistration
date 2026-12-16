"""Persistent bookings, capacity-aware queue, per-person QR tokens and private operations."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3

from models import AccessDenied, BookingError, ValidationError, VisitPolicy

ACTIVE = (
    "FREE_CONFIRMED",
    "AWAITING_PRICING",
    "AWAITING_PAYMENT",
    "COUNTER_PENDING",
    "PAID_DEMO",
    "PAID_COUNTER",
)
PAID = ("FREE_CONFIRMED", "PAID_DEMO", "PAID_COUNTER")
ALLOWED_TOURS = ("self", "guided")
ALLOWED_VISITOR_TYPES = ("adult", "child", "senior", "student", "standard")
SETTING_KEYS = (
    "max_capacity",
    "guide_fee_sen",
    "price_adult",
    "price_child",
    "price_senior",
    "price_student",
    "price_standard",
)


def hash_password(value: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(20)
    digest = hashlib.pbkdf2_hmac("sha256", value.encode("utf-8"), salt, 260000)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(value: str, stored: str) -> bool:
    try:
        salt_hex, old_hex = stored.split(":", 1)
        new_hex = hash_password(value, bytes.fromhex(salt_hex)).split(":", 1)[1]
        return hmac.compare_digest(new_hex, old_hex)
    except (ValueError, TypeError):
        return False


class Repository:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.init()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(str(self.path), timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=15000")
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _now() -> datetime:
        # Local wall-clock time to match VisitPolicy.validate() and slot start/end strings.
        return datetime.now()

    @staticmethod
    def _utc_now() -> datetime:
        return datetime.now(timezone.utc)

    def init(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings(
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS operators(
                    id INTEGER PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions(
                    token_hash TEXT PRIMARY KEY,
                    operator_id INTEGER NOT NULL,
                    expires_at TEXT NOT NULL,
                    FOREIGN KEY(operator_id) REFERENCES operators(id)
                );
                CREATE TABLE IF NOT EXISTS bookings(
                    id INTEGER PRIMARY KEY,
                    reference TEXT UNIQUE NOT NULL,
                    access_key TEXT NOT NULL,
                    visitor_name TEXT NOT NULL,
                    email TEXT,
                    visitor_type TEXT NOT NULL,
                    visit_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    tour_type TEXT NOT NULL,
                    guide_status TEXT NOT NULL,
                    guide_notes TEXT,
                    notes TEXT,
                    price_per_sen INTEGER,
                    guide_price_sen INTEGER,
                    total_sen INTEGER,
                    status TEXT NOT NULL,
                    payment_method TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS tickets(
                    id INTEGER PRIMARY KEY,
                    booking_id INTEGER NOT NULL,
                    serial INTEGER NOT NULL,
                    secret TEXT UNIQUE NOT NULL,
                    used_at TEXT,
                    checked_by INTEGER,
                    FOREIGN KEY(booking_id) REFERENCES bookings(id)
                );
                CREATE TABLE IF NOT EXISTS audit(
                    id INTEGER PRIMARY KEY,
                    ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    reference TEXT,
                    detail TEXT
                );
                """
            )
            conn.execute("INSERT OR IGNORE INTO settings VALUES(?, ?)", ("max_capacity", "200"))
            conn.execute("INSERT OR IGNORE INTO settings VALUES(?, ?)", ("guide_fee_sen", ""))
            for code in ALLOWED_VISITOR_TYPES:
                conn.execute("INSERT OR IGNORE INTO settings VALUES(?, ?)", (f"price_{code}", ""))

    def setting(self, key: str) -> str:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return str(row["value"]) if row and row["value"] is not None else ""

    def _max_capacity_value(self, conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT value FROM settings WHERE key='max_capacity'").fetchone()
        try:
            val = int(row["value"]) if row else VisitPolicy.DEFAULT_MAX_CONCURRENT
        except (ValueError, TypeError):
            val = VisitPolicy.DEFAULT_MAX_CONCURRENT
        return max(1, val)

    def update_settings(self, updates: dict, actor: str) -> None:
        if not isinstance(updates, dict) or not updates:
            raise ValidationError("No settings updates provided.")

        normalized: dict[str, str] = {}
        for key, value in updates.items():
            if key not in SETTING_KEYS:
                raise ValidationError("Invalid setting key.")
            if value is None:
                str_val = ""
            elif isinstance(value, bool):
                raise ValidationError("Invalid setting value.")
            else:
                str_val = str(value).strip()

            if key == "max_capacity":
                if not str_val.isdigit() or not (1 <= int(str_val) <= 200):
                    raise ValidationError("Capacity can be 1-200 in this prototype.")
            else:
                if str_val and (not str_val.isdigit() or not (0 <= int(str_val) <= 100000)):
                    raise ValidationError("Rates must be whole sen between 0 and 100000, or blank.")

            normalized[key] = str_val

        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for k, v in normalized.items():
                conn.execute(
                    "INSERT INTO settings VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, v),
                )
            self.audit(conn, actor, "SETTINGS_UPDATED", None, str(sorted(normalized.keys())))
            conn.commit()

    @staticmethod
    def audit(
        conn: sqlite3.Connection,
        actor: str,
        action: str,
        ref: str | None = None,
        detail: str = "",
    ) -> None:
        conn.execute(
            "INSERT INTO audit(actor, action, reference, detail) VALUES(?, ?, ?, ?)",
            (str(actor), str(action), ref, str(detail)[:300]),
        )

    def setup_operator(self, username: str, password: str, role: str) -> None:
        clean_user = str(username or "").strip()
        clean_pw = str(password or "")
        if role not in ("staff", "admin") or not (3 <= len(clean_user) <= 70) or not (12 <= len(clean_pw) <= 128):
            raise ValidationError("Staff/admin username needs 3+ characters; password needs 12+ characters.")
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO operators(username, password_hash, role) VALUES(?, ?, ?)",
                (clean_user, hash_password(clean_pw), role),
            )

    def login(self, username: str, password: str) -> dict:
        clean_user = str(username or "").strip()
        clean_pw = str(password or "")
        with self.connect() as conn:
            op = conn.execute("SELECT * FROM operators WHERE username=?", (clean_user,)).fetchone()
            if not op or not verify_password(clean_pw, op["password_hash"]):
                raise AccessDenied("Invalid staff credentials.")
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
            expires = (self._utc_now() + timedelta(hours=6)).isoformat()
            conn.execute(
                "INSERT INTO sessions(token_hash, operator_id, expires_at) VALUES(?, ?, ?)",
                (digest, op["id"], expires),
            )
        return {"token": token, "user": {"username": op["username"], "role": op["role"]}}

    def who(self, token: str | None, roles: tuple[str, ...] = ("staff", "admin")) -> dict:
        digest = hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT o.id, o.username, o.role, s.expires_at
                FROM sessions s
                JOIN operators o ON o.id = s.operator_id
                WHERE s.token_hash = ?
                """,
                (digest,),
            ).fetchone()
        if not row or row["role"] not in roles:
            raise AccessDenied("Please sign in as authorised staff.")
        if datetime.fromisoformat(row["expires_at"]) < self._utc_now():
            raise AccessDenied("Session expired. Please sign in again.")
        return {"id": row["id"], "username": row["username"], "role": row["role"]}

    def ticket_rate(self, conn: sqlite3.Connection, day: str, visitor_type: str) -> int | None:
        if day <= "2026-12-31":
            return 0
        row = conn.execute("SELECT value FROM settings WHERE key=?", (f"price_{visitor_type}",)).fetchone()
        if not row or row["value"] == "":
            return None
        return int(row["value"])

    def guide_rate(self, conn: sqlite3.Connection, tour_type: str) -> int:
        if tour_type == "self":
            return 0
        row = conn.execute("SELECT value FROM settings WHERE key='guide_fee_sen'").fetchone()
        if not row or row["value"] == "":
            return 0
        return int(row["value"])

    def count_occupancy(self, conn: sqlite3.Connection, day: str, start: str, end: str) -> int:
        placeholders = ",".join("?" for _ in ACTIVE)
        sql = (
            f"SELECT COALESCE(SUM(quantity), 0) AS people FROM bookings "
            f"WHERE visit_date=? AND status IN ({placeholders}) AND start_time<? AND end_time>?"
        )
        row = conn.execute(sql, (day, *ACTIVE, end, start)).fetchone()
        return int(row["people"]) if row else 0

    def capacity_for_date(self, day: str) -> list[dict]:
        try:
            parsed_day = date.fromisoformat(str(day or ""))
        except ValueError as exc:
            raise ValidationError("Choose a valid date.") from exc

        is_monday = parsed_day.weekday() == 0
        with self.connect() as conn:
            max_cap = self._max_capacity_value(conn)
            slots = []
            for start in VisitPolicy.available_starts():
                if is_monday:
                    slots.append({"start": start, "end": "—", "reserved": 0, "remaining": 0, "closed": True})
                    continue
                start_dt = datetime.fromisoformat(f"{parsed_day.isoformat()}T{start}")
                end_dt = start_dt + timedelta(minutes=VisitPolicy.DEFAULT_DURATION_MINUTES)
                end_str = end_dt.strftime("%H:%M")
                used = self.count_occupancy(conn, parsed_day.isoformat(), start, end_str)
                slots.append(
                    {
                        "start": start,
                        "end": end_str,
                        "reserved": used,
                        "remaining": max(0, max_cap - used),
                        "closed": False,
                    }
                )
        return slots

    def book(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValidationError("Invalid booking payload.")

        name = str(payload.get("name", "")).strip()
        email = str(payload.get("email", "")).strip()
        day = str(payload.get("date", "")).strip()
        slot = str(payload.get("start", "")).strip()
        tour = str(payload.get("tour", "self")).strip()
        kind = str(payload.get("visitor_type", "adult")).strip()
        notes = str(payload.get("notes", ""))[:300]
        raw_pay_method = str(payload.get("pay_method", "online")).strip().lower()
        pay_method = "counter" if raw_pay_method == "counter" else "online"

        if not (2 <= len(name) <= 90):
            raise ValidationError("Enter the visitor or lead teacher name (2-90 characters).")
        if email and ("@" not in email or len(email) > 160):
            raise ValidationError("Enter a valid email or leave it blank.")
        if kind not in ALLOWED_VISITOR_TYPES:
            raise ValidationError("Choose a valid visitor category.")
        if tour not in ALLOWED_TOURS:
            raise ValidationError("Choose an available tour programme.")

        raw_qty = payload.get("quantity", 1)
        if isinstance(raw_qty, bool):
            raise ValidationError("Enter a valid group size.")
        try:
            qty = int(raw_qty)
        except (ValueError, TypeError) as exc:
            raise ValidationError("Enter a valid group size.") from exc
        if not (1 <= qty <= 50):
            raise ValidationError("A booking must include 1-50 people.")

        start_dt, end_dt = VisitPolicy.validate(day, slot)
        if start_dt < self._now():
            raise ValidationError("This arrival time has already passed.")

        end_str = end_dt.strftime("%H:%M")
        ref = f"QS-{day.replace('-', '')}-{secrets.token_hex(3).upper()}"
        access_key = secrets.token_urlsafe(24)

        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            occupied = self.count_occupancy(conn, day, slot, end_str)
            capacity = self._max_capacity_value(conn)
            if occupied + qty > capacity:
                conn.rollback()
                available = max(0, capacity - occupied)
                raise BookingError(
                    f"Capacity reached for this 3-hour visit. Available concurrent places: "
                    f"{available} of {capacity}. Choose another start time."
                )

            per_sen = self.ticket_rate(conn, day, kind)
            guide_sen = self.guide_rate(conn, tour)
            total_sen = (qty * per_sen + guide_sen) if per_sen is not None else None

            if day <= "2026-12-31":
                status = "FREE_CONFIRMED"
                stored_pay_method = "free"
            elif per_sen is None:
                status = "AWAITING_PRICING"
                stored_pay_method = pay_method
            else:
                status = "COUNTER_PENDING" if pay_method == "counter" else "AWAITING_PAYMENT"
                stored_pay_method = pay_method

            guide_status = "NOT_REQUIRED" if tour == "self" else "REQUESTED"

            cur = conn.execute(
                """
                INSERT INTO bookings(
                    reference, access_key, visitor_name, email, visitor_type,
                    visit_date, start_time, end_time, quantity, tour_type,
                    guide_status, notes, price_per_sen, guide_price_sen,
                    total_sen, status, payment_method
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ref,
                    access_key,
                    name,
                    email,
                    kind,
                    day,
                    slot,
                    end_str,
                    qty,
                    tour,
                    guide_status,
                    notes,
                    per_sen,
                    guide_sen,
                    total_sen,
                    status,
                    stored_pay_method,
                ),
            )
            booking_id = cur.lastrowid
            for serial in range(1, qty + 1):
                secret = f"QR-{ref}-{serial:02d}-{secrets.token_hex(4).upper()}"
                conn.execute(
                    "INSERT INTO tickets(booking_id, serial, secret) VALUES(?, ?, ?)",
                    (booking_id, serial, secret),
                )
            self.audit(conn, "visitor", "BOOKED", ref, f"{qty} guests, {slot}-{end_str}, {status}")
            conn.commit()

        return self.public_booking(ref, access_key)

    def booking_row(self, conn: sqlite3.Connection, ref: str):
        return conn.execute("SELECT * FROM bookings WHERE reference=?", (ref,)).fetchone()

    def public_booking(self, ref: str, access_key: str) -> dict:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM bookings WHERE reference=? AND access_key=?",
                (ref, access_key),
            ).fetchone()
            if not row:
                raise AccessDenied("Booking reference or private access key is incorrect.")
            tickets = [
                dict(t)
                for t in conn.execute(
                    "SELECT serial, secret, used_at FROM tickets WHERE booking_id=? ORDER BY serial",
                    (row["id"],),
                ).fetchall()
            ]

        result = {
            k: row[k]
            for k in (
                "reference",
                "visitor_name",
                "visitor_type",
                "visit_date",
                "start_time",
                "end_time",
                "quantity",
                "tour_type",
                "guide_status",
                "status",
                "price_per_sen",
                "guide_price_sen",
                "total_sen",
            )
        }
        result["access_key"] = access_key
        result["tickets"] = tickets if row["status"] in PAID else []
        result["payment_pending"] = row["status"] not in PAID and row["status"] != "CANCELLED"
        if row["status"] == "FREE_CONFIRMED":
            result["message"] = "Booking confirmed (free through 31 Dec 2026)."
        elif row["status"] == "CANCELLED":
            result["message"] = "This reservation has been cancelled."
        else:
            result["message"] = "Please complete the demo payment or confirm at counter when applicable."
        return result

    def pay_demo(self, ref: str, key: str, confirm: bool) -> dict:
        if confirm is not True:
            raise BookingError("Please acknowledge that this is only a simulated transaction.")
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM bookings WHERE reference=? AND access_key=?",
                (ref, key),
            ).fetchone()
            if not row:
                raise AccessDenied("Invalid private booking details.")
            if row["status"] != "AWAITING_PAYMENT":
                raise BookingError("Online demo payment is not available for this booking.")
            conn.execute(
                "UPDATE bookings SET status='PAID_DEMO', payment_method='online_demo' WHERE id=?",
                (row["id"],),
            )
            self.audit(conn, "visitor", "DEMO_PAYMENT", ref, "No real payment processed")
            conn.commit()
        return self.public_booking(ref, key)

    def _compute_validity(self, row: sqlite3.Row, now: datetime) -> str:
        if row["status"] == "CANCELLED":
            return "CANCELLED"
        if row["status"] not in PAID:
            return "PAYMENT_REQUIRED"
        if row["used_at"]:
            return "ALREADY_USED"
        start = datetime.fromisoformat(f"{row['visit_date']}T{row['start_time']}")
        end = datetime.fromisoformat(f"{row['visit_date']}T{row['end_time']}")
        if now < start:
            return "NOT_YET_VALID"
        if now >= end:
            return "EXPIRED"
        return "VALID"

    def ticket_info(self, secret: str) -> dict | None:
        clean_secret = str(secret or "").strip()
        if not clean_secret:
            return None
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    t.id, t.serial, t.secret, t.used_at, t.checked_by,
                    b.id AS booking_id, b.reference, b.visitor_name, b.visit_date,
                    b.start_time, b.end_time, b.visitor_type, b.quantity,
                    b.tour_type, b.guide_status, b.status, b.total_sen
                FROM tickets t
                JOIN bookings b ON b.id = t.booking_id
                WHERE t.secret = ?
                """,
                (clean_secret,),
            ).fetchone()
        if not row:
            return None
        data = dict(row)
        validity = self._compute_validity(row, self._now())
        data["validity"] = validity
        data["can_redeem"] = validity == "VALID"
        return data

    def staff_check(self, operator_token: str, secret: str, redeem: bool = False) -> dict:
        user = self.who(operator_token)
        clean_secret = str(secret or "").strip()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT
                    t.id, t.serial, t.secret, t.used_at, t.checked_by,
                    b.reference, b.visitor_name, b.visit_date, b.start_time, b.end_time,
                    b.status, b.quantity, b.visitor_type, b.tour_type, b.guide_status, b.total_sen
                FROM tickets t
                JOIN bookings b ON b.id = t.booking_id
                WHERE t.secret = ?
                """,
                (clean_secret,),
            ).fetchone()
            if not row:
                raise ValidationError("Invalid QR ticket. It was not found in this system.")

            validity = self._compute_validity(row, self._now())
            used_at = row["used_at"]
            if redeem and validity == "VALID":
                upd = conn.execute(
                    "UPDATE tickets SET used_at=CURRENT_TIMESTAMP, checked_by=? WHERE id=? AND used_at IS NULL",
                    (user["id"], row["id"]),
                )
                if upd.rowcount == 1:
                    validity = "ADMITTED"
                    fresh = conn.execute("SELECT used_at FROM tickets WHERE id=?", (row["id"],)).fetchone()
                    used_at = fresh["used_at"] if fresh else used_at
                else:
                    validity = "ALREADY_USED"

            self.audit(conn, user["username"], "REDEEM" if redeem else "VERIFY", row["reference"], validity)
            conn.commit()

        return {
            "reference": row["reference"],
            "visitor_name": row["visitor_name"],
            "visit_date": row["visit_date"],
            "start_time": row["start_time"],
            "end_time": row["end_time"],
            "quantity": row["quantity"],
            "visitor_type": row["visitor_type"],
            "serial": row["serial"],
            "secret": row["secret"],
            "payment_status": row["status"],
            "tour_type": row["tour_type"],
            "guide_status": row["guide_status"],
            "total_sen": row["total_sen"],
            "used_at": used_at,
            "validity": validity,
            "can_redeem": validity == "VALID",
        }

    def dashboard(self, token: str) -> dict:
        operator = self.who(token)
        with self.connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT
                        b.id, b.reference, b.visitor_name, b.visit_date, b.start_time, b.end_time,
                        b.quantity, b.tour_type, b.guide_status, b.status, b.total_sen,
                        b.visitor_type, b.created_at,
                        (SELECT COUNT(*) FROM tickets t WHERE t.booking_id = b.id AND t.used_at IS NOT NULL) AS redeemed
                    FROM bookings b
                    ORDER BY b.id DESC
                    LIMIT 150
                    """
                ).fetchall()
            ]
            audit_rows = [
                dict(a)
                for a in conn.execute(
                    "SELECT ts, actor, action, reference, detail FROM audit ORDER BY id DESC LIMIT 40"
                ).fetchall()
            ]
        return {
            "role": operator["role"],
            "bookings": rows,
            "audit": audit_rows,
            "settings": {k: self.setting(k) for k in SETTING_KEYS},
        }

    def counter_confirm(self, token: str, ref: str) -> dict:
        user = self.who(token)
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self.booking_row(conn, ref)
            if not row:
                raise ValidationError("Unknown booking.")
            if row["status"] != "COUNTER_PENDING":
                raise BookingError("This booking does not await counter payment.")
            conn.execute(
                "UPDATE bookings SET status='PAID_COUNTER', payment_method='counter_demo' WHERE id=?",
                (row["id"],),
            )
            self.audit(conn, user["username"], "COUNTER_DEMO_CONFIRMED", ref, "Simulated only")
            conn.commit()
        return {"confirmed": True, "reference": ref, "status": "PAID_COUNTER"}

    def guide_decide(self, token: str, ref: str, approve: bool) -> dict:
        user = self.who(token)
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self.booking_row(conn, ref)
            if not row:
                raise ValidationError("Unknown booking.")
            if row["guide_status"] == "NOT_REQUIRED":
                raise ValidationError("This booking has no guide request.")
            result = "APPROVED_DEMO" if bool(approve) else "DECLINED_DEMO"
            conn.execute("UPDATE bookings SET guide_status=? WHERE id=?", (result, row["id"]))
            self.audit(conn, user["username"], f"GUIDE_{result}", ref)
            conn.commit()
        return {"reference": ref, "guide_status": result}

    def cancel(self, ref: str, key: str) -> dict:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM bookings WHERE reference=? AND access_key=?",
                (ref, key),
            ).fetchone()
            if not row:
                raise AccessDenied("Invalid booking credentials.")
            used_row = conn.execute(
                "SELECT 1 FROM tickets WHERE booking_id=? AND used_at IS NOT NULL LIMIT 1",
                (row["id"],),
            ).fetchone()
            if used_row:
                raise BookingError("An admitted booking cannot be cancelled.")
            conn.execute("UPDATE bookings SET status='CANCELLED' WHERE id=?", (row["id"],))
            self.audit(conn, "visitor", "CANCELLED", ref)
            conn.commit()
        return {"reference": ref, "status": "CANCELLED"}