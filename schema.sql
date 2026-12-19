-- LearnMate database schema (PostgreSQL)
-- Create a database named "learnmate" first, then run this whole file in pgAdmin's Query Tool.

CREATE TABLE users (
    id            INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name          VARCHAR(100) NOT NULL,
    email         VARCHAR(255) NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TIMESTAMP NOT NULL DEFAULT now(),
    is_admin      BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE courses (
    id          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       VARCHAR(200) NOT NULL,
    source_type VARCHAR(20) NOT NULL DEFAULT 'topic',
    created_at  TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE chapters (
    id             INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    course_id      INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    chapter_number INTEGER NOT NULL,
    title          VARCHAR(200) NOT NULL,
    content        TEXT,
    source_text    TEXT,
    UNIQUE (course_id, chapter_number)
);

CREATE TABLE subtopics (
    id           INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chapter_id   INTEGER NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    name         VARCHAR(150) NOT NULL,
    content      TEXT,
    help_content TEXT,
    UNIQUE (chapter_id, name)
);

CREATE TABLE questions (
    id             INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chapter_id     INTEGER NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    subtopic_id    INTEGER NOT NULL REFERENCES subtopics(id) ON DELETE CASCADE,
    question_text  TEXT NOT NULL,
    option_a       TEXT NOT NULL,
    option_b       TEXT NOT NULL,
    option_c       TEXT NOT NULL,
    option_d       TEXT NOT NULL,
    correct_option CHAR(1) NOT NULL CHECK (correct_option IN ('A','B','C','D')),
    explanation    TEXT,
    difficulty     VARCHAR(10) NOT NULL DEFAULT 'medium'
                   CHECK (difficulty IN ('easy','medium','hard')),
    flagged        BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE attempts (
    id            INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    chapter_id    INTEGER NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    score_percent NUMERIC(5,2) NOT NULL CHECK (score_percent BETWEEN 0 AND 100),
    passed        BOOLEAN NOT NULL,
    taken_at      TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE attempt_answers (
    id            INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    attempt_id    INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    question_id   INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    chosen_option CHAR(1) CHECK (chosen_option IN ('A','B','C','D')),
    is_correct    BOOLEAN NOT NULL,
    UNIQUE (attempt_id, question_id)
);

CREATE TABLE chapter_progress (
    id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    chapter_id INTEGER NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    status     VARCHAR(10) NOT NULL DEFAULT 'locked'
               CHECK (status IN ('locked','unlocked','passed')),
    UNIQUE (user_id, chapter_id)
);

CREATE TABLE documents (
    id          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    course_id   INTEGER REFERENCES courses(id) ON DELETE SET NULL,
    filename    VARCHAR(255) NOT NULL,
    page_count  INTEGER NOT NULL,
    char_count  INTEGER NOT NULL,
    segments    TEXT NOT NULL,
    uploaded_at TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE study_tasks (
    id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title      VARCHAR(200) NOT NULL,
    due_date   DATE NOT NULL,
    done       BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP NOT NULL DEFAULT now()
);

-- To make an account an administrator, register it on the website first, then run:
-- UPDATE users SET is_admin = TRUE WHERE email = 'your-email@example.com';