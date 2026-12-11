"""Лекции с аватаром: права, черновик/публикация, токены сеанса и журнал вопросов."""
import json

import httpx
import pytest

from crud import classes as crud_classes
from crud import posts as crud_posts
from models import AvatarLesson
from routers import avatar_lessons as avatar_router
from tests.conftest import make_user, auth_headers


def _lecture(db, class_id, teacher, topic="Электромагнетизм"):
    return crud_posts.create_new_post(
        db,
        title=f"[LECTURE][{class_id}] {topic}",
        body=json.dumps({"content": "Текст лекции"}),
        user_id=teacher.id,
    )


def _setup(db):
    teacher = make_user(db, role="teacher")
    student = make_user(db)
    outsider = make_user(db)
    cls = crud_classes.create_class(db, "Physics", None, created_by=teacher.id)
    crud_classes.add_member(db, cls.id, student.id)
    return teacher, student, outsider, cls, _lecture(db, cls.id, teacher)


def _body(**over):
    body = {
        "title": "Электромагнетизм",
        "avatar_name": "Жанар",
        "language": "ru",
        "slides": [
            {"title": "Что это", "points": ["Взаимодействие зарядов", " "], "notes": "Факт 1\nФакт 2"},
            {"title": "Силы", "points": [], "notes": ""},
        ],
        "is_published": False,
    }
    body.update(over)
    return body


@pytest.fixture(autouse=True)
def _limits_reset(monkeypatch):
    # Лимитеры держат состояние в памяти процесса — не даём тестам влиять друг на друга.
    monkeypatch.setattr(avatar_router, "_token_limiter", avatar_router.RateLimiter(1000, 3600, "t-tok"))
    monkeypatch.setattr(avatar_router, "_question_limiter", avatar_router.RateLimiter(1000, 3600, "t-q"))
    monkeypatch.setattr(avatar_router, "_usage_limiter", avatar_router.RateLimiter(1000, 3600, "t-u"))


def test_draft_then_publish_visibility(client, db_session):
    teacher, student, _, cls, lecture = _setup(db_session)
    url = f"/api/avatar-lessons/by-lecture/{lecture.id}"

    saved = client.put(url, json=_body(), headers=auth_headers(teacher))
    assert saved.status_code == 200, saved.text
    # Пустые пункты вычищаются, заметки не теряются.
    assert saved.json()["slides"][0]["points"] == ["Взаимодействие зарядов"]
    assert saved.json()["slides"][0]["notes"] == "Факт 1\nФакт 2"

    seen_by_teacher = client.get(url, headers=auth_headers(teacher)).json()
    assert seen_by_teacher["can_edit"] is True and seen_by_teacher["lesson"]["id"]
    # Черновик студенту не виден.
    seen_by_student = client.get(url, headers=auth_headers(student)).json()
    assert seen_by_student == {"lesson": None, "can_edit": False}
    assert client.get(f"/api/avatar-lessons?class_id={cls.id}", headers=auth_headers(student)).json() == []

    client.put(url, json=_body(is_published=True), headers=auth_headers(teacher))
    published = client.get(url, headers=auth_headers(student)).json()
    assert published["lesson"]["is_published"] is True and published["can_edit"] is False
    assert client.get(f"/api/avatar-lessons?class_id={cls.id}", headers=auth_headers(student)).json() == [lecture.id]


def test_only_class_owner_can_write(client, db_session):
    teacher, student, outsider, _, lecture = _setup(db_session)
    url = f"/api/avatar-lessons/by-lecture/{lecture.id}"
    assert client.put(url, json=_body(), headers=auth_headers(student)).status_code == 403
    # Чужой для класса пользователь не видит даже факта существования занятия.
    assert client.get(url, headers=auth_headers(outsider)).status_code in (403, 404)
    assert client.put(url, json=_body(), headers=auth_headers(outsider)).status_code in (403, 404)
    assert client.put(url, json=_body(), headers=auth_headers(teacher)).status_code == 200


