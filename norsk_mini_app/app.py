"""FastAPI server for the NorskLearn Telegram Mini App."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

try:
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

from norsk_mini_app.store import DEFAULT_DB_PATH, NorwegianRepository

STATIC_DIR = Path(__file__).resolve().parent / "static"


class StarRequest(BaseModel):
    user_id: str = "demo"
    lemma: str


class AnswerRequest(BaseModel):
    user_id: str = "demo"
    exercise_id: str
    answer: str


class TextReadRequest(BaseModel):
    user_id: str = "demo"
    text_id: str


class TextQuizSubmitRequest(BaseModel):
    user_id: str = "demo"
    answers: dict[str, str]


class GrammarDoneRequest(BaseModel):
    user_id: str = "demo"
    grammar_id: str


class RegisterRequest(BaseModel):
    name: str
    email: str
    password: str
    preferred_lang: str = "ru"


class LoginRequest(BaseModel):
    email: str
    password: str


class GoogleAuthRequest(BaseModel):
    id_token: str
    preferred_lang: str = "ru"


def create_app(db_path: Path | None = None) -> FastAPI:
    env_db = os.getenv("NORSK_DB_PATH", "").strip()
    repo = NorwegianRepository(db_path=db_path or (Path(env_db) if env_db else DEFAULT_DB_PATH))

    app = FastAPI(title="NorskLearn Telegram Mini App", version="1.0.0")
    app.state.repo = repo

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/texts")
    def list_texts(level: str = Query(default="ALL")) -> list[dict[str, Any]]:
        return repo.get_texts(level)

    @app.post("/api/texts/{text_id}/submit")
    def submit_text_quiz(text_id: str, payload: TextQuizSubmitRequest) -> dict[str, Any]:
        res = repo.submit_text_quiz(payload.user_id, text_id, payload.answers)
        if not res:
            raise HTTPException(status_code=404, detail="Text not found")
        return res

    @app.get("/api/grammar")
    def list_grammar(level: str = Query(default="ALL")) -> list[dict[str, Any]]:
        return repo.get_grammar(level)

    @app.get("/api/modules")
    def get_modules() -> dict[str, Any]:
        return repo.get_modules()

    @app.get("/api/extras")
    def get_extras() -> dict[str, Any]:
        import json as _json
        extras_path = Path(__file__).resolve().parent / "data" / "extras.json"
        if not extras_path.exists():
            return {}
        return _json.loads(extras_path.read_text(encoding="utf-8"))

    @app.get("/api/verbs")
    def list_verbs(
        level: str = Query(default="ALL"),
        q: str = Query(default=""),
    ) -> dict[str, Any]:
        return repo.get_verbs(level, q)

    @app.get("/api/exercises")
    def list_exercises(
        level: str = Query(default="ALL"),
        difficulty: str = Query(default="all"),
    ) -> list[dict[str, Any]]:
        return repo.get_exercises(level, difficulty)

    @app.get("/api/practice-packs")
    def list_practice_packs(
        level: str = Query(default="A1"),
        user_id: str = Query(default="demo"),
    ) -> list[dict[str, Any]]:
        return repo.get_practice_packs(user_id, level)

    @app.post("/api/practice-packs/{pack_id}/submit")
    def submit_practice_pack(pack_id: str, payload: TextQuizSubmitRequest) -> dict[str, Any]:
        res = repo.submit_practice_pack(payload.user_id, pack_id, payload.answers)
        if not res:
            raise HTTPException(status_code=404, detail="Practice pack not found")
        return res

    @app.post("/api/exercises/check")
    def check_exercise(payload: AnswerRequest) -> dict[str, Any]:
        result = repo.check_answer(payload.user_id, payload.exercise_id, payload.answer)
        if not result:
            raise HTTPException(status_code=404, detail="Exercise not found")
        return result

    @app.get("/api/dictionary/lookup")
    def lookup_word(word: str = Query(min_length=1)) -> dict[str, Any]:
        entry = repo.lookup_word(word)
        if not entry:
            raise HTTPException(status_code=404, detail="Word not found in dictionary")
        return entry

    @app.get("/api/dictionary/search")
    def search_dictionary(
        q: str = Query(default=""),
        lang: str = Query(default="ru"),
        direction: str = Query(default="auto"),
    ) -> list[dict[str, Any]]:
        return repo.search_dictionary(q, lang=lang, direction=direction)

    @app.get("/api/dictionary/ordbokene")
    async def ordbokene_suggest(q: str = Query(min_length=1)) -> dict[str, Any]:
        """Live fallback lookup against the official Norwegian Bokmål Ordbøkene API."""
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    "https://ord.uib.no/api/suggest",
                    params={"q": q.strip(), "dict": "bm", "n": 10, "include": "ei"},
                )
                resp.raise_for_status()
                payload = resp.json()
        except Exception:
            return {"query": q, "suggestions": [], "available": False}
        items: list[dict[str, str]] = []
        a_block = payload.get("a", {})
        for group_name in ("exact", "inflect", "freetext"):
            for pair in a_block.get(group_name, []):
                if isinstance(pair, list) and pair:
                    word = str(pair[0])
                    if not any(it["word"] == word for it in items):
                        items.append({"word": word, "match": group_name})
        return {"query": q, "suggestions": items[:10], "available": True}

    @app.post("/api/auth/register")
    def register(payload: RegisterRequest) -> dict[str, Any]:
        user, err = repo.register_user(payload.name, payload.email, payload.password, payload.preferred_lang)
        if err or not user:
            raise HTTPException(status_code=400, detail=err or "Registration failed")
        return user

    @app.post("/api/auth/login")
    def login(payload: LoginRequest) -> dict[str, Any]:
        user, err = repo.login_user(payload.email, payload.password)
        if err or not user:
            raise HTTPException(status_code=401, detail=err or "Invalid credentials")
        return user

    @app.get("/api/auth/config")
    def auth_config() -> dict[str, Any]:
        client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        return {"google_enabled": bool(client_id), "google_client_id": client_id}

    @app.post("/api/auth/google")
    async def google_auth(payload: GoogleAuthRequest) -> dict[str, Any]:
        expected_client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        if not expected_client_id:
            raise HTTPException(
                status_code=503,
                detail="Google Sign-In is not configured yet (set GOOGLE_CLIENT_ID in .env).",
            )
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    "https://oauth2.googleapis.com/tokeninfo",
                    params={"id_token": payload.id_token},
                )
                resp.raise_for_status()
                token_data = resp.json()
        except Exception as exc:
            raise HTTPException(status_code=401, detail="Invalid Google token") from exc

        if token_data.get("aud") != expected_client_id or token_data.get("email_verified") not in {"true", True}:
            raise HTTPException(status_code=401, detail="Google token verification failed")

        email = str(token_data.get("email", "")).strip()
        name = str(token_data.get("name", "")).strip() or email.split("@")[0]
        if not email:
            raise HTTPException(status_code=401, detail="Google account email missing")
        return repo.upsert_google_user(email=email, name=name, preferred_lang=payload.preferred_lang)

    @app.get("/api/starred")
    def get_starred(user_id: str = Query(default="demo")) -> list[dict[str, Any]]:
        return repo.list_starred(user_id)

    @app.post("/api/starred/toggle")
    def toggle_starred(payload: StarRequest) -> dict[str, Any]:
        res = repo.toggle_starred(payload.user_id, payload.lemma)
        if not res:
            raise HTTPException(status_code=404, detail="Word not found")
        return res

    @app.get("/api/stats")
    def get_stats(user_id: str = Query(default="demo")) -> dict[str, Any]:
        return repo.get_stats(user_id)

    @app.get("/api/progress")
    def get_progress(user_id: str = Query(default="demo")) -> dict[str, Any]:
        return repo.get_progress(user_id)

    @app.get("/api/home")
    def get_home(user_id: str = Query(default="demo")) -> dict[str, Any]:
        return {
            "progress": repo.get_progress(user_id),
            "stats": repo.get_stats(user_id),
            "streak": repo.get_streak_info(user_id),
        }

    @app.post("/api/progress/text")
    def toggle_text(payload: TextReadRequest) -> dict[str, Any]:
        res = repo.toggle_text_read(payload.user_id, payload.text_id)
        if not res:
            raise HTTPException(status_code=404, detail="Text not found")
        return res

    @app.post("/api/progress/grammar")
    def toggle_grammar(payload: GrammarDoneRequest) -> dict[str, Any]:
        res = repo.toggle_grammar_done(payload.user_id, payload.grammar_id)
        if not res:
            raise HTTPException(status_code=404, detail="Grammar lesson not found")
        return res

    @app.get("/api/tts")
    async def text_to_speech(
        text: str = Query(..., min_length=1, max_length=1200),
        rate: float = Query(default=0.95, ge=0.5, le=1.5),
        voice: str = Query(default="pernille"),
    ) -> FileResponse:
        import hashlib

        clean = " ".join(text.strip().split())
        if not clean:
            raise HTTPException(status_code=400, detail="Empty text")
        voice_id = "nb-NO-FinnNeural" if voice.lower() == "finn" else "nb-NO-PernilleNeural"
        pct = int(round((rate - 1.0) * 100))
        rate_str = f"{pct:+d}%"
        cache_dir = Path(__file__).resolve().parent / "data" / "tts_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(f"{voice_id}|{rate_str}|{clean}".encode("utf-8")).hexdigest()[:24]
        mp3_path = cache_dir / f"{digest}.mp3"
        if not mp3_path.exists() or mp3_path.stat().st_size == 0:
            import asyncio
            import uuid

            last_exc: Exception | None = None
            for _ in range(1):
                tmp_path = cache_dir / f"{digest}.{uuid.uuid4().hex}.tmp"
                try:
                    import edge_tts

                    async def _synth() -> bytes:
                        comm = edge_tts.Communicate(clean, voice_id, rate=rate_str)
                        chunks: list[bytes] = []
                        async for chunk in comm.stream():
                            if chunk["type"] == "audio":
                                chunks.append(chunk["data"])
                        return b"".join(chunks)

                    audio_bytes = await asyncio.wait_for(_synth(), timeout=2.5)
                    if audio_bytes:
                        tmp_path.write_bytes(audio_bytes)
                        os.replace(tmp_path, mp3_path)
                        last_exc = None
                        break
                    last_exc = RuntimeError("Empty audio received")
                except Exception as exc:
                    last_exc = exc
                finally:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError:
                        pass
            if last_exc is not None:
                try:
                    async with httpx.AsyncClient(timeout=8.0) as client:
                        g_res = await client.get(
                            "https://translate.google.com/translate_tts",
                            params={"ie": "UTF-8", "client": "tw-ob", "tl": "nb", "q": clean[:200]},
                            headers={"User-Agent": "Mozilla/5.0"},
                        )
                        if g_res.status_code == 200 and len(g_res.content) > 500:
                            tmp_g = cache_dir / f"{digest}.g.tmp"
                            tmp_g.write_bytes(g_res.content)
                            os.replace(tmp_g, mp3_path)
                            last_exc = None
                except Exception:
                    pass
            if last_exc is not None:
                raise HTTPException(status_code=503, detail=f"Neural TTS unavailable: {last_exc}") from last_exc
        return FileResponse(mp3_path, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("norsk_mini_app.app:app", host="127.0.0.1", port=8000, reload=True)
