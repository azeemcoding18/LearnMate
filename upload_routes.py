import json
import math
import re

import pymupdf
from fastapi import APIRouter, Request, Form, UploadFile, File
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text

from database import engine
from llm_service import outline_from_text

from tutor_routes import router as tutor_router

router = APIRouter()
templates = Jinja2Templates(directory="templates")

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 40
MAX_CHAPTERS = 8
MIN_CHARS = 1500

NUMBERED_HEADING = re.compile(r"^(\d{1,2})\.\s+([A-Z][^\n]{2,70})$")


def upload_error(request: Request, message: str):
    return templates.TemplateResponse(
        request=request, name="upload.html",
        context={"error": message}, status_code=400,
    )


def clean_page_text(raw: str) -> str:
    return re.sub(r"(?m)^.*\bPage \d+\s*$\n?", "", raw).strip()


def split_into_segments(pages: list[str]) -> list[str]:
    total = sum(len(p) for p in pages)
    target = max(2500, math.ceil(total / MAX_CHAPTERS))

    segments = []
    current = ""
    for page_text in pages:
        current += page_text + "\n"
        if len(current) >= target:
            segments.append(current.strip())
            current = ""

    if current.strip():
        if segments and len(current) < 800:
            segments[-1] += "\n" + current.strip()
        else:
            segments.append(current.strip())

    return segments


def find_sections(full_text: str) -> list[dict]:
    lines = full_text.splitlines()

    marks = []
    expected = 1
    for index, line in enumerate(lines):
        match = NUMBERED_HEADING.match(line.strip())
        if not match:
            continue
        number = int(match.group(1))
        title = match.group(2).strip()
        if title[-1] in ".?:,;":
            continue
        if number == expected or number == expected + 1:
            marks.append((index, title))
            expected = number + 1

    if len(marks) < 3:
        return []

    sections = []
    for n, (start, title) in enumerate(marks):
        end = marks[n + 1][0] if n + 1 < len(marks) else len(lines)
        sections.append({"title": title, "text": "\n".join(lines[start:end]).strip()})

    preamble = "\n".join(lines[:marks[0][0]]).strip()
    if preamble:
        sections[0]["text"] = preamble + "\n" + sections[0]["text"]

    return sections


def group_sections(sections: list[dict]) -> list[list[dict]]:
    total = sum(len(s["text"]) for s in sections)
    target = max(2500, math.ceil(total / MAX_CHAPTERS))

    groups = []
    current = []
    size = 0
    for section in sections:
        current.append(section)
        size += len(section["text"])
        if size >= target:
            groups.append(current)
            current = []
            size = 0

    if current:
        if groups and size < 800:
            groups[-1].extend(current)
        else:
            groups.append(current)

    return groups


def chapter_title(titles: list[str]) -> str:
    if len(titles) == 1:
        title = titles[0]
    else:
        title = " & ".join(titles[:2])
        if len(titles) > 2:
            title += " & more"
    return title[:80]


@router.get("/upload", response_class=HTMLResponse)
def upload_page(request: Request):
    if not request.session.get("user_id"):
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request=request, name="upload.html", context={})


@router.post("/upload", response_class=HTMLResponse)
async def upload_pdf(request: Request, file: UploadFile = File(...)):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    filename = (file.filename or "notes.pdf").strip()
    if not filename.lower().endswith(".pdf"):
        return upload_error(request, "Please upload a PDF file.")

    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return upload_error(request, "That file is too large. The limit is 10 MB.")
    if not data.startswith(b"%PDF"):
        return upload_error(request, "That file does not look like a real PDF.")

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        return upload_error(request, "Could not open that PDF. It may be damaged.")

    if doc.needs_pass:
        return upload_error(request, "That PDF is password protected.")
    if doc.page_count > MAX_PAGES:
        return upload_error(request, f"That PDF has too many pages. The limit is {MAX_PAGES}.")

    pages = [clean_page_text(page.get_text()) for page in doc]
    page_count = doc.page_count
    doc.close()

    total_chars = sum(len(p) for p in pages)
    if total_chars < MIN_CHARS:
        return upload_error(
            request,
            "This PDF has almost no readable text. It may be scanned images, which are not supported yet.",
        )

    sections = find_sections("\n".join(pages))

    if sections:
        groups = group_sections(sections)
        segments = ["\n\n".join(s["text"] for s in group) for group in groups]
        outline = [
            {"title": chapter_title([s["title"] for s in group]),
             "subtopics": [s["title"] for s in group][:4]}
            for group in groups
        ]
        print(f"[upload] found {len(sections)} numbered sections, made {len(groups)} chapters")
    else:
        segments = split_into_segments(pages)

        named = []
        for segment in segments:
            info = await run_in_threadpool(outline_from_text, segment)
            named.append(info)

        if not any(named):
            return upload_error(request, "The AI could not read this material right now. Please try again.")

        outline = []
        for number, info in enumerate(named, start=1):
            if info:
                outline.append(info)
            else:
                outline.append({"title": f"Section {number}", "subtopics": ["Key ideas"]})
        print(f"[upload] no numbered sections found, used {len(segments)} page-based chapters")

    with engine.begin() as conn:
        document_id = conn.execute(
            text("INSERT INTO documents (user_id, filename, page_count, char_count, segments) "
                 "VALUES (:user_id, :filename, :pages, :chars, :segments) RETURNING id"),
            {"user_id": user_id, "filename": filename[:255], "pages": page_count,
             "chars": total_chars, "segments": json.dumps(segments)},
        ).scalar()

    return templates.TemplateResponse(
        request=request, name="outline_review.html",
        context={
            "subject": filename.rsplit(".", 1)[0].replace("_", " "),
            "chapters": outline,
            "action": "/upload/save",
            "document_id": document_id,
        },
    )


@router.post("/upload/save")
def save_uploaded_course(
    request: Request,
    course_title: str = Form(...),
    document_id: int = Form(...),
    titles: list[str] = Form(...),
    subtopics: list[str] = Form(...),
):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/login", status_code=303)

    with engine.begin() as conn:
        document = conn.execute(
            text("SELECT id, segments FROM documents WHERE id = :id AND user_id = :user_id"),
            {"id": document_id, "user_id": user_id},
        ).first()

        if document is None:
            return RedirectResponse("/upload", status_code=303)

        segments = json.loads(document.segments)

        course_id = conn.execute(
            text("INSERT INTO courses (user_id, title, source_type) "
                 "VALUES (:user_id, :title, 'notes') RETURNING id"),
            {"user_id": user_id, "title": course_title.strip()},
        ).scalar()

        chapter_number = 0
        for index, (title, subtopic_text) in enumerate(zip(titles, subtopics)):
            title = title.strip()
            if not title:
                continue

            chapter_number += 1
            source_text = segments[index] if index < len(segments) else None
            chapter_id = conn.execute(
                text("INSERT INTO chapters (course_id, chapter_number, title, source_text) "
                     "VALUES (:course_id, :number, :title, :source_text) RETURNING id"),
                {"course_id": course_id, "number": chapter_number,
                 "title": title, "source_text": source_text},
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

        conn.execute(
            text("UPDATE documents SET course_id = :course_id WHERE id = :id"),
            {"course_id": course_id, "id": document_id},
        )

    return RedirectResponse(f"/courses/{course_id}", status_code=303)