import os
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from pwdlib import PasswordHash
from sqlalchemy import text
from markdown_it import MarkdownIt
from markupsafe import Markup
from database import engine
from llm_service import (
    generate_outline, generate_subtopic_notes_md, generate_subtopic_notes_from_text_md,
    questions_for_subtopic, generate_help,
)
from upload_routes import router as upload_router
from tutor_routes import router as tutor_router
from planner_routes import router as planner_router
from admin_routes import router as admin_router

load_dotenv()

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key=os.getenv("SECRET_KEY"))
templates = Jinja2Templates(directory="templates")

markdown_renderer = MarkdownIt("commonmark", {"html": False, "breaks": True})


def render_notes(value: str) -> Markup:
    return Markup(markdown_renderer.render(value or ""))


templates.env.filters["md"] = render_notes

hasher = PasswordHash.recommended()

app.include_router(upload_router)
app.include_router(tutor_router)       
app.include_router(planner_router)        
app.include_router(admin_router)    

def get_courses(user_id: int):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT c.id, c.title, c.created_at, "
                 "COUNT(ch.id) AS total, "
                 "COUNT(cp.id) FILTER (WHERE cp.status = 'passed') AS passed "
                 "FROM courses c "
                 "LEFT JOIN chapters ch ON ch.course_id = c.id "
                 "LEFT JOIN chapter_progress cp ON cp.chapter_id = ch.id AND cp.user_id = :user_id "
                 "WHERE c.user_id = :user_id "
                 "GROUP BY c.id, c.title, c.created_at "
                 "ORDER BY c.created_at DESC"),
            {"user_id": user_id},
        ).all()


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    if request.session.get("user_id"):
        return RedirectResponse("/dashboard", status_code=303)
    return templates.TemplateResponse(
        request=request, name="landing.html", context={}
    )


# ---------- Registration, login, logout ----------

@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    return templates.TemplateResponse(
        request=request, name="register.html", context={}
    )


@app.post("/register", response_class=HTMLResponse)
def register(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
):
    email = email.strip().lower()

    if len(password) < 8:
        return templates.TemplateResponse(
            request=request, name="register.html",
            context={"error": "Password must be at least 8 characters."},
            status_code=400,
        )

    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT id FROM users WHERE email = :email"),
            {"email": email},
        ).first()

        if existing:
            return templates.TemplateResponse(
                request=request, name="register.html",
                context={"error": "This email is already registered."},
                status_code=400,
            )

        conn.execute(
            text("INSERT INTO users (name, email, password_hash) "
                 "VALUES (:name, :email, :password_hash)"),
            {"name": name.strip(), "email": email,
             "password_hash": hasher.hash(password)},
        )

    return templates.TemplateResponse(
        request=request, name="register.html",
        context={"success": "Account created! You can now log in."},
    )


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(
        request=request, name="login.html", context={}
    )


@app.post("/login", response_class=HTMLResponse)
def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
):
    email = email.strip().lower()

    with engine.connect() as conn:
        user = conn.execute(
            text("SELECT id, name, password_hash, is_admin FROM users WHERE email = :email"),
            {"email": email},
        ).first()

    if user is None or not hasher.verify(password, user.password_hash):
        return templates.TemplateResponse(
            request=request, name="login.html",
            context={"error": "Wrong email or password."},
            status_code=400,
        )

    request.session["user_id"] = user.id
    request.session["user_name"] = user.name
    request.session["is_admin"] = bool(user.is_admin)
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# ---------- Dashboard and courses ----------

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    return templates.TemplateResponse(
        request=request, name="dashboard.html",
        context={
            "name": request.session.get("user_name"),
            "courses": get_courses(user_id),
        },
    )


@app.post("/courses/new", response_class=HTMLResponse)
def new_course(request: Request, subject: str = Form(...)):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    subject = subject.strip()
    chapters = generate_outline(subject)

    if not chapters:
        return templates.TemplateResponse(
            request=request, name="dashboard.html",
            context={
                "name": request.session.get("user_name"),
                "courses": get_courses(user_id),
                "error": "The AI could not create an outline. Please try again.",
            },
            status_code=500,
        )

    return templates.TemplateResponse(
        request=request, name="outline_review.html",
        context={"subject": subject, "chapters": chapters},
    )


