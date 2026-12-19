from datetime import date, timedelta

from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text

from database import engine

router = APIRouter()
templates = Jinja2Templates(directory="templates")

REVISIT_DAYS = 7


@router.get("/planner", response_class=HTMLResponse)
def planner_page(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.connect() as conn:
        tasks = conn.execute(
            text("SELECT id, title, due_date, done FROM study_tasks "
                 "WHERE user_id = :uid ORDER BY done, due_date, id"),
            {"uid": user_id},
        ).all()

        weak = conn.execute(
            text("SELECT s.id, s.name, ch.id AS chapter_id, ch.title AS chapter_title, "
                 "c.title AS course_title, COUNT(*) AS total, "
                 "SUM(CASE WHEN aa.is_correct THEN 1 ELSE 0 END) AS correct "
                 "FROM attempt_answers aa "
                 "JOIN attempts a ON aa.attempt_id = a.id "
                 "JOIN questions q ON aa.question_id = q.id "
                 "JOIN subtopics s ON q.subtopic_id = s.id "
                 "JOIN chapters ch ON s.chapter_id = ch.id "
                 "JOIN courses c ON ch.course_id = c.id "
                 "WHERE a.user_id = :uid "
                 "AND a.id = (SELECT MAX(a2.id) FROM attempts a2 "
                 "            WHERE a2.user_id = a.user_id AND a2.chapter_id = a.chapter_id) "
                 "GROUP BY s.id, s.name, ch.id, ch.title, c.title "
                 "HAVING SUM(CASE WHEN aa.is_correct THEN 1 ELSE 0 END) * 100 < 60 * COUNT(*) "
                 "ORDER BY SUM(CASE WHEN aa.is_correct THEN 1 ELSE 0 END) * 1.0 / COUNT(*) "
                 "LIMIT 6"),
            {"uid": user_id},
        ).all()

        revisit = conn.execute(
            text("SELECT ch.id, ch.title, c.title AS course_title, "
                 "CAST(now() AS DATE) - CAST(MAX(a.taken_at) AS DATE) AS days_ago "
                 "FROM chapter_progress cp "
                 "JOIN chapters ch ON cp.chapter_id = ch.id "
                 "JOIN courses c ON ch.course_id = c.id "
                 "JOIN attempts a ON a.chapter_id = ch.id AND a.user_id = cp.user_id "
                 "WHERE cp.user_id = :uid AND cp.status = 'passed' "
                 "GROUP BY ch.id, ch.title, c.title "
                 "HAVING MAX(a.taken_at) < now() - INTERVAL '1 day' * :days "
                 "ORDER BY MAX(a.taken_at) LIMIT 6"),
            {"uid": user_id, "days": REVISIT_DAYS},
        ).all()

    today = date.today()
    return templates.TemplateResponse(
        request=request, name="planner.html",
        context={"tasks": tasks, "weak": weak, "revisit": revisit,
                 "today": today, "tomorrow": today + timedelta(days=1)},
    )


@router.post("/planner/add")
def add_task(request: Request, title: str = Form(...), due_date: str = Form(...)):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    title = title.strip()[:200]
    try:
        due = date.fromisoformat(due_date)
    except ValueError:
        return RedirectResponse("/planner", status_code=303)
    if not title:
        return RedirectResponse("/planner", status_code=303)

    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO study_tasks (user_id, title, due_date) "
                 "VALUES (:uid, :title, :due)"),
            {"uid": user_id, "title": title, "due": due},
        )
    return RedirectResponse("/planner", status_code=303)


@router.post("/planner/{task_id}/toggle")
def toggle_task(request: Request, task_id: int):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.begin() as conn:
        conn.execute(
            text("UPDATE study_tasks SET done = NOT done WHERE id = :id AND user_id = :uid"),
            {"id": task_id, "uid": user_id},
        )
    return RedirectResponse("/planner", status_code=303)


@router.post("/planner/{task_id}/delete")
def delete_task(request: Request, task_id: int):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM study_tasks WHERE id = :id AND user_id = :uid"),
            {"id": task_id, "uid": user_id},
        )
    return RedirectResponse("/planner", status_code=303)