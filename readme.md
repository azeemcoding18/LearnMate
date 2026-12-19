# LearnMate - AI Tutor and Study Manager

A web app that builds a course from any topic or from your own PDF notes,
tests you after every chapter, finds your weak areas, and unlocks the next
chapter only when you score 70%.

## Features
- Courses from a typed topic or an uploaded PDF (chapters taken from the PDF's own headings)
- AI-written notes per subtopic, saved so the AI is only asked once
- Chapter tests with automatic marking and fresh questions on every retake
- Strong and weak area bars, extra help for weak topics, and a button to report a bad question
- Ask a doubt: answers from your notes, with the passages shown
- Study planner with revision suggestions
- Admin page to review reported questions

## Tech stack
Python, FastAPI, Uvicorn, PostgreSQL, Jinja2 templates, Ollama (llama3.2:3b), PyMuPDF

## How to run
1. Install Python, PostgreSQL and Ollama, then run `ollama pull llama3.2:3b`.
2. Create a database named `learnmate` in pgAdmin and run `schema.sql` in it.
3. Copy `.env.example` to `.env` and fill in your own values.
4. Create the virtual environment: `python -m venv venv`, then `.\venv\Scripts\Activate.ps1`.
5. Install the packages: `pip install -r requirements.txt`.
6. Start the server: `uvicorn main:app --reload`, then open http://127.0.0.1:8000


## Limitations
- A small local AI model can make mistakes, so students can report questions.
- Scanned (image-only) PDFs are not supported.
- Retrieval is keyword-based, not embedding-based.
- Designed for local use and a small number of users.

## Author
Azeem Sayyed