def test_validation_rejects_empty_and_unknown_language(client, db_session):
    teacher, _, _, _, lecture = _setup(db_session)
    url = f"/api/avatar-lessons/by-lecture/{lecture.id}"
    h = auth_headers(teacher)
    assert client.put(url, json=_body(slides=[]), headers=h).status_code == 422
    assert client.put(url, json=_body(language="de"), headers=h).status_code == 422
    assert client.put(url, json=_body(slides=[{"title": " ", "points": [], "notes": ""}]), headers=h).status_code == 422


def test_non_lecture_post_is_rejected(client, db_session):
    teacher, *_ = _setup(db_session)
    post = crud_posts.create_new_post(db_session, title="Просто пост", body="x", user_id=teacher.id)
    r = client.put(f"/api/avatar-lessons/by-lecture/{post.id}", json=_body(), headers=auth_headers(teacher))
    assert r.status_code == 422


def test_lesson_is_deleted_with_lecture(client, db_session):
    teacher, _, _, _, lecture = _setup(db_session)
    client.put(f"/api/avatar-lessons/by-lecture/{lecture.id}", json=_body(), headers=auth_headers(teacher))
    lecture_id = lecture.id
    assert db_session.query(AvatarLesson).filter_by(lecture_id=lecture_id).count() == 1
    db_session.delete(lecture)
    db_session.commit()
    assert db_session.query(AvatarLesson).filter_by(lecture_id=lecture_id).count() == 0


def test_system_prompt_uses_teacher_notes_and_language(db_session):
    lesson = AvatarLesson(
        lecture_id=1, class_id=1, created_by=1, title="Физика", avatar_name="Айгерим", language="kk",
        slides=[
            {"title": "Слайд А", "points": ["пункт"], "notes": "Первый факт\nВторой факт"},
            {"title": "Слайд Б", "points": ["только пункт"], "notes": ""},
        ],
    )
    prompt = avatar_router.build_system_prompt(lesson)
    assert "Ты Айгерим" in prompt and "казахском" in prompt
    assert "Слайд А. Первый факт Второй факт" in prompt
    # Без заметок аватар опирается на пункты слайда.
    assert "Слайд Б. только пункт" in prompt


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def _published(client, db, teacher, lecture):
    r = client.put(f"/api/avatar-lessons/by-lecture/{lecture.id}", json=_body(is_published=True),
                   headers=auth_headers(teacher))
    return r.json()["id"]


def test_gemini_token_locks_prompt_server_side(client, db_session, monkeypatch):
    teacher, student, _, _, lecture = _setup(db_session)
    lesson_id = _published(client, db_session, teacher, lecture)
    calls = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        calls["url"], calls["headers"], calls["json"] = url, headers, json
        return _FakeResponse(200, {"name": "auth_tokens/abc"})

    monkeypatch.setattr(avatar_router.httpx, "post", fake_post)

    # Без ключа — понятный 503, наружу сеть не ходит.
    r = client.post(f"/api/avatar-lessons/{lesson_id}/gemini-token", headers=auth_headers(student))
    assert r.status_code == 503 and not calls

    monkeypatch.setenv("GEMINI_API_KEY", "k-test")
    r = client.post(f"/api/avatar-lessons/{lesson_id}/gemini-token", headers=auth_headers(student))
    assert r.status_code == 200, r.text
    assert r.json()["token"] == "auth_tokens/abc"
    setup = calls["json"]["bidiGenerateContentSetup"]
    assert calls["json"]["uses"] == 1
    assert calls["headers"]["x-goog-api-key"] == "k-test"
    assert setup["model"].startswith("models/")
    assert "Факт 1 Факт 2" in setup["systemInstruction"]["parts"][0]["text"]
    assert setup["realtimeInputConfig"]["automaticActivityDetection"] == {"disabled": True}
    # Ключ не утекает в ответ браузеру.
    assert "k-test" not in r.text


def test_gemini_token_upstream_errors_do_not_leak(client, db_session, monkeypatch):
    teacher, student, _, _, lecture = _setup(db_session)
    lesson_id = _published(client, db_session, teacher, lecture)
    monkeypatch.setenv("GEMINI_API_KEY", "k-test")
    monkeypatch.setattr(avatar_router.httpx, "post", lambda *a, **k: _FakeResponse(429))
    assert client.post(f"/api/avatar-lessons/{lesson_id}/gemini-token", headers=auth_headers(student)).status_code == 429

    def boom(*a, **k):
        raise httpx.ConnectTimeout("t")

    monkeypatch.setattr(avatar_router.httpx, "post", boom)
    assert client.post(f"/api/avatar-lessons/{lesson_id}/gemini-token", headers=auth_headers(student)).status_code == 504


