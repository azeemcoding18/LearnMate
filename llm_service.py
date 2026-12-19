import json
import random
import re
import time

import ollama

MODEL_NAME = "llama3.2:3b"

BAD_REFERENCE = re.compile(r"\b(following|above|below|given)\s+(\w+\s+)?(code|program|snippet|script)\b", re.IGNORECASE)
ABOVE_OPTION = re.compile(r"\b(all|none|both)\s+of\s+(the\s+)?(above|these)\b", re.IGNORECASE)
YES_NO = {"yes", "no", "true", "false"}
UNDEFINED_VARS = re.compile(r"\b[xyz]\s*(?:[-+*/%<>]|==|!=)\s*[xyz]\b|\bvariables?\s+[xyz]\b")


def ask_llm(prompt: str, json_mode: bool = False) -> str:
    try:
        response = ollama.chat(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
            format="json" if json_mode else None,
        )
    except Exception as error:
        print(f"[llm] AI call failed: {error}")
        return ""
    return response.message.content


def generate_outline(subject: str) -> list[dict]:
    prompt = (
        f"Create a beginner-friendly course outline for the subject: {subject}.\n"
        "Rules:\n"
        "- Cover the core topics of this subject in logical learning order.\n"
        "- Every chapter title must be different, and different from the subject name.\n"
        "- Only include concepts that really belong to this subject.\n"
        "- Give 5 chapters, each with 3 subtopics.\n"
        "Reply ONLY with JSON in exactly this shape:\n"
        '{"chapters": [{"title": "...", "subtopics": ["...", "...", "..."]}]}'
    )

    for attempt in range(2):
        print(f"[outline] attempt {attempt + 1} started")
        started = time.time()
        try:
            raw = ask_llm(prompt, json_mode=True)
            print(f"[outline] AI replied in {round(time.time() - started, 1)}s")
            data = json.loads(raw)
            cleaned = []
            for chapter in data["chapters"]:
                title = str(chapter["title"]).strip()
                subtopics = [str(s).strip() for s in chapter["subtopics"] if str(s).strip()]
                if title and subtopics:
                    cleaned.append({"title": title, "subtopics": subtopics})
            if cleaned:
                return cleaned
        except (json.JSONDecodeError, KeyError, TypeError) as error:
            print(f"[outline] attempt {attempt + 1} failed: {error}")

    return []


def generate_subtopic_notes(course_title: str, chapter_title: str, subtopic: str) -> str:
    prompt = (
        f'Write beginner-friendly study notes about "{subtopic}", which is part of the chapter '
        f'"{chapter_title}" in the course "{course_title}".\n'
        "Rules:\n"
        "- Explain clearly in simple words, then give one short example "
        "(a small code snippet if it is a programming topic).\n"
        "- Stay strictly on this one topic. Do not cover other topics.\n"
        "- Use plain text only: no markdown symbols like ** or #, and no ``` fences.\n"
        "- Be accurate. If you are not sure about something, leave it out.\n"
        "- About 200 to 250 words."
    )

    for attempt in range(2):
        started = time.time()
        notes = ask_llm(prompt).replace("```", "").strip()
        print(f"[notes] '{subtopic}' attempt {attempt + 1}: {len(notes)} characters, "
              f"{round(time.time() - started, 1)}s")
        if len(notes) >= 150:
            return notes

    return ""


def questions_for_subtopic(chapter_title: str, subtopic: str, notes: str) -> list[dict]:
    prompt = (
        f'Write 3 multiple-choice questions about "{subtopic}" from the chapter "{chapter_title}".\n'
        "Use ONLY the study notes below as your source.\n\n"
        f"STUDY NOTES:\n{notes}\n\n"
        "Rules:\n"
        "- Every question must be fully self-contained. Never refer to 'the following code' or 'the program above'. "
        "If a question needs code or variables, write them inside the question text, "
        "for example: 'x = 5; y = 3; print(x + y)'. Never mention a variable without giving its value.\n"
        "- Do NOT write yes/no or true/false questions. Ask 'what', 'which' or 'how' questions.\n"
        "- Exactly one answer must be clearly correct, and it must agree with the study notes. "
        "The 3 wrong answers must be plausible but clearly wrong, never jokes.\n"
        "- The four answers must have clearly different meanings. No two answers may mean the same thing.\n"
        "- Test understanding of concepts, not opinions.\n"
        "- Keep all answers short.\n"
        "- Never use 'all of the above' or 'none of the above'. Make all four answers similar in length.\n"
        "Reply ONLY with JSON in exactly this shape:\n"
        '{"questions": [{"question": "...", "correct_answer": "...", '
        '"wrong_answers": ["...", "...", "..."], "explanation": "..."}]}'
    )

    for attempt in range(2):
        try:
            data = json.loads(ask_llm(prompt, json_mode=True))
            good = []
            for q in data["questions"]:
                question = str(q["question"]).strip()
                correct = str(q["correct_answer"]).strip()

                wrong = []
                for w in q["wrong_answers"]:
                    w = str(w).strip()
                    if w and w.lower() != correct.lower() and w not in wrong:
                        wrong.append(w)

                if not question or not correct or len(wrong) < 3:
                    continue
                if BAD_REFERENCE.search(question):
                    continue
                if UNDEFINED_VARS.search(question) and "=" not in question:
                    continue

                options = [correct] + wrong[:3]
                if any(ABOVE_OPTION.search(option) for option in options):
                    continue
                if any(option.strip(" .!").lower() in YES_NO for option in options):
                    continue

                random.shuffle(options)
                good.append({
                    "question": question,
                    "options": options,
                    "correct_letter": "ABCD"[options.index(correct)],
                    "explanation": str(q.get("explanation", "")).strip(),
                })

            print(f"[questions] '{subtopic}' attempt {attempt + 1}: {len(good)} valid")
            if len(good) >= 2 or (attempt == 1 and good):
                return good[:2]
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            print(f"[questions] '{subtopic}' attempt {attempt + 1} failed: {error}")

    return []


