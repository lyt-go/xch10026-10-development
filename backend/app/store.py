"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 事务上下文可以嵌套（例如移交单动作里同时改标定签证和物探测线），
        # 所有层的暂存都挂到最外层这次 BEGIN IMMEDIATE 上，退出时统一提交/回滚。
        self.pending: ContextVar[dict[str, list] | None] = ContextVar(
            "workbench_pending_modules", default=None
        )
        # 事务里复用同一条 sqlite 连接（同线程、显式关闭），避免并发写互相看不到暂存。
        self._conn: ContextVar[sqlite3.Connection | None] = ContextVar(
            "workbench_transaction_connection", default=None
        )
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        pending = self.pending.get()
        if pending is not None:
            # 已在事务内：并入外层事务，不单独开库、不提前提交。
            # 不在这里预置空列表——模块记录在首次 rows() 时才按需加载，
            # 否则会把未改动的模块误当成「空记录」写回。
            yield
            return
        db = self.connect()
        token = self._conn.set(db)
        try:
            db.execute("BEGIN IMMEDIATE")
            pending = {module: self.read(db, module)}
            pending_token = self.pending.set(pending)
            try:
                yield
                for name, records in pending.items():
                    db.execute(
                        "UPDATE modules SET records=? WHERE name=?",
                        (json.dumps(records, ensure_ascii=False), name),
                    )
                db.commit()
            finally:
                self.pending.reset(pending_token)
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()
            self._conn.reset(token)

    def read(self, db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        pending = self.pending.get()
        if pending is not None:
            # 事务内：先看本事务已暂存的记录，再回落到同一条连接上的原始快照，
            # 保证同一事务里先改后读能读到最新值。
            if module in pending:
                return pending[module]
            records = self.read(self._conn.get(), module)
            pending[module] = records
            return records
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def append(self, module, entry):
        """把新记录写进当前事务（新建记录只在事务内可见，退出时随事务一起提交）。"""
        self.rows(module).append(entry)
        return entry

    def next_id(self, module):
        rows = self.rows(module)
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
