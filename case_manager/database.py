"""SQLite database layer for the case file management system."""

import sqlite3
import json
import os
from datetime import date, datetime, timedelta
from dataclasses import dataclass, asdict
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "cases.db")
CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config.json")

CASE_TYPES = [
    "Auto Accident",
    "Slip and Fall",
    "Medical Malpractice",
    "Workplace Injury",
    "Product Liability",
    "Wrongful Death",
    "Premises Liability",
    "Dog Bite",
    "Other",
]

STATUSES = ["Active", "Pending", "In Litigation", "Settled", "Closed"]

SORT_FIELDS = {
    "case_number": "case_number",
    "client": "client_name",
    "type": "case_type",
    "status": "status",
    "opened": "date_opened",
    "updated": "last_updated",
    "attorney": "attorney",
}


@dataclass
class Case:
    case_number: str
    client_name: str
    case_type: str
    status: str
    date_opened: str
    last_updated: str
    attorney: str
    description: str = ""
    notes: str = ""
    id: Optional[int] = None

    def days_since_update(self) -> int:
        last = datetime.strptime(self.last_updated, "%Y-%m-%d").date()
        return (date.today() - last).days

    def is_stale(self, threshold_days: int) -> bool:
        return self.days_since_update() >= threshold_days


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create tables if they don't exist."""
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cases (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                case_number  TEXT    NOT NULL UNIQUE,
                client_name  TEXT    NOT NULL,
                case_type    TEXT    NOT NULL,
                status       TEXT    NOT NULL DEFAULT 'Active',
                date_opened  TEXT    NOT NULL,
                last_updated TEXT    NOT NULL,
                attorney     TEXT    NOT NULL DEFAULT '',
                description  TEXT    NOT NULL DEFAULT '',
                notes        TEXT    NOT NULL DEFAULT ''
            )
        """)
        conn.commit()


def _row_to_case(row: sqlite3.Row) -> Case:
    return Case(
        id=row["id"],
        case_number=row["case_number"],
        client_name=row["client_name"],
        case_type=row["case_type"],
        status=row["status"],
        date_opened=row["date_opened"],
        last_updated=row["last_updated"],
        attorney=row["attorney"],
        description=row["description"],
        notes=row["notes"],
    )


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

def add_case(case: Case) -> Case:
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO cases
                (case_number, client_name, case_type, status,
                 date_opened, last_updated, attorney, description, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                case.case_number,
                case.client_name,
                case.case_type,
                case.status,
                case.date_opened,
                case.last_updated,
                case.attorney,
                case.description,
                case.notes,
            ),
        )
        conn.commit()
        case.id = cur.lastrowid
        return case


def get_case(case_number: str) -> Optional[Case]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM cases WHERE case_number = ?", (case_number,)
        ).fetchone()
    return _row_to_case(row) if row else None


def list_cases(
    sort_by: str = "last_updated",
    order: str = "asc",
    status: Optional[str] = None,
    attorney: Optional[str] = None,
    case_type: Optional[str] = None,
) -> list[Case]:
    col = SORT_FIELDS.get(sort_by, "last_updated")
    direction = "DESC" if order.lower() == "desc" else "ASC"

    filters, params = [], []
    if status:
        filters.append("LOWER(status) = LOWER(?)")
        params.append(status)
    if attorney:
        filters.append("LOWER(attorney) LIKE LOWER(?)")
        params.append(f"%{attorney}%")
    if case_type:
        filters.append("LOWER(case_type) LIKE LOWER(?)")
        params.append(f"%{case_type}%")

    where = ("WHERE " + " AND ".join(filters)) if filters else ""
    sql = f"SELECT * FROM cases {where} ORDER BY {col} {direction}"

    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_case(r) for r in rows]


def update_case(case_number: str, fields: dict) -> Optional[Case]:
    """Update arbitrary fields on a case. Always refreshes last_updated."""
    fields["last_updated"] = date.today().isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [case_number]

    with get_connection() as conn:
        conn.execute(
            f"UPDATE cases SET {set_clause} WHERE case_number = ?", values
        )
        conn.commit()
    return get_case(case_number)


def delete_case(case_number: str) -> bool:
    with get_connection() as conn:
        cur = conn.execute(
            "DELETE FROM cases WHERE case_number = ?", (case_number,)
        )
        conn.commit()
    return cur.rowcount > 0


def get_stale_cases(threshold_days: int) -> list[Case]:
    cutoff = (date.today() - timedelta(days=threshold_days)).isoformat()
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM cases
            WHERE last_updated <= ? AND status NOT IN ('Settled', 'Closed')
            ORDER BY last_updated ASC
            """,
            (cutoff,),
        ).fetchall()
    return [_row_to_case(r) for r in rows]


# ---------------------------------------------------------------------------
# Config helpers
# ---------------------------------------------------------------------------

DEFAULT_CONFIG = {
    "stale_threshold_days": 30,
    "smtp_host": "smtp.office365.com",
    "smtp_port": 587,
    "smtp_user": "",
    "smtp_password": "",
    "email_from": "",
    "email_to": [],
}


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        save_config(DEFAULT_CONFIG)
        return DEFAULT_CONFIG.copy()
    with open(CONFIG_PATH) as f:
        data = json.load(f)
    # Merge with defaults to handle new keys added in updates
    return {**DEFAULT_CONFIG, **data}


def save_config(cfg: dict):
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2)