@app.post("/courses/save")
def save_course(
    request: Request,
    course_title: str = Form(...),
    titles: list[str] = Form(...),
    subtopics: list[str] = Form(...),
):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.begin() as conn:
        course_id = conn.execute(
            text("INSERT INTO courses (user_id, title) "
                 "VALUES (:user_id, :title) RETURNING id"),
            {"user_id": user_id, "title": course_title.strip()},
        ).scalar()

        chapter_number = 0
        for title, subtopic_text in zip(titles, subtopics):
            title = title.strip()
            if not title:
                continue

            chapter_number += 1
            chapter_id = conn.execute(
                text("INSERT INTO chapters (course_id, chapter_number, title) "
                     "VALUES (:course_id, :number, :title) RETURNING id"),
                {"course_id": course_id, "number": chapter_number, "title": title},
            ).scalar()

            for name in subtopic_text.splitlines():
                name = name.strip()
                if name:
                    conn.execute(
                        text("INSERT INTO subtopics (chapter_id, name) "
                             "VALUES (:chapter_id, :name) "
                             "ON CONFLICT (chapter_id, name) DO NOTHING"),
                        {"chapter_id": chapter_id, "name": name},
                    )

            status = "unlocked" if chapter_number == 1 else "locked"
            conn.execute(
                text("INSERT INTO chapter_progress (user_id, chapter_id, status) "
                     "VALUES (:user_id, :chapter_id, :status)"),
                {"user_id": user_id, "chapter_id": chapter_id, "status": status},
            )

    return RedirectResponse("/dashboard", status_code=303)


@app.get("/courses/{course_id}", response_class=HTMLResponse)
def course_page(request: Request, course_id: int):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.connect() as conn:
        course = conn.execute(
            text("SELECT id, title FROM courses "
                 "WHERE id = :course_id AND user_id = :user_id"),
            {"course_id": course_id, "user_id": user_id},
        ).first()

        if course is None:
            return RedirectResponse("/dashboard", status_code=303)

        chapters = conn.execute(
            text("SELECT ch.id, ch.chapter_number, ch.title, cp.status "
                 "FROM chapters ch "
                 "JOIN chapter_progress cp ON cp.chapter_id = ch.id "
                 "WHERE ch.course_id = :course_id AND cp.user_id = :user_id "
                 "ORDER BY ch.chapter_number"),
            {"course_id": course_id, "user_id": user_id},
        ).all()

    return templates.TemplateResponse(
        request=request, name="course.html",
        context={"course": course, "chapters": chapters},
    )


# ---------- Chapter notes ----------

@app.get("/chapters/{chapter_id}", response_class=HTMLResponse)
@app.get("/chapters/{chapter_id}", response_class=HTMLResponse)
def chapter_page(request: Request, chapter_id: int):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.connect() as conn:
        chapter = conn.execute(
            text("SELECT ch.id, ch.title, ch.content, ch.source_text, ch.course_id, "
                 "c.title AS course_title, cp.status "
                 "FROM chapters ch "
                 "JOIN courses c ON ch.course_id = c.id "
                 "JOIN chapter_progress cp ON cp.chapter_id = ch.id AND cp.user_id = :user_id "
                 "WHERE ch.id = :chapter_id AND c.user_id = :user_id"),
            {"chapter_id": chapter_id, "user_id": user_id},
        ).first()

        if chapter is None:
            return RedirectResponse("/dashboard", status_code=303)

        if chapter.status == "locked":
            return RedirectResponse(f"/courses/{chapter.course_id}", status_code=303)

        subtopic_rows = conn.execute(
            text("SELECT id, name, content FROM subtopics WHERE chapter_id = :chapter_id ORDER BY id"),
            {"chapter_id": chapter_id},
        ).all()

    needs_notes = not chapter.content or any(not s.content for s in subtopic_rows)
    sections = []

    if needs_notes:
        saved = []
        for sub in subtopic_rows:
            if chapter.source_text:
                notes = generate_subtopic_notes_from_text_md(
                    chapter.title, sub.name, chapter.source_text
                )
            else:
                notes = generate_subtopic_notes_md(chapter.course_title, chapter.title, sub.name)

            if not notes:
                saved = []
                break
            saved.append((sub, notes))

        if saved:
            joined = "\n\n".join(
                f"{sub.name}\n{'-' * len(sub.name)}\n{notes}" for sub, notes in saved
            )
            with engine.begin() as conn:
                conn.execute(
                    text("UPDATE chapters SET content = :content WHERE id = :chapter_id"),
                    {"content": joined, "chapter_id": chapter_id},
                )
                for sub, notes in saved:
                    conn.execute(
                        text("UPDATE subtopics SET content = :content WHERE id = :sub_id"),
                        {"content": notes, "sub_id": sub.id},
                    )
            sections = [{"name": sub.name, "notes": notes} for sub, notes in saved]
    else:
        sections = [{"name": s.name, "notes": s.content} for s in subtopic_rows]

    words = sum(len(s["notes"].split()) for s in sections)
    read_minutes = max(1, round(words / 200))

    return templates.TemplateResponse(
        request=request, name="chapter.html",
        context={"chapter": chapter, "sections": sections,
                 "read_minutes": read_minutes, "from_upload": bool(chapter.source_text)},
    )