def test_tokens_require_access_and_published(client, db_session, monkeypatch):
    teacher, student, outsider, _, lecture = _setup(db_session)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("SIMLI_API_KEY", "s")
    monkeypatch.setattr(avatar_router.httpx, "post",
                        lambda *a, **k: _FakeResponse(200, {"name": "auth_tokens/x", "session_token": "st"}))
    saved = client.put(f"/api/avatar-lessons/by-lecture/{lecture.id}", json=_body(), headers=auth_headers(teacher)).json()
    lid = saved["id"]
    # Черновик: студенту 404, владельцу можно (предпросмотр).
    assert client.post(f"/api/avatar-lessons/{lid}/simli-token", headers=auth_headers(student)).status_code == 404
    assert client.post(f"/api/avatar-lessons/{lid}/simli-token", headers=auth_headers(teacher)).json() == {"session_token": "st"}
    client.put(f"/api/avatar-lessons/by-lecture/{lecture.id}", json=_body(is_published=True), headers=auth_headers(teacher))
    assert client.post(f"/api/avatar-lessons/{lid}/simli-token", headers=auth_headers(student)).status_code == 200
    assert client.post(f"/api/avatar-lessons/{lid}/simli-token", headers=auth_headers(outsider)).status_code in (403, 404)
    assert client.post(f"/api/avatar-lessons/{lid}/gemini-token").status_code == 401


def test_token_rate_limit(client, db_session, monkeypatch):
    teacher, student, _, _, lecture = _setup(db_session)
    lid = _published(client, db_session, teacher, lecture)
    monkeypatch.setenv("SIMLI_API_KEY", "s")
    monkeypatch.setattr(avatar_router, "_token_limiter", avatar_router.RateLimiter(2, 3600, "t-tok-low"))
    monkeypatch.setattr(avatar_router.httpx, "post", lambda *a, **k: _FakeResponse(200, {"session_token": "st"}))
    codes = [client.post(f"/api/avatar-lessons/{lid}/simli-token", headers=auth_headers(student)).status_code
             for _ in range(3)]
    assert codes == [200, 200, 429]


def test_questions_logged_for_teacher_without_authors(client, db_session):
    teacher, student, outsider, _, lecture = _setup(db_session)
    lid = _published(client, db_session, teacher, lecture)
    h = auth_headers(student)
    assert client.post(f"/api/avatar-lessons/{lid}/questions",
                       json={"slide_index": 1, "source": "voice", "text": "  Зачем нужны силы?  "}, headers=h).status_code == 201
    # slide_index за пределами слайдов не ломает запись — прижимается к последнему слайду.
    assert client.post(f"/api/avatar-lessons/{lid}/questions",
                       json={"slide_index": 9, "source": "text", "text": "Ещё вопрос"}, headers=h).status_code == 201
    assert client.post(f"/api/avatar-lessons/{lid}/questions", json={"slide_index": 0, "text": ""}, headers=h).status_code == 422
    assert client.post(f"/api/avatar-lessons/{lid}/questions",
                       json={"slide_index": 0, "text": "x"}, headers=auth_headers(outsider)).status_code in (403, 404)

    # Студент журнал не читает.
    assert client.get(f"/api/avatar-lessons/{lid}/questions", headers=h).status_code == 403
    rows = client.get(f"/api/avatar-lessons/{lid}/questions", headers=auth_headers(teacher)).json()
    assert {r["text"] for r in rows} == {"Зачем нужны силы?", "Ещё вопрос"}
    assert all("user_id" not in r for r in rows)
    assert {r["slide_title"] for r in rows} == {"Силы"}
    only_first = client.get(f"/api/avatar-lessons/{lid}/questions?slide_index=0", headers=auth_headers(teacher)).json()
    assert only_first == []


