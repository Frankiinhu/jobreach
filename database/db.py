"""Camada fina sobre sqlite3. O banco é criado e inicializado automaticamente."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

from database.models import SCHEMA, TABLES

MIGRATIONS: dict[int, list[tuple[str, str, str]]] = {
    2: [
        ("opportunities", "highlight_projects_json", "TEXT"),
        ("opportunities", "posting_checked_at", "TEXT"),
        ("emails", "reply_kind", "TEXT"),
    ],
    3: [
        ("opportunities", "semantic_score", "REAL"),
        ("opportunities", "combined_score", "REAL"),
    ],
}


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(SCHEMA)
        self._apply_migrations()
        self.conn.commit()

    def _apply_migrations(self) -> None:
        cur_version = int(self.conn.execute("PRAGMA user_version").fetchone()[0])
        for version in sorted(MIGRATIONS):
            if version <= cur_version:
                continue
            for table, col, col_type in MIGRATIONS[version]:
                cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})").fetchall()}
                if col not in cols:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
            self.conn.execute(f"PRAGMA user_version = {version}")
            cur_version = version

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # -- básico -----------------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        cur = self.conn.execute(sql, tuple(params))
        self.conn.commit()
        return cur

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> Optional[dict]:
        row = self.conn.execute(sql, tuple(params)).fetchone()
        return dict(row) if row else None

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        row = self.conn.execute(sql, tuple(params)).fetchone()
        return row[0] if row else None

    # -- CRUD ------------------------------------------------------------
    @staticmethod
    def _check_table(table: str) -> None:
        if table not in TABLES:
            raise ValueError(f"tabela desconhecida: {table}")

    def insert(self, table: str, data: dict) -> int:
        self._check_table(table)
        cols = ", ".join(data)
        marks = ", ".join("?" for _ in data)
        cur = self.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(data.values()))
        if cur.lastrowid is None:
            raise RuntimeError(f"falha ao obter lastrowid ao inserir em {table}")
        return int(cur.lastrowid)

    def update(self, table: str, row_id: int, data: dict) -> None:
        self._check_table(table)
        if not data:
            return
        sets = ", ".join(f"{c} = ?" for c in data)
        self.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*data.values(), row_id])

    def delete(self, table: str, row_id: int) -> None:
        self._check_table(table)
        self.execute(f"DELETE FROM {table} WHERE id = ?", [row_id])

    def get(self, table: str, row_id: int) -> Optional[dict]:
        self._check_table(table)
        return self.one(f"SELECT * FROM {table} WHERE id = ?", [row_id])

    # -- auditoria -------------------------------------------------------
    def event(self, entity: str, entity_id: Optional[int], type_: str, detail: str = "") -> None:
        self.execute(
            "INSERT INTO events (ts, entity, entity_id, type, detail) VALUES (?,?,?,?,?)",
            [now_iso(), entity, entity_id, type_, detail],
        )

    # -- exportação ------------------------------------------------------
    def dataframe(self, sql: str, params: Iterable[Any] = ()):
        import pandas as pd

        return pd.DataFrame(self.query(sql, params))

    def export_csv(self, table: str, path: str) -> int:
        self._check_table(table)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        df = self.dataframe(f"SELECT * FROM {table}")
        df.to_csv(path, index=False, encoding="utf-8-sig")  # utf-8-sig abre bem no Excel
        return len(df)

    def close(self) -> None:
        self.conn.close()