# ---------- Chapter test ----------

def pick_questions(user_id: int, chapter_id: int, chapter_title: str, sub) -> list[int]:  # NEW
    """Choose up to 2 questions for one subtopic, preferring ones this student has not seen.
    If fewer than 2 unseen questions exist, ask the AI for new ones first."""
    with engine.connect() as conn:
        unseen = conn.execute(
            text("SELECT COUNT(*) FROM questions q "
                 "WHERE q.subtopic_id = :sid AND NOT q.flagged "
                 "AND NOT EXISTS (SELECT 1 FROM attempt_answers aa "
                 "JOIN attempts a ON aa.attempt_id = a.id "
                 "WHERE aa.question_id = q.id AND a.user_id = :uid)"),
            {"sid": sub.id, "uid": user_id},
        ).scalar()

    if unseen < 2:
        new_questions = questions_for_subtopic(chapter_title, sub.name, sub.content)
        with engine.begin() as conn:
            for q in new_questions:
                duplicate = conn.execute(
                    text("SELECT 1 FROM questions "
                         "WHERE subtopic_id = :sid AND lower(question_text) = lower(:qt)"),
                    {"sid": sub.id, "qt": q["question"]},
                ).first()
                if duplicate:
                    continue
                conn.execute(
                    text("INSERT INTO questions (chapter_id, subtopic_id, question_text, "
                         "option_a, option_b, option_c, option_d, correct_option, explanation) "
                         "VALUES (:chapter_id, :sid, :question, :a, :b, :c, :d, :correct, :explanation)"),
                    {
                        "chapter_id": chapter_id, "sid": sub.id,
                        "question": q["question"],
                        "a": q["options"][0], "b": q["options"][1],
                        "c": q["options"][2], "d": q["options"][3],
                        "correct": q["correct_letter"],
                        "explanation": q["explanation"],
                    },
                )

    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT q.id FROM questions q "
                 "WHERE q.subtopic_id = :sid AND NOT q.flagged "
                 "ORDER BY (EXISTS (SELECT 1 FROM attempt_answers aa "
                 "JOIN attempts a ON aa.attempt_id = a.id "
                 "WHERE aa.question_id = q.id AND a.user_id = :uid)), random() "
                 "LIMIT 2"),
            {"sid": sub.id, "uid": user_id},
        ).all()
    return [r.id for r in rows]


@app.get("/chapters/{chapter_id}/test", response_class=HTMLResponse)
def test_page(request: Request, chapter_id: int):  # CHANGED
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.connect() as conn:
        chapter = conn.execute(
            text("SELECT ch.id, ch.title, ch.content, ch.course_id, cp.status "
                 "FROM chapters ch "
                 "JOIN courses c ON ch.course_id = c.id "
                 "JOIN chapter_progress cp ON cp.chapter_id = ch.id AND cp.user_id = :user_id "
                 "WHERE ch.id = :chapter_id AND c.user_id = :user_id"),
            {"chapter_id": chapter_id, "user_id": user_id},
        ).first()

        if chapter is None:
            return RedirectResponse("/dashboard", status_code=303)
        if chapter.status == "locked" or not chapter.content:
            return RedirectResponse(f"/chapters/{chapter_id}", status_code=303)

        subtopics = conn.execute(
            text("SELECT id, name, content FROM subtopics WHERE chapter_id = :chapter_id ORDER BY id"),
            {"chapter_id": chapter_id},
        ).all()

    if any(not s.content for s in subtopics):
        return RedirectResponse(f"/chapters/{chapter_id}", status_code=303)

    session_key = f"test_{chapter_id}"
    question_ids = request.session.get(session_key)

    if question_ids:
        with engine.connect() as conn:
            still_ok = conn.execute(
                text("SELECT COUNT(*) FROM questions WHERE id = ANY(:ids) AND NOT flagged"),
                {"ids": question_ids},
            ).scalar()
        if still_ok != len(question_ids):
            question_ids = None

    if not question_ids:
        question_ids = []
        for sub in subtopics:
            question_ids += pick_questions(user_id, chapter_id, chapter.title, sub)
        if not question_ids:
            return RedirectResponse(f"/chapters/{chapter_id}", status_code=303)
        request.session[session_key] = question_ids

    with engine.connect() as conn:
        questions = conn.execute(
            text("SELECT id, question_text, option_a, option_b, option_c, option_d "
                 "FROM questions WHERE id = ANY(:ids) ORDER BY id"),
            {"ids": question_ids},
        ).all()

    return templates.TemplateResponse(
        request=request, name="test.html",
        context={"chapter": chapter, "questions": questions},
    )