def generate_help(subtopic: str, notes: str) -> str:
    prompt = (
        f'A student is struggling with "{subtopic}". Here are the notes they already read:\n\n'
        f"{notes}\n\n"
        "Write extra help in this order:\n"
        "1. Explain the main idea again in simpler words, step by step.\n"
        "2. Give 2 NEW short examples. For code, write the exact code and its exact output "
        "as a comment, for example: print(x + 1)  # prints 6\n"
        "3. Write 3 short practice exercises for the student to try. Do not give the answers.\n"
        "Rules:\n"
        "- Only use facts that are in the notes above. Do not add new facts.\n"
        "- Do NOT use analogies or comparisons to everyday life.\n"
        "- Plain text only (no markdown symbols like ** or #, no ``` fences).\n"
        "- About 200 words."
    )

    for attempt in range(2):
        started = time.time()
        text_out = ask_llm(prompt).replace("```", "").strip()
        print(f"[help] '{subtopic}' attempt {attempt + 1}: {len(text_out)} characters, "
              f"{round(time.time() - started, 1)}s")
        if len(text_out) >= 150:
            return text_out

    return ""

def outline_from_text(segment_text: str) -> dict:
    prompt = (
        "Read the study material below and name it as one chapter of a course.\n"
        "Rules:\n"
        "- Give a short chapter title (at most 8 words) that describes what the material is about.\n"
        "- List 3 to 4 specific subtopics that are actually covered in the material, in the order they appear.\n"
        "- Use only topics that appear in the material.\n"
        "Reply ONLY with JSON in exactly this shape:\n"
        '{"title": "...", "subtopics": ["...", "...", "..."]}\n\n'
        f"STUDY MATERIAL:\n{segment_text[:3500]}"
    )

    for attempt in range(2):
        try:
            data = json.loads(ask_llm(prompt, json_mode=True))
            title = str(data["title"]).strip()
            subtopics = [str(s).strip() for s in data["subtopics"] if str(s).strip()]
            if title and subtopics:
                print(f"[upload] named chapter: {title}")
                return {"title": title, "subtopics": subtopics[:4]}
        except (json.JSONDecodeError, KeyError, TypeError) as error:
            print(f"[upload] attempt {attempt + 1} failed: {error}")

    return {}

def pick_passages(source_text: str, subtopic: str, max_chars: int = 3000) -> str:
    if len(source_text) <= max_chars:
        return source_text

    words = {w for w in re.findall(r"[a-z0-9]+", subtopic.lower()) if len(w) > 2}
    phrase = subtopic.lower().strip()

    pieces = []
    current = ""
    for line in source_text.splitlines():
        current += line + "\n"
        if len(current) >= 600:
            pieces.append(current.strip())
            current = ""
    if current.strip():
        pieces.append(current.strip())

    bonus = [0] * len(pieces)
    for i, piece in enumerate(pieces):
        if phrase and phrase in piece.lower():
            bonus[i] += 10
            if i + 1 < len(pieces):
                bonus[i + 1] += 3

    def score(i: int) -> int:
        lower = pieces[i].lower()
        return sum(1 for w in words if w in lower) + bonus[i]

    ranked = sorted(range(len(pieces)), key=lambda i: (-score(i), i))

    chosen = []
    size = 0
    for i in ranked:
        if size + len(pieces[i]) > max_chars:
            continue
        chosen.append(i)
        size += len(pieces[i])

    chosen.sort()
    return "\n".join(pieces[i] for i in chosen)


def generate_subtopic_notes_from_text(chapter_title: str, subtopic: str, source_text: str) -> str:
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
        "- Plain text only: no markdown symbols like ** or #, and no ``` fences.\n\n"
        f"MATERIAL:\n{passages}"
    )

    for attempt in range(2):
        started = time.time()
        notes = ask_llm(prompt).replace("```", "")
        notes = re.sub(r"(?im)^\s*here (?:are|is) (?:the )?(?:short )?(?:study )?notes\b.*$", "", notes).strip()
        print(f"[notes-pdf] '{subtopic}' attempt {attempt + 1}: {len(notes)} characters, "
              f"{round(time.time() - started, 1)}s")
        if len(notes) >= 60:
            return notes

    return ""

def answer_question(question: str, material: str) -> dict:
    passages = pick_passages(material, question)
    prompt = (
        "You are a patient tutor. A student asked a question about their study material.\n"
        f"QUESTION: {question}\n\n"
        f"MATERIAL:\n{passages}\n\n"
        "Rules:\n"
        "- If the material contains the answer, set in_notes to true and answer using only the material.\n"
        "- If the material does not contain the answer, set in_notes to false and give a short, "
        "careful general answer.\n"
        "- Explain in simple words, in at most 6 sentences.\n"
        "- Plain text only, no markdown symbols.\n"
        'Reply ONLY with JSON in exactly this shape: {"in_notes": true, "answer": "..."}'
    )

    for attempt in range(2):
        try:
            data = json.loads(ask_llm(prompt, json_mode=True))
            answer = str(data["answer"]).strip()
            flag = data.get("in_notes")
            in_notes = flag is True or str(flag).lower() == "true"
            if answer:
                return {"answer": answer, "in_notes": in_notes, "passages": passages}
        except (json.JSONDecodeError, KeyError, TypeError) as error:
            print(f"[ask] attempt {attempt + 1} failed: {error}")

    return {}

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