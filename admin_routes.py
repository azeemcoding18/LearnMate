from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text

from database import engine

router = APIRouter()
templates = Jinja2Templates(directory="templates")


def admin_user_id(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT is_admin FROM users WHERE id = :id"), {"id": user_id}
        ).first()
    if row and row.is_admin:
        return user_id
    return None


@router.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request):
    if not admin_user_id(request):
        return RedirectResponse("/dashboard", status_code=303)

    with engine.connect() as conn:
        stats = conn.execute(
            text("SELECT (SELECT COUNT(*) FROM users) AS users, "
                 "(SELECT COUNT(*) FROM courses) AS courses, "
                 "(SELECT COUNT(*) FROM chapters) AS chapters, "
                 "(SELECT COUNT(*) FROM attempts) AS attempts, "
                 "(SELECT COUNT(*) FROM questions) AS questions, "
                 "(SELECT COUNT(*) FROM questions WHERE flagged) AS flagged")
        ).first()

        flagged = conn.execute(
            text("SELECT q.id, q.question_text, q.option_a, q.option_b, q.option_c, q.option_d, "
                 "q.correct_option, q.explanation, ch.title AS chapter_title, c.title AS course_title "
                 "FROM questions q "
                 "JOIN chapters ch ON q.chapter_id = ch.id "
                 "JOIN courses c ON ch.course_id = c.id "
                 "WHERE q.flagged ORDER BY q.id")
        ).all()

    return templates.TemplateResponse(
        request=request, name="admin.html",
        context={"stats": stats, "flagged": flagged},
    )


@router.post("/admin/questions/{question_id}/restore")
def restore_question(request: Request, question_id: int):
    if not admin_user_id(request):
        return RedirectResponse("/dashboard", status_code=303)

    with engine.begin() as conn:
        conn.execute(
            text("UPDATE questions SET flagged = FALSE WHERE id = :id"), {"id": question_id}
        )
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/questions/{question_id}/delete")
def delete_question(request: Request, question_id: int):
    if not admin_user_id(request):
        return RedirectResponse("/dashboard", status_code=303)

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM questions WHERE id = :id"), {"id": question_id})
    return RedirectResponse("/admin", status_code=303)