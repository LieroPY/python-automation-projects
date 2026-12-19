"""API and repository tests for NorskLearn Mini App."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from norsk_mini_app.app import create_app


def test_health_and_levels(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.sqlite3"))
    assert client.get("/api/health").json() == {"status": "ok"}

    texts = client.get("/api/texts").json()
    assert {t["level"] for t in texts} == {"A1", "A2", "B1", "B2", "C1"}

    a1_only = client.get("/api/texts?level=A1").json()
    assert len(a1_only) == 20
    assert all(t["level"] == "A1" for t in a1_only)
    assert len(texts) == 100

    verbs_data = client.get("/api/verbs").json()
    assert len(verbs_data["tense_guide"]) == 5
    assert len(verbs_data["verbs"]) >= 40
    assert any(v["lemma"] == "skrive" and v["forms"]["preteritum"] == "skrev" for v in verbs_data["verbs"])

    filtered_verbs = client.get("/api/verbs?q=писати").json()["verbs"]
    assert any(v["lemma"] == "skrive" for v in filtered_verbs)


def test_progressive_level_unlock(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.sqlite3"))

    initial = client.get("/api/progress?user_id=learner1").json()
    assert initial["unlocked_levels"] == ["A1"]

    # Complete all A1 texts, grammar, and exercises
    for tx in client.get("/api/texts?level=A1").json():
        client.post("/api/progress/text", json={"user_id": "learner1", "text_id": tx["id"]})
    for g in client.get("/api/grammar?level=A1").json():
        client.post("/api/progress/grammar", json={"user_id": "learner1", "grammar_id": g["id"]})
    for ex in client.get("/api/exercises?level=A1").json():
        client.post("/api/exercises/check", json={"user_id": "learner1", "exercise_id": ex["id"], "answer": ex["answer"]})

    after = client.get("/api/progress?user_id=learner1").json()
    assert after["by_level"]["A1"]["completed"] is True
    assert "A2" in after["unlocked_levels"]
    assert "B1" not in after["unlocked_levels"]


def test_inflected_lookup_and_multilingual_search(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.sqlite3"))

    # Inflected forms resolve to canonical dictionary lemmas
    res = client.get("/api/dictionary/lookup?word=bøker")
    assert res.status_code == 200
    assert res.json()["lemma"] == "bok"

    res_verb = client.get("/api/dictionary/lookup?word=bodde")
    assert res_verb.status_code == 200
    assert res_verb.json()["lemma"] == "bo"

    # Search from Ukrainian, Russian, and English
    uk = client.get("/api/dictionary/search?q=місто&lang=uk&direction=from").json()
    assert any(item["lemma"] == "by" for item in uk)

    ru = client.get("/api/dictionary/search?q=устойчивый&lang=ru&direction=from").json()
    assert any(item["lemma"] == "bærekraftig" for item in ru)

    en = client.get("/api/dictionary/search?q=prerequisite&lang=en&direction=from").json()
    assert any(item["lemma"] == "forutsetning" for item in en)


def test_starred_words_and_exercise_feedback(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.sqlite3"))

    # Star & unstar
    t1 = client.post("/api/starred/toggle", json={"user_id": "u1", "lemma": "bærekraftig"}).json()
    assert t1["starred"] is True
    assert len(client.get("/api/starred?user_id=u1").json()) == 1

    # Wrong answer returns explanation + examples
    wrong = client.post(
        "/api/exercises/check",
        json={"user_id": "u1", "exercise_id": "ex_a1_easy_1", "answer": "I dag jeg bor i Norge."},
    ).json()
    assert wrong["correct"] is False
    assert wrong["answer"] == "I dag bor jeg i Norge."
    assert len(wrong["examples"]) >= 2

    # Correct answer updates accuracy
    right = client.post(
        "/api/exercises/check",
        json={"user_id": "u1", "exercise_id": "ex_a1_easy_2", "answer": "er"},
    ).json()
    assert right["correct"] is True

    stats = client.get("/api/stats?user_id=u1").json()
    assert stats["starred_count"] == 1
    assert stats["attempts"] == 2
    assert stats["correct"] == 1
    assert stats["accuracy"] == 50


def test_user_register_and_login(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.sqlite3"))

    reg = client.post(
        "/api/auth/register",
        json={"name": "Anna", "email": "anna@example.com", "password": "secret123", "preferred_lang": "uk"},
    )
    assert reg.status_code == 200
    assert reg.json()["email"] == "anna@example.com"

    dup = client.post(
        "/api/auth/register",
        json={"name": "Anna", "email": "anna@example.com", "password": "secret123"},
    )
    assert dup.status_code == 400

    bad = client.post("/api/auth/login", json={"email": "anna@example.com", "password": "wrong"})
    assert bad.status_code == 401

    ok = client.post("/api/auth/login", json={"email": "anna@example.com", "password": "secret123"})
    assert ok.status_code == 200
    assert ok.json()["user_id"] == reg.json()["user_id"]


def test_home_dashboard_and_streak(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.sqlite3"))
    uid = "streak_user"

    before = client.get(f"/api/home?user_id={uid}").json()
    assert before["streak"]["streak_days"] == 0
    assert len(before["streak"]["last_7_days"]) == 7

    # Complete one text and one quiz -> streak becomes 1 day
    tx_id = client.get("/api/texts?level=A1").json()[0]["id"]
    client.post("/api/progress/text", json={"user_id": uid, "text_id": tx_id})
    client.post(
        "/api/exercises/check",
        json={"user_id": uid, "exercise_id": "ex_a1_easy_2", "answer": "er"},
    )

    after = client.get(f"/api/home?user_id={uid}").json()
    assert after["streak"]["streak_days"] == 1
    assert after["streak"]["active_today"] is True
    assert after["progress"]["by_level"]["A1"]["texts_done"] == 1
    assert after["progress"]["by_level"]["A1"]["exercises_done"] == 1


def test_text_quiz_75_percent_threshold(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.sqlite3"))
    uid = "quiz_user"
    texts = client.get("/api/texts?level=A1").json()
    tx = texts[0]
    qs = tx["questions"]
    assert len(qs) >= 4

    # Answer half correctly -> must NOT pass or mark text completed
    half_answers = {q["id"]: (q["answer"] if i < len(qs) // 2 else "wrong_answer") for i, q in enumerate(qs)}
    fail_res = client.post(f"/api/texts/{tx['id']}/submit", json={"user_id": uid, "answers": half_answers}).json()
    assert fail_res["percent"] < 75
    assert fail_res["passed"] is False
    assert tx["id"] not in fail_res["progress"]["read_text_ids"]

    # Answer 100% correctly -> PASSES, marks text read, returns next_text_id
    pass_answers = {q["id"]: q["answer"] for q in qs}
    pass_res = client.post(f"/api/texts/{tx['id']}/submit", json={"user_id": uid, "answers": pass_answers}).json()
    assert pass_res["percent"] == 100
    assert pass_res["passed"] is True
    assert tx["id"] in pass_res["progress"]["read_text_ids"]
    assert pass_res["next_text_id"] == texts[1]["id"]


def test_progressive_practice_packs(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=tmp_path / "test.sqlite3"))
    uid = "pack_user"

    packs = client.get(f"/api/practice-packs?level=A1&user_id={uid}").json()
    assert len(packs) == 11
    assert all(len(p["questions"]) == 10 for p in packs)
    assert packs[0]["unlocked"] is True
    assert packs[1]["unlocked"] is False

    # Passing pack #1 with 8/10 (80%) unlocks pack #2
    p1 = packs[0]
    ans = {q["id"]: (q["answer"] if i < 8 else "wrong") for i, q in enumerate(p1["questions"])}
    res = client.post(f"/api/practice-packs/{p1['id']}/submit", json={"user_id": uid, "answers": ans}).json()
    assert res["percent"] == 80
    assert res["passed"] is True
    assert res["packs"][0]["passed"] is True
    assert res["packs"][1]["unlocked"] is True
    assert res["packs"][2]["unlocked"] is False
