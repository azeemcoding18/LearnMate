from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text

from database import engine
from llm_service import answer_question

router = APIRouter()
templates = Jinja2Templates(directory="templates")


def load_chapter(user_id: int, chapter_id: int):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT ch.id, ch.title, ch.content, ch.source_text, ch.course_id, "
                 "c.title AS course_title, cp.status "
                 "FROM chapters ch "
                 "JOIN courses c ON ch.course_id = c.id "
                 "JOIN chapter_progress cp ON cp.chapter_id = ch.id AND cp.user_id = :user_id "
                 "WHERE ch.id = :chapter_id AND c.user_id = :user_id"),
            {"chapter_id": chapter_id, "user_id": user_id},
        ).first()


@router.get("/chapters/{chapter_id}/ask", response_class=HTMLResponse)
def ask_page(request: Request, chapter_id: int):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    chapter = load_chapter(user_id, chapter_id)
    if chapter is None:
        return RedirectResponse("/dashboard", status_code=303)
    if chapter.status == "locked":
        return RedirectResponse(f"/courses/{chapter.course_id}", status_code=303)

    return templates.TemplateResponse(
        request=request, name="ask.html",
        context={"chapter": chapter, "question": "", "result": None, "failed": False},
    )


@router.post("/chapters/{chapter_id}/ask", response_class=HTMLResponse)
def ask_question(request: Request, chapter_id: int, question: str = Form(...)):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    chapter = load_chapter(user_id, chapter_id)
    if chapter is None:
        return RedirectResponse("/dashboard", status_code=303)
    if chapter.status == "locked":
        return RedirectResponse(f"/courses/{chapter.course_id}", status_code=303)

    material = chapter.source_text or chapter.content
    if not material:
        return RedirectResponse(f"/chapters/{chapter_id}", status_code=303)

    question = question.strip()[:500]
    result = answer_question(question, material)

    return templates.TemplateResponse(
        request=request, name="ask.html",
        context={"chapter": chapter, "question": question,
                 "result": result or None, "failed": not result},
    )