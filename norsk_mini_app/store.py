"""Norwegian dictionary index and SQLite persistence for starred words and progress."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_PATH = BASE_DIR / "data" / "norwegian_db.json"
DEFAULT_DB_PATH = BASE_DIR / "data" / "norsk_app.sqlite3"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalize_token(word: str) -> str:
    cleaned = re.sub(r"[^\wæøåÆØÅ-]", "", word.strip().lower())
    return cleaned


class NorwegianRepository:
    def __init__(self, data_path: Path = DEFAULT_DATA_PATH, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.data_path = Path(data_path)
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.data_path.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)

        self.words: list[dict[str, Any]] = raw["words"]
        self.texts: list[dict[str, Any]] = raw["texts"]
        self.grammar: list[dict[str, Any]] = raw["grammar"]
        self.exercises: list[dict[str, Any]] = raw["exercises"]
        self.tense_guide: list[dict[str, Any]] = raw.get("tense_guide", [])
        self.practice_packs: list[dict[str, Any]] = raw.get("practice_packs", [])
        self.modules: dict[str, Any] = raw.get("modules", {})

        self._by_lemma: dict[str, dict[str, Any]] = {}
        self._form_index: dict[str, str] = {}
        for entry in self.words:
            lemma = entry["lemma"].lower()
            self._by_lemma[lemma] = entry
            self._form_index[lemma] = lemma
            for val in entry.get("forms", {}).values():
                for part in re.split(r"[\s,/]+", str(val)):
                    token = _normalize_token(part)
                    if token and token not in {"en", "ei", "et", "å", "har", "mer", "mest"}:
                        self._form_index[token] = lemma

        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS starred_words (
                    user_id TEXT NOT NULL,
                    lemma TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, lemma)
                );

                CREATE TABLE IF NOT EXISTS exercise_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    exercise_id TEXT NOT NULL,
                    is_correct INTEGER NOT NULL,
                    submitted_answer TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS read_texts (
                    user_id TEXT NOT NULL,
                    text_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, text_id)
                );

                CREATE TABLE IF NOT EXISTS completed_grammar (
                    user_id TEXT NOT NULL,
                    grammar_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, grammar_id)
                );

                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    preferred_lang TEXT NOT NULL DEFAULT 'ru',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS activity_log (
                    user_id TEXT NOT NULL,
                    activity_date TEXT NOT NULL,
                    actions_count INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY (user_id, activity_date)
                );

                CREATE TABLE IF NOT EXISTS completed_packs (
                    user_id TEXT NOT NULL,
                    pack_id TEXT NOT NULL,
                    best_percent INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, pack_id)
                );
                """
            )
            conn.commit()

    def lookup_word(self, token: str) -> dict[str, Any] | None:
        norm = _normalize_token(token)
        if not norm:
            return None
        lemma = self._form_index.get(norm)
        if not lemma:
            return None
        return self._by_lemma.get(lemma)

    def search_dictionary(self, query: str, lang: str = "ru", direction: str = "auto") -> list[dict[str, Any]]:
        q = query.strip().lower()
        if not q:
            return self.words

        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        def _add(entry: dict[str, Any]) -> None:
            if entry["lemma"] not in seen:
                seen.add(entry["lemma"])
                results.append(entry)

        # Direct inflected-form match first
        exact = self.lookup_word(q)
        if exact and direction in {"auto", "no"}:
            _add(exact)

        for entry in self.words:
            lemma_match = q in entry["lemma"].lower() or any(
                q in str(form).lower() for form in entry.get("forms", {}).values()
            )
            tr_map = entry.get("translations", {})
            if direction == "no":
                matched = lemma_match
            elif direction == "from":
                matched = q in str(tr_map.get(lang, "")).lower()
            else:
                matched = lemma_match or any(q in str(v).lower() for v in tr_map.values())
            if matched:
                _add(entry)
        return results

    def get_texts(self, level: str | None = None) -> list[dict[str, Any]]:
        if not level or level.upper() == "ALL":
            return self.texts
        return [t for t in self.texts if t["level"].upper() == level.upper()]

    def get_modules(self) -> dict[str, Any]:
        gender_cards: list[dict[str, Any]] = []
        for w in self.words:
            pos = w.get("pos", "")
            if not pos.startswith("substantiv"):
                continue
            indef = str(w.get("forms", {}).get("ubestemt entall", ""))
            if indef.startswith("en ") or indef.startswith("en/ei "):
                gender = "en"
            elif indef.startswith("ei/en ") or indef.startswith("ei "):
                gender = "ei"
            elif indef.startswith("et "):
                gender = "et"
            else:
                continue
            gender_cards.append({
                "lemma": w["lemma"],
                "gender": gender,
                "indef": indef,
                "def_form": w.get("forms", {}).get("bestemt entall", ""),
                "translations": w["translations"],
                "level": w["level"],
            })
        return {**self.modules, "gender_cards": gender_cards}

    def get_grammar(self, level: str | None = None) -> list[dict[str, Any]]:
        if not level or level.upper() == "ALL":
            return self.grammar
        return [g for g in self.grammar if g["level"].upper() == level.upper()]

    def get_verbs(self, level: str | None = None, query: str = "") -> dict[str, Any]:
        verbs = [w for w in self.words if w.get("pos", "").lower() == "verb"]
        if level and level.upper() != "ALL":
            verbs = [v for v in verbs if v["level"].upper() == level.upper()]
        q = query.strip().lower()
        if q:
            verbs = [
                v for v in verbs
                if q in v["lemma"].lower()
                or any(q in str(f).lower() for f in v.get("forms", {}).values())
                or any(q in str(tr).lower() for tr in v.get("translations", {}).values())
            ]
        return {"tense_guide": self.tense_guide, "verbs": verbs}

    def get_practice_packs(self, user_id: str, level: str = "A1") -> list[dict[str, Any]]:
        packs = [p for p in self.practice_packs if p["level"].upper() == level.upper()]
        packs.sort(key=lambda x: x["order"])
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT pack_id, best_percent FROM completed_packs WHERE user_id = ?", (user_id,)
            ).fetchall()
        done_map = {r["pack_id"]: int(r["best_percent"]) for r in rows}

        enriched: list[dict[str, Any]] = []
        prev_passed = True
        for p in packs:
            best = done_map.get(p["id"], 0)
            passed = best >= 75
            enriched.append({
                **p,
                "unlocked": prev_passed,
                "passed": passed,
                "best_percent": best,
            })
            prev_passed = passed
        return enriched

    def submit_practice_pack(self, user_id: str, pack_id: str, answers: dict[str, str]) -> dict[str, Any] | None:
        pack = next((p for p in self.practice_packs if p["id"] == pack_id), None)
        if not pack:
            return None
        questions = pack.get("questions", [])
        correct_count = 0
        details: list[dict[str, Any]] = []
        for q in questions:
            user_ans = str(answers.get(q["id"], "")).strip()
            is_ok = user_ans.lower() == str(q["answer"]).strip().lower()
            if is_ok:
                correct_count += 1
            details.append({
                "id": q["id"],
                "correct": is_ok,
                "submitted": user_ans,
                "answer": q["answer"],
                "explanation": q.get("explanation", {}),
                "examples": q.get("examples", []),
            })
        total = len(questions)
        percent = round((correct_count / total) * 100) if total else 0
        passed = percent >= 75

        if passed:
            with closing(self._connect()) as conn:
                conn.execute(
                    """
                    INSERT INTO completed_packs (user_id, pack_id, best_percent, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id, pack_id) DO UPDATE SET
                        best_percent = MAX(best_percent, excluded.best_percent)
                    """,
                    (user_id, pack_id, percent, _utc_now()),
                )
                conn.commit()
            self.record_activity(user_id)

        same_level = sorted([p for p in self.practice_packs if p["level"] == pack["level"]], key=lambda x: x["order"])
        pos = next((i for i, p in enumerate(same_level) if p["id"] == pack_id), -1)
        next_pack_id = same_level[pos + 1]["id"] if 0 <= pos < len(same_level) - 1 else None

        return {
            "pack_id": pack_id,
            "score": correct_count,
            "total": total,
            "percent": percent,
            "passed": passed,
            "results": details,
            "next_pack_id": next_pack_id,
            "packs": self.get_practice_packs(user_id, pack["level"]),
        }

    def get_exercises(self, level: str | None = None, difficulty: str | None = None) -> list[dict[str, Any]]:
        items = self.exercises
        if level and level.upper() != "ALL":
            items = [e for e in items if e["level"].upper() == level.upper()]
        if difficulty and difficulty.lower() != "all":
            items = [e for e in items if e["difficulty"].lower() == difficulty.lower()]
        return items

    def check_answer(self, user_id: str, exercise_id: str, submitted: str) -> dict[str, Any] | None:
        target = next((e for e in self.exercises if e["id"] == exercise_id), None)
        if not target:
            return None
        sub = submitted.strip().lower()
        ans = target["answer"].strip().lower()
        is_correct = sub == ans or (ans.startswith("ei ") and sub == "en " + ans[3:])
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO exercise_attempts (user_id, exercise_id, is_correct, submitted_answer, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, exercise_id, 1 if is_correct else 0, submitted.strip(), _utc_now()),
            )
            conn.commit()
        self.record_activity(user_id)
        return {
            "correct": is_correct,
            "answer": target["answer"],
            "explanation": target["explanation"],
            "examples": target["examples"],
        }

    def list_starred(self, user_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT lemma FROM starred_words WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
        return [self._by_lemma[r["lemma"]] for r in rows if r["lemma"] in self._by_lemma]

    def toggle_starred(self, user_id: str, lemma: str) -> dict[str, Any] | None:
        entry = self.lookup_word(lemma)
        if not entry:
            return None
        canon = entry["lemma"].lower()
        with closing(self._connect()) as conn:
            existing = conn.execute(
                "SELECT 1 FROM starred_words WHERE user_id = ? AND lemma = ?",
                (user_id, canon),
            ).fetchone()
            if existing:
                conn.execute("DELETE FROM starred_words WHERE user_id = ? AND lemma = ?", (user_id, canon))
                starred = False
            else:
                conn.execute(
                    "INSERT INTO starred_words (user_id, lemma, created_at) VALUES (?, ?, ?)",
                    (user_id, canon, _utc_now()),
                )
                starred = True
            conn.commit()
        return {"lemma": entry["lemma"], "starred": starred}

    def get_stats(self, user_id: str) -> dict[str, Any]:
        with closing(self._connect()) as conn:
            total = conn.execute(
                "SELECT COUNT(*) AS c FROM exercise_attempts WHERE user_id = ?", (user_id,)
            ).fetchone()["c"]
            correct = conn.execute(
                "SELECT COUNT(*) AS c FROM exercise_attempts WHERE user_id = ? AND is_correct = 1", (user_id,)
            ).fetchone()["c"]
            stars = conn.execute(
                "SELECT COUNT(*) AS c FROM starred_words WHERE user_id = ?", (user_id,)
            ).fetchone()["c"]
        return {
            "attempts": int(total),
            "correct": int(correct),
            "accuracy": round((correct / total) * 100) if total else 0,
            "starred_count": int(stars),
            "dictionary_size": len(self.words),
        }

    def toggle_text_read(self, user_id: str, text_id: str) -> dict[str, Any] | None:
        if not any(t["id"] == text_id for t in self.texts):
            return None
        with closing(self._connect()) as conn:
            exists = conn.execute(
                "SELECT 1 FROM read_texts WHERE user_id = ? AND text_id = ?",
                (user_id, text_id),
            ).fetchone()
            if exists:
                conn.execute("DELETE FROM read_texts WHERE user_id = ? AND text_id = ?", (user_id, text_id))
                read = False
            else:
                conn.execute(
                    "INSERT INTO read_texts (user_id, text_id, created_at) VALUES (?, ?, ?)",
                    (user_id, text_id, _utc_now()),
                )
                read = True
            conn.commit()
            if read:
                self.record_activity(user_id)
        return {"text_id": text_id, "read": read, "progress": self.get_progress(user_id)}

    def submit_text_quiz(self, user_id: str, text_id: str, answers: dict[str, str]) -> dict[str, Any] | None:
        target_idx = next((i for i, t in enumerate(self.texts) if t["id"] == text_id), None)
        if target_idx is None:
            return None
        tx = self.texts[target_idx]
        questions = tx.get("questions", [])
        if not questions:
            return None

        correct_count = 0
        details: list[dict[str, Any]] = []
        for q in questions:
            user_ans = str(answers.get(q["id"], "")).strip()
            is_ok = user_ans.lower() == str(q["answer"]).strip().lower()
            if is_ok:
                correct_count += 1
            details.append({
                "id": q["id"],
                "correct": is_ok,
                "submitted": user_ans,
                "answer": q["answer"],
                "explanation": q.get("explanation", {}),
            })

        total = len(questions)
        percent = round((correct_count / total) * 100) if total else 0
        passed = percent >= 75

        if passed:
            with closing(self._connect()) as conn:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO read_texts (user_id, text_id, created_at)
                    VALUES (?, ?, ?)
                    """,
                    (user_id, text_id, _utc_now()),
                )
                conn.commit()
            self.record_activity(user_id)

        # Find next text in the same level (or null if last)
        same_level = [t for t in self.texts if t["level"] == tx["level"]]
        pos_in_level = next((i for i, t in enumerate(same_level) if t["id"] == text_id), -1)
        next_text_id = same_level[pos_in_level + 1]["id"] if 0 <= pos_in_level < len(same_level) - 1 else None

        return {
            "text_id": text_id,
            "score": correct_count,
            "total": total,
            "percent": percent,
            "passed": passed,
            "results": details,
            "next_text_id": next_text_id,
            "progress": self.get_progress(user_id),
        }

    def toggle_grammar_done(self, user_id: str, grammar_id: str) -> dict[str, Any] | None:
        if not any(g["id"] == grammar_id for g in self.grammar):
            return None
        with closing(self._connect()) as conn:
            exists = conn.execute(
                "SELECT 1 FROM completed_grammar WHERE user_id = ? AND grammar_id = ?",
                (user_id, grammar_id),
            ).fetchone()
            if exists:
                conn.execute("DELETE FROM completed_grammar WHERE user_id = ? AND grammar_id = ?", (user_id, grammar_id))
                done = False
            else:
                conn.execute(
                    "INSERT INTO completed_grammar (user_id, grammar_id, created_at) VALUES (?, ?, ?)",
                    (user_id, grammar_id, _utc_now()),
                )
                done = True
            conn.commit()
            if done:
                self.record_activity(user_id)
        return {"grammar_id": grammar_id, "done": done, "progress": self.get_progress(user_id)}

    def get_progress(self, user_id: str) -> dict[str, Any]:
        with closing(self._connect()) as conn:
            read_ids = {
                r["text_id"]
                for r in conn.execute("SELECT text_id FROM read_texts WHERE user_id = ?", (user_id,)).fetchall()
            }
            grammar_ids = {
                r["grammar_id"]
                for r in conn.execute(
                    "SELECT grammar_id FROM completed_grammar WHERE user_id = ?", (user_id,)
                ).fetchall()
            }
            passed_ex_ids = {
                r["exercise_id"]
                for r in conn.execute(
                    "SELECT DISTINCT exercise_id FROM exercise_attempts WHERE user_id = ? AND is_correct = 1",
                    (user_id,),
                ).fetchall()
            }

        levels = ["A1", "A2", "B1", "B2", "C1"]
        unlocked: list[str] = []
        by_level: dict[str, dict[str, Any]] = {}
        prev_completed = True

        for lv in levels:
            lv_texts = [t["id"] for t in self.texts if t["level"] == lv]
            lv_grammar = [g["id"] for g in self.grammar if g["level"] == lv]
            lv_ex = [e["id"] for e in self.exercises if e["level"] == lv]

            texts_done = sum(1 for tid in lv_texts if tid in read_ids)
            grammar_done = sum(1 for gid in lv_grammar if gid in grammar_ids)
            ex_done = sum(1 for eid in lv_ex if eid in passed_ex_ids)

            total_items = len(lv_texts) + len(lv_grammar) + len(lv_ex)
            done_items = texts_done + grammar_done + ex_done
            is_unlocked = prev_completed
            is_complete = (
                texts_done >= len(lv_texts)
                and grammar_done >= len(lv_grammar)
                and ex_done >= len(lv_ex)
            )
            if is_unlocked:
                unlocked.append(lv)
            by_level[lv] = {
                "unlocked": is_unlocked,
                "completed": is_complete,
                "percent": round((done_items / total_items) * 100) if total_items else 0,
                "texts_done": texts_done,
                "texts_total": len(lv_texts),
                "grammar_done": grammar_done,
                "grammar_total": len(lv_grammar),
                "exercises_done": ex_done,
                "exercises_total": len(lv_ex),
            }
            prev_completed = is_unlocked and is_complete

        return {
            "unlocked_levels": unlocked,
            "by_level": by_level,
            "read_text_ids": sorted(read_ids),
            "completed_grammar_ids": sorted(grammar_ids),
            "passed_exercise_ids": sorted(passed_ex_ids),
        }

    @staticmethod
    def _today_iso() -> str:
        return datetime.now(timezone.utc).date().isoformat()

    def record_activity(self, user_id: str) -> None:
        today = self._today_iso()
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO activity_log (user_id, activity_date, actions_count)
                VALUES (?, ?, 1)
                ON CONFLICT(user_id, activity_date) DO UPDATE SET
                    actions_count = actions_count + 1
                """,
                (user_id, today),
            )
            conn.commit()

    def get_streak_info(self, user_id: str) -> dict[str, Any]:
        from datetime import timedelta
        today = datetime.now(timezone.utc).date()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT activity_date, actions_count FROM activity_log WHERE user_id = ? ORDER BY activity_date DESC",
                (user_id,),
            ).fetchall()
        counts_by_date = {r["activity_date"]: int(r["actions_count"]) for r in rows}

        streak = 0
        cursor = today if today.isoformat() in counts_by_date else today - timedelta(days=1)
        while cursor.isoformat() in counts_by_date:
            streak += 1
            cursor -= timedelta(days=1)

        last_7 = []
        for offset in range(6, -1, -1):
            d = today - timedelta(days=offset)
            iso = d.isoformat()
            last_7.append({
                "date": iso,
                "label": d.strftime("%a")[:2],
                "count": counts_by_date.get(iso, 0),
                "active": iso in counts_by_date,
            })

        return {
            "streak_days": streak,
            "active_today": today.isoformat() in counts_by_date,
            "total_active_days": len(counts_by_date),
            "last_7_days": last_7,
        }

    @staticmethod
    def _hash_password(password: str, salt: str | None = None) -> str:
        use_salt = salt or secrets.token_hex(16)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), use_salt.encode("utf-8"), 120_000)
        return f"{use_salt}${dk.hex()}"

    @classmethod
    def _verify_password(cls, password: str, stored_hash: str) -> bool:
        try:
            salt, _ = stored_hash.split("$", 1)
        except ValueError:
            return False
        candidate = cls._hash_password(password, salt=salt)
        return secrets.compare_digest(candidate, stored_hash)

    def register_user(self, name: str, email: str, password: str, preferred_lang: str = "ru") -> tuple[dict[str, Any] | None, str | None]:
        clean_name = name.strip()
        clean_email = email.strip().lower()
        if len(clean_name) < 2:
            return None, "Name must be at least 2 characters"
        if "@" not in clean_email or "." not in clean_email:
            return None, "Please enter a valid email address"
        if len(password) < 6:
            return None, "Password must be at least 6 characters"
        user_id = f"u_{secrets.token_hex(8)}"
        pw_hash = self._hash_password(password)
        try:
            with closing(self._connect()) as conn:
                conn.execute(
                    """
                    INSERT INTO users (id, name, email, password_hash, preferred_lang, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, clean_name, clean_email, pw_hash, preferred_lang, _utc_now()),
                )
                conn.commit()
        except sqlite3.IntegrityError:
            return None, "Email is already registered"
        return {"user_id": user_id, "name": clean_name, "email": clean_email, "preferred_lang": preferred_lang}, None

    def login_user(self, email: str, password: str) -> tuple[dict[str, Any] | None, str | None]:
        clean_email = email.strip().lower()
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (clean_email,)).fetchone()
        if not row or not self._verify_password(password, row["password_hash"]):
            return None, "Invalid email or password"
        return {
            "user_id": row["id"],
            "name": row["name"],
            "email": row["email"],
            "preferred_lang": row["preferred_lang"],
        }, None

    def upsert_google_user(self, email: str, name: str, preferred_lang: str = "ru") -> dict[str, Any]:
        clean_email = email.strip().lower()
        clean_name = name.strip() or clean_email.split("@")[0]
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (clean_email,)).fetchone()
            if row:
                return {
                    "user_id": row["id"],
                    "name": row["name"],
                    "email": row["email"],
                    "preferred_lang": row["preferred_lang"],
                    "provider": "google",
                }
            user_id = f"g_{secrets.token_hex(8)}"
            placeholder_hash = f"google${secrets.token_hex(16)}"
            conn.execute(
                """
                INSERT INTO users (id, name, email, password_hash, preferred_lang, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, clean_name, clean_email, placeholder_hash, preferred_lang, _utc_now()),
            )
            conn.commit()
        return {
            "user_id": user_id,
            "name": clean_name,
            "email": clean_email,
            "preferred_lang": preferred_lang,
            "provider": "google",
        }