@app.post("/chapters/{chapter_id}/test")
async def submit_test(request: Request, chapter_id: int):  # CHANGED
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    session_key = f"test_{chapter_id}"
    question_ids = request.session.get(session_key)
    if not question_ids:
        return RedirectResponse(f"/chapters/{chapter_id}/test", status_code=303)

    form = await request.form()

    with engine.begin() as conn:
        chapter = conn.execute(
            text("SELECT ch.id, ch.course_id, ch.chapter_number, cp.status "
                 "FROM chapters ch "
                 "JOIN courses c ON ch.course_id = c.id "
                 "JOIN chapter_progress cp ON cp.chapter_id = ch.id AND cp.user_id = :user_id "
                 "WHERE ch.id = :chapter_id AND c.user_id = :user_id"),
            {"chapter_id": chapter_id, "user_id": user_id},
        ).first()

        if chapter is None or chapter.status == "locked":
            return RedirectResponse("/dashboard", status_code=303)

        questions = conn.execute(
            text("SELECT id, correct_option FROM questions "
                 "WHERE id = ANY(:ids) AND chapter_id = :chapter_id ORDER BY id"),
            {"ids": question_ids, "chapter_id": chapter_id},
        ).all()

        if not questions:
            return RedirectResponse(f"/chapters/{chapter_id}/test", status_code=303)

        results = []
        correct_count = 0
        for q in questions:
            chosen = form.get(f"q_{q.id}")
            if chosen not in ("A", "B", "C", "D"):
                chosen = None
            is_correct = chosen == q.correct_option
            if is_correct:
                correct_count += 1
            results.append((q.id, chosen, is_correct))

        score = round(100 * correct_count / len(questions), 2)
        passed = score >= 70

        attempt_id = conn.execute(
            text("INSERT INTO attempts (user_id, chapter_id, score_percent, passed) "
                 "VALUES (:user_id, :chapter_id, :score, :passed) RETURNING id"),
            {"user_id": user_id, "chapter_id": chapter_id, "score": score, "passed": passed},
        ).scalar()

        for question_id, chosen, is_correct in results:
            conn.execute(
                text("INSERT INTO attempt_answers (attempt_id, question_id, chosen_option, is_correct) "
                     "VALUES (:attempt_id, :question_id, :chosen, :is_correct)"),
                {"attempt_id": attempt_id, "question_id": question_id,
                 "chosen": chosen, "is_correct": is_correct},
            )

        if passed:
            conn.execute(
                text("UPDATE chapter_progress SET status = 'passed' "
                     "WHERE user_id = :user_id AND chapter_id = :chapter_id"),
                {"user_id": user_id, "chapter_id": chapter_id},
            )
            conn.execute(
                text("UPDATE chapter_progress SET status = 'unlocked' "
                     "WHERE user_id = :user_id AND status = 'locked' AND chapter_id = "
                     "(SELECT id FROM chapters WHERE course_id = :course_id AND chapter_number = :next_number)"),
                {"user_id": user_id, "course_id": chapter.course_id,
                 "next_number": chapter.chapter_number + 1},
            )

    request.session.pop(session_key, None)  # NEW: this test is finished
    return RedirectResponse(f"/attempts/{attempt_id}", status_code=303)


# ---------- Results, reporting and extra help ----------

