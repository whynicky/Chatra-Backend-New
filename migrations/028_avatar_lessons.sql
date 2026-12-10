-- Лекции с аватаром-преподавателем: слайды/сценарий занятия (1:1 к посту-лекции)
-- и журнал вопросов студентов аватару. Идемпотентно (IF NOT EXISTS).
CREATE TABLE IF NOT EXISTS avatar_lessons (
    id           SERIAL PRIMARY KEY,
    lecture_id   INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    class_id     INTEGER NOT NULL,
    title        VARCHAR(200) NOT NULL DEFAULT '',
    avatar_name  VARCHAR(60)  NOT NULL DEFAULT 'Жанар',
    language     VARCHAR(8)   NOT NULL DEFAULT 'ru',
    -- [{"title": "...", "points": ["..."], "notes": "..."}]
    slides       JSON NOT NULL DEFAULT '[]',
    is_published BOOLEAN NOT NULL DEFAULT FALSE,
    created_by   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at   TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
    updated_at   TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
    CONSTRAINT ux_avatar_lessons_lecture UNIQUE (lecture_id)
);
CREATE INDEX IF NOT EXISTS ix_avatar_lessons_class ON avatar_lessons (class_id);

CREATE TABLE IF NOT EXISTS avatar_questions (
    id          SERIAL PRIMARY KEY,
    lesson_id   INTEGER NOT NULL REFERENCES avatar_lessons(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    slide_index INTEGER NOT NULL DEFAULT 0,
    slide_title VARCHAR(200) NOT NULL DEFAULT '',
    source      VARCHAR(8) NOT NULL DEFAULT 'text',
    text        TEXT NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
);
CREATE INDEX IF NOT EXISTS ix_avatar_questions_lesson ON avatar_questions (lesson_id, created_at);