def _openai_ok(slides):
    return _FakeResponse(200, {
        "choices": [{"message": {"content": json.dumps({"title": "Тема", "slides": slides})}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    })


def test_generate_slides_draft(client, db_session, monkeypatch):
    teacher, student, _, _, lecture = _setup(db_session)
    url = f"/api/avatar-lessons/by-lecture/{lecture.id}/generate"
    # Лекция с достаточным текстом.
    lecture.body = json.dumps({"content": "Электромагнетизм — взаимодействие заряженных частиц. " * 5})
    db_session.commit()
    assert client.post(url, json={}, headers=auth_headers(student)).status_code == 403
    assert client.post(url, json={}, headers=auth_headers(teacher)).status_code == 503

    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setattr(avatar_router, "_generate_limiter", avatar_router.RateLimiter(100, 3600, "t-gen"))
    seen = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        seen["json"] = json
        return _openai_ok([
            {"title": "Что это", "points": ["а", " "], "notes": ["Факт 1", "Факт 2"]},
            {"title": "  ", "points": [], "notes": ""},
        ])

    monkeypatch.setattr(avatar_router.httpx, "post", fake_post)
    r = client.post(url, json={"language": "en", "slides_count": 4}, headers=auth_headers(teacher))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["slides"] == [{"title": "Что это", "points": ["а"], "notes": "Факт 1\nФакт 2"}]
    assert "английском" in seen["json"]["messages"][0]["content"]
    # Генерация только предлагает черновик — в базу ничего не пишет.
    assert client.get(f"/api/avatar-lessons/by-lecture/{lecture.id}", headers=auth_headers(teacher)).json()["lesson"] is None


def test_generate_slides_needs_text_and_handles_bad_reply(client, db_session, monkeypatch):
    teacher, _, _, _, lecture = _setup(db_session)
    url = f"/api/avatar-lessons/by-lecture/{lecture.id}/generate"
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setattr(avatar_router, "_generate_limiter", avatar_router.RateLimiter(100, 3600, "t-gen2"))
    lecture.body = json.dumps({"content": "коротко"})
    db_session.commit()
    assert client.post(url, json={}, headers=auth_headers(teacher)).status_code == 422
    lecture.body = json.dumps({"content": "Длинный текст лекции про физику. " * 5})
    db_session.commit()
    monkeypatch.setattr(avatar_router.httpx, "post",
                        lambda *a, **k: _FakeResponse(200, {"choices": [{"message": {"content": "не json"}}]}))
    assert client.post(url, json={}, headers=auth_headers(teacher)).status_code == 502


def test_live_usage_lands_in_admin_dashboard(client, db_session):
    from models import AiUsageLog
    teacher, student, outsider, _, lecture = _setup(db_session)
    lid = _published(client, db_session, teacher, lecture)
    url = f"/api/avatar-lessons/{lid}/usage"
    db_session.query(AiUsageLog).filter(AiUsageLog.endpoint == "avatar-live").delete()
    db_session.commit()

    assert client.post(url, json={"prompt_tokens": 700, "completion_tokens": 300}, headers=auth_headers(student)).status_code == 204
    # Пустой отчёт и чужой пользователь ничего не пишут.
    assert client.post(url, json={"prompt_tokens": 0, "completion_tokens": 0}, headers=auth_headers(student)).status_code == 204
    assert client.post(url, json={"prompt_tokens": 1, "completion_tokens": 1}, headers=auth_headers(outsider)).status_code in (403, 404)
    assert client.post(url, json={"prompt_tokens": -5, "completion_tokens": 1}, headers=auth_headers(student)).status_code == 422
    assert client.post(url, json={"prompt_tokens": 10**9, "completion_tokens": 0}, headers=auth_headers(student)).status_code == 422

    rows = db_session.query(AiUsageLog).filter(AiUsageLog.endpoint == "avatar-live").all()
    assert [(r.total_tokens, r.user_id) for r in rows] == [(1000, student.id)]

    admin = make_user(db_session, role="admin")
    data = client.get("/api/admin/ai-usage/dashboard", headers=auth_headers(admin)).json()
    groups = {g["group"]: g for g in data["by_group"]}
    assert groups["avatar"]["total_tokens"] >= 1000
    assert groups["avatar"]["label"] == "Аватар и слайды"