@app.get("/attempts/{attempt_id}", response_class=HTMLResponse)
def attempt_result(request: Request, attempt_id: int, reported: int = 0):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.connect() as conn:
        attempt = conn.execute(
            text("SELECT a.id, a.score_percent, a.passed, a.chapter_id, "
                 "ch.title, ch.course_id, ch.chapter_number "
                 "FROM attempts a JOIN chapters ch ON a.chapter_id = ch.id "
                 "WHERE a.id = :attempt_id AND a.user_id = :user_id"),
            {"attempt_id": attempt_id, "user_id": user_id},
        ).first()

        if attempt is None:
            return RedirectResponse("/dashboard", status_code=303)

        rows = conn.execute(
            text("SELECT q.id AS question_id, q.flagged, "
                 "q.question_text, q.option_a, q.option_b, q.option_c, q.option_d, "
                 "q.correct_option, q.explanation, aa.chosen_option, aa.is_correct, "
                 "s.name AS subtopic "
                 "FROM attempt_answers aa "
                 "JOIN questions q ON aa.question_id = q.id "
                 "JOIN subtopics s ON q.subtopic_id = s.id "
                 "WHERE aa.attempt_id = :attempt_id ORDER BY q.id"),
            {"attempt_id": attempt_id},
        ).all()

        next_chapter = conn.execute(
            text("SELECT id, title FROM chapters "
                 "WHERE course_id = :course_id AND chapter_number = :number"),
            {"course_id": attempt.course_id, "number": attempt.chapter_number + 1},
        ).first()

    review = []
    stats = {}
    for r in rows:
        options = {"A": r.option_a, "B": r.option_b, "C": r.option_c, "D": r.option_d}
        review.append({
            "question_id": r.question_id,
            "flagged": r.flagged,
            "question": r.question_text,
            "chosen": options.get(r.chosen_option),
            "correct": options[r.correct_option],
            "is_correct": r.is_correct,
            "explanation": r.explanation,
        })
        entry = stats.setdefault(r.subtopic, {"correct": 0, "total": 0})
        entry["total"] += 1
        if r.is_correct:
            entry["correct"] += 1

    subtopic_stats = []
    for name, entry in stats.items():
        percent = round(100 * entry["correct"] / entry["total"])
        if percent < 60:
            label = "Weak"
        elif percent >= 80:
            label = "Strong"
        else:
            label = "OK"
        subtopic_stats.append({"name": name, "correct": entry["correct"],
                               "total": entry["total"], "percent": percent, "label": label})
    subtopic_stats.sort(key=lambda s: s["percent"])

    has_weak = any(s["label"] == "Weak" for s in subtopic_stats)  # NEW

    return templates.TemplateResponse(
        request=request, name="result.html",
        context={"attempt": attempt, "review": review,
                 "subtopic_stats": subtopic_stats, "next_chapter": next_chapter,
                 "reported": reported, "has_weak": has_weak},  # CHANGED
    )


@app.post("/attempts/{attempt_id}/report/{question_id}")
def report_question(request: Request, attempt_id: int, question_id: int):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.begin() as conn:
        was_in_attempt = conn.execute(
            text("SELECT 1 FROM attempt_answers aa "
                 "JOIN attempts a ON aa.attempt_id = a.id "
                 "WHERE a.id = :attempt_id AND a.user_id = :user_id "
                 "AND aa.question_id = :question_id"),
            {"attempt_id": attempt_id, "user_id": user_id, "question_id": question_id},
        ).first()

        if was_in_attempt:
            conn.execute(
                text("UPDATE questions SET flagged = TRUE WHERE id = :question_id"),
                {"question_id": question_id},
            )

    return RedirectResponse(f"/attempts/{attempt_id}?reported=1", status_code=303)


