"""학습 기록 저장소.

- SheetStore: 구글 시트(서비스 계정)에 저장. 배포용.
- LocalStore: data/store.json 에 저장. 시트 설정 전 로컬 체험용.

기록(records)은 지우지 않고 계속 쌓는 로그입니다. 같은 활동(act_id)을 여러 번 하면
행이 여러 개 생기고, 화면에서는 가장 마지막 행을 '현재 상태'로 씁니다.
구글 시트 API는 분당 쓰기 횟수 제한이 있어서, 여러 학생의 기록을 몇 초 모았다가 한 번에 씁니다.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))

REC_COLS = ["timestamp", "user_key", "student_id", "name", "is_test", "act_id", "type", "page", "title",
            "question", "answer", "correct", "attempts", "first_ok", "extra", "uid"]
FB_COLS = ["user_key", "act_id", "score", "comment", "updated_at", "teacher"]
USER_COLS = ["user_key", "email", "student_id", "name", "is_test", "role", "first_seen", "last_seen"]
SHEETS = {"records": REC_COLS, "feedback": FB_COLS, "users": USER_COLS}


def now() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")


def as_bool(v) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes", "y", "o")


def _norm(row: dict, cols: list[str]) -> dict:
    return {c: ("" if row.get(c) is None else row.get(c)) for c in cols}


class _Base:
    kind = "base"

    def __init__(self):
        self._lock = threading.RLock()
        self._buf: list[dict] = []

    # ---- 기록 ----
    def append_records(self, rows: list[dict]):
        with self._lock:
            self._buf.extend(_norm(r, REC_COLS) for r in rows)
        self.flush(force=False)

    def records(self, user_key: str | None = None) -> list[dict]:
        with self._lock:
            rows = self._read("records") + list(self._buf)
        return [r for r in rows if user_key is None or r.get("user_key") == user_key]

    # ---- 피드백 ----
    def feedback(self, user_key: str | None = None) -> list[dict]:
        rows = self._read("feedback")
        return [r for r in rows if user_key is None or r.get("user_key") == user_key]

    def upsert_feedback(self, items: list[dict]):
        """items: [{user_key, act_id, score, comment, teacher}]"""
        self._upsert("feedback", FB_COLS, [dict(i, updated_at=now()) for i in items], keys=("user_key", "act_id"))

    # ---- 사용자 ----
    def users(self) -> list[dict]:
        return self._read("users")

    def upsert_user(self, row: dict):
        self._upsert("users", USER_COLS, [row], keys=("user_key",))

    def delete_user_data(self, user_key: str):
        with self._lock:
            self._buf = [r for r in self._buf if r.get("user_key") != user_key]
        for name in ("records", "feedback"):
            self._rewrite(name, [r for r in self._read(name, fresh=True) if r.get("user_key") != user_key])

    # 하위 클래스가 구현
    def flush(self, force: bool = False): ...
    def _read(self, name: str, fresh: bool = False) -> list[dict]: ...
    def _upsert(self, name, cols, rows, keys): ...
    def _rewrite(self, name, rows): ...


class LocalStore(_Base):
    kind = "local"

    def __init__(self, path: str | Path):
        super().__init__()
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data = {k: [] for k in SHEETS}
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text("utf-8")))
            except Exception:
                pass

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    def flush(self, force: bool = False):
        with self._lock:
            if self._buf:
                self.data["records"].extend(self._buf)
                self._buf = []
                self._save()

    def _read(self, name, fresh=False):
        with self._lock:
            return [dict(r) for r in self.data.get(name, [])]

    def _upsert(self, name, cols, rows, keys):
        with self._lock:
            table = self.data.setdefault(name, [])
            for row in rows:
                row = _norm(row, cols)
                hit = next((r for r in table if all(str(r.get(k)) == str(row[k]) for k in keys)), None)
                if hit:
                    hit.update({k: v for k, v in row.items() if v != "" or k in ("comment", "score")})
                else:
                    table.append(row)
            self._save()

    def _rewrite(self, name, rows):
        with self._lock:
            self.data[name] = rows
            self._save()


class SheetStore(_Base):
    kind = "sheets"
    FLUSH_EVERY = 4.0   # 초: 이 간격으로 모아서 한 번에 씀
    CACHE_TTL = 15.0    # 초: 읽기 캐시

    def __init__(self, service_account: dict, spreadsheet_id: str):
        super().__init__()
        import gspread

        self._gspread = gspread
        self.gc = gspread.service_account_from_dict(service_account)
        self.sh = self.gc.open_by_key(spreadsheet_id)
        self.url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}"
        self.ws = {}
        existing = {w.title: w for w in self.sh.worksheets()}
        for name, cols in SHEETS.items():
            ws = existing.get(name) or self.sh.add_worksheet(title=name, rows=1000, cols=len(cols))
            if ws.row_values(1) != cols:
                ws.update(values=[cols], range_name="A1")
            self.ws[name] = ws
        self._cache: dict[str, tuple[float, list[dict]]] = {}
        self._last_flush = 0.0
        t = threading.Thread(target=self._flusher, daemon=True)
        t.start()

    def _retry(self, fn, *a, **kw):
        for i in range(4):
            try:
                return fn(*a, **kw)
            except self._gspread.exceptions.APIError as e:  # 429 등 일시 오류
                code = getattr(getattr(e, "response", None), "status_code", 0)
                if code in (429, 500, 503) and i < 3:
                    time.sleep(2 ** i * 1.5)
                    continue
                raise

    def _flusher(self):
        while True:
            time.sleep(self.FLUSH_EVERY)
            try:
                self.flush(force=True)
            except Exception:
                pass

    def flush(self, force: bool = False):
        with self._lock:
            if not self._buf:
                return
            if not force and time.time() - self._last_flush < self.FLUSH_EVERY and len(self._buf) < 30:
                return
            rows, self._buf = self._buf, []
            self._last_flush = time.time()
        try:
            self._retry(self.ws["records"].append_rows, [[r[c] for c in REC_COLS] for r in rows],
                        value_input_option="RAW")
            with self._lock:
                cached = self._cache.get("records")
                if cached:
                    self._cache["records"] = (cached[0], cached[1] + rows)
        except Exception:
            with self._lock:  # 실패하면 다음에 다시 시도
                self._buf = rows + self._buf
            raise

    def _read(self, name, fresh=False):
        with self._lock:
            hit = self._cache.get(name)
            if hit and not fresh and time.time() - hit[0] < self.CACHE_TTL:
                return [dict(r) for r in hit[1]]
        vals = self._retry(self.ws[name].get_all_values)
        cols = SHEETS[name]
        rows = [dict(zip(cols, v + [""] * (len(cols) - len(v)))) for v in vals[1:] if any(v)]
        with self._lock:
            self._cache[name] = (time.time(), rows)
        return [dict(r) for r in rows]

    def _upsert(self, name, cols, rows, keys):
        with self._lock:
            table = self._read(name, fresh=True)
            ws = self.ws[name]
            appends = []
            for row in rows:
                row = _norm(row, cols)
                idx = next((i for i, r in enumerate(table) if all(str(r.get(k)) == str(row[k]) for k in keys)), None)
                if idx is None:
                    appends.append([row[c] for c in cols])
                    table.append(row)
                else:
                    merged = {**table[idx], **{k: v for k, v in row.items() if v != "" or k in ("comment", "score")}}
                    table[idx] = merged
                    r = idx + 2
                    self._retry(ws.update, values=[[merged[c] for c in cols]], range_name=f"A{r}")
            if appends:
                self._retry(ws.append_rows, appends, value_input_option="RAW")
            self._cache[name] = (time.time(), table)

    def _rewrite(self, name, rows):
        cols = SHEETS[name]
        with self._lock:
            ws = self.ws[name]
            self._retry(ws.clear)
            self._retry(ws.update, values=[cols] + [[r.get(c, "") for c in cols] for r in rows], range_name="A1")
            self._cache[name] = (time.time(), rows)


# ---------- 기록 해석 도우미 ----------
def latest_items(rows: list[dict]) -> dict:
    """act_id 별 마지막 기록 → 학습 화면이 쓰는 형태로."""
    items = {}
    for r in rows:
        if not r.get("act_id") or r.get("type") == "챗봇 질문":
            continue
        try:
            extra = json.loads(r["extra"]) if r.get("extra") else {}
        except Exception:
            extra = {}
        items[r["act_id"]] = {
            "act_id": r["act_id"], "type": r.get("type", ""), "page": r.get("page", ""), "title": r.get("title", ""),
            "q": r.get("question", ""), "a": r.get("answer", ""),
            "ok": as_bool(r.get("correct")) if str(r.get("correct", "")) != "" else None,
            "attempts": int(float(r.get("attempts") or 0) or 0), "first_ok": as_bool(r.get("first_ok")),
            "level": extra.get("level"), "extra": extra, "t": r.get("timestamp", ""),
        }
    return items