@app.get("/attempts/{attempt_id}/study", response_class=HTMLResponse)  # NEW route
def study_page(request: Request, attempt_id: int):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.connect() as conn:
        attempt = conn.execute(
            text("SELECT a.id, a.chapter_id, ch.title, ch.course_id "
                 "FROM attempts a JOIN chapters ch ON a.chapter_id = ch.id "
                 "WHERE a.id = :attempt_id AND a.user_id = :user_id"),
            {"attempt_id": attempt_id, "user_id": user_id},
        ).first()

        if attempt is None:
            return RedirectResponse("/dashboard", status_code=303)

        rows = conn.execute(
            text("SELECT s.id, s.name, s.content, s.help_content, "
                 "COUNT(*) AS total, "
                 "SUM(CASE WHEN aa.is_correct THEN 1 ELSE 0 END) AS correct "
                 "FROM attempt_answers aa "
                 "JOIN questions q ON aa.question_id = q.id "
                 "JOIN subtopics s ON q.subtopic_id = s.id "
                 "WHERE aa.attempt_id = :attempt_id "
                 "GROUP BY s.id, s.name, s.content, s.help_content "
                 "ORDER BY s.id"),
            {"attempt_id": attempt_id},
        ).all()

    sections = []
    for r in rows:
        percent = round(100 * r.correct / r.total)
        if percent >= 60:
            continue

        help_text = r.help_content
        if not help_text:
            help_text = generate_help(r.name, r.content)
            if help_text:
                with engine.begin() as conn:
                    conn.execute(
                        text("UPDATE subtopics SET help_content = :help WHERE id = :sid"),
                        {"help": help_text, "sid": r.id},
                    )

        sections.append({"name": r.name, "percent": percent, "help": help_text})

    return templates.TemplateResponse(
        request=request, name="study.html",
        context={"attempt": attempt, "sections": sections},
    )

@app.post("/courses/{course_id}/delete")
def delete_course(request: Request, course_id: int):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM documents WHERE course_id = :course_id AND user_id = :user_id"),
            {"course_id": course_id, "user_id": user_id},
        )
        conn.execute(
            text("DELETE FROM courses WHERE id = :course_id AND user_id = :user_id"),
            {"course_id": course_id, "user_id": user_id},
        )

    return RedirectResponse("/dashboard", status_code=303)

NOTES_STYLE = (
    "Format the notes in simple Markdown so they are easy and pleasant to read:\n"
    "- Begin with one short sentence that says what the topic is.\n"
    "- Use short paragraphs of two or three sentences.\n"
    "- Use bullet lists for steps, features or groups of items.\n"
    "- Put important terms in **bold**.\n"
    "- Put any code in a fenced code block, with the language name right after the three backticks.\n"
    "- Finish with one line that starts with '> Key point:' that sums up the topic.\n"
    "- Do not use headings (no # symbols) and do not repeat the topic name as a title.\n"
)


def generate_subtopic_notes_md(course_title: str, chapter_title: str, subtopic: str) -> str:
    prompt = (
        f'Write beginner-friendly study notes about "{subtopic}", which is part of the chapter '
        f'"{chapter_title}" in the course "{course_title}".\n'
        "Rules:\n"
        "- Explain clearly in simple words, then give one short example "
        "(a small code snippet if it is a programming topic).\n"
        "- Stay strictly on this one topic. Do not cover other topics.\n"
        "- Be accurate. If you are not sure about something, leave it out.\n"
        "- About 200 to 250 words.\n"
        + NOTES_STYLE
    )

    for attempt in range(2):
        started = time.time()
        notes = ask_llm(prompt).strip()
        notes = re.sub(r"(?im)^\s*here (?:are|is) (?:the )?(?:short )?(?:study )?notes\b.*$", "", notes).strip()
        print(f"[notes-md] '{subtopic}' attempt {attempt + 1}: {len(notes)} characters, "
              f"{round(time.time() - started, 1)}s")
        if len(notes) >= 150:
            return notes

    return ""


def generate_subtopic_notes_from_text_md(chapter_title: str, subtopic: str, source_text: str) -> str:
    passages = pick_passages(source_text, subtopic)
    prompt = (
        f'Write short study notes about "{subtopic}" (part of the chapter "{chapter_title}") '
        "using ONLY the material below.\n"
        "Rules:\n"
        "- Use only facts, terms and examples that appear in the material. "
        "Do not add anything from your own knowledge.\n"
        "- Write as much as the material supports and no more. If the material says only one or two "
        "sentences about this topic, write only two or three sentences. Never pad.\n"
        "- Do not describe things the material says about a different topic.\n"
        "- Start directly with the explanation. Do not write an introduction such as "
        "'Here are the study notes'.\n"
        + NOTES_STYLE
        + f"\nMATERIAL:\n{passages}"
    )

    for attempt in range(2):
        started = time.time()
        notes = ask_llm(prompt).strip()
        notes = re.sub(r"(?im)^\s*here (?:are|is) (?:the )?(?:short )?(?:study )?notes\b.*$", "", notes).strip()
        print(f"[notes-pdf-md] '{subtopic}' attempt {attempt + 1}: {len(notes)} characters, "
              f"{round(time.time() - started, 1)}s")
        if len(notes) >= 60:
            return notes

    return ""