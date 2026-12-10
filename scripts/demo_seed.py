#!/usr/bin/env python3
"""Seed an isolated local Chatra demo database with realistic classroom data.

This script deliberately accepts only the dedicated loopback demo database
created by video-demo. It never targets a shared or remote database.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

BACKEND = Path(__file__).resolve().parents[1]
os.chdir(BACKEND)
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402
load_dotenv(BACKEND / ".env")

from db import DATABASE_URL, SessionLocal  # noqa: E402
from models import (  # noqa: E402
    Assignment, Base, Class, Cohort, Deadline, RagChunk, RagDocument, Submission,
    User, cohort_students,
)
from security import hash_password  # noqa: E402

DEMO_PASSWORD = "ChatraDemo26!"
TEACHER_EMAIL = "marina.sokolova@chatra-demo.net"
STUDENT_EMAILS = ("alina.morozova@chatra-demo.net", "timur.akhmetov@chatra-demo.net")
TEACHER_NAME = "Марина Соколова"
STUDENT_NAMES = ("Алина Морозова", "Тимур Ахметов")
LECTURE_TEXT = (
    "Веб-запрос проходит несколько этапов. DNS сопоставляет доменное имя сайта "
    "с IP-адресом сервера. Затем IP разбивает маршрут на пакеты и доставляет "
    "их между сетями. TCP проверяет порядок и целостность передачи: если пакет "
    "потерялся, он запрашивается повторно. Браузер сначала получает адрес "
    "сервера через DNS, затем устанавливает соединение и отправляет запрос. "
    "Ответ сайта возвращается пакетами по IP, а TCP собирает данные в исходном "
    "порядке. Маршрутизатор пересылает пакеты к следующей сети, опираясь на "
    "таблицу маршрутов. DNS отвечает на вопрос «где находится сайт», IP — "
    "«куда доставить пакет», а TCP — «все ли данные пришли в правильном порядке».")


def guard_database() -> None:
    parsed = urlparse(DATABASE_URL)
    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.port != 55432
        or parsed.path != "/chatra_demo"
        or os.getenv("APP_ENV", "development").lower() == "production"
    ):
        raise SystemExit(
            "Refusing to seed: set DATABASE_URL to the isolated local "
            "chatra_demo database on port 55432 and APP_ENV=development."
        )


def ensure_accounts(db):
    teacher = db.query(User).filter_by(email=TEACHER_EMAIL, org_type="university").one_or_none()
    if teacher is None:
        teacher = User(
            email=TEACHER_EMAIL, hashed_password=hash_password(DEMO_PASSWORD),
            role="teacher", full_name=TEACHER_NAME, org_type="university",
            is_active=True, is_verified=True, ai_unlimited=True,
        )
        db.add(teacher)
    students = []
    for email, name in zip(STUDENT_EMAILS, STUDENT_NAMES):
        student = db.query(User).filter_by(email=email, org_type="university").one_or_none()
        if student is None:
            student = User(
                email=email, hashed_password=hash_password(DEMO_PASSWORD),
                role="student", full_name=name, org_type="university",
                is_active=True, is_verified=True,
            )
            db.add(student)
        students.append(student)
    db.flush()
    return teacher, students


def make_handout(path: Path) -> None:
    from docx import Document
    from docx.shared import Inches, Pt

    doc = Document()
    doc.add_heading("Как браузер находит сайт", 0)
    doc.add_paragraph("Краткий конспект · Вводный университетский курс")
    for heading, paragraph in (
        ("1. DNS — имя в адрес", "DNS находит IP-адрес по доменному имени. Например, имя chatra.ru превращается в адрес сервера."),
        ("2. IP — доставка пакетов", "IP адресует пакеты и помогает маршрутизаторам передавать их между сетями."),
        ("3. TCP — порядок и целостность", "TCP собирает поток данных в исходном порядке и повторно запрашивает потерянные сегменты."),
        ("Путь запроса", "Браузер спрашивает DNS, получает IP-адрес, отправляет запрос по TCP/IP и принимает ответ сайта."),
    ):
        doc.add_heading(heading, level=1)
        p = doc.add_paragraph(paragraph)
        p.paragraph_format.space_after = Pt(8)
    doc.add_picture(str(path.parent / "tcp-ip-map.png"), width=Inches(5.8))
    doc.save(path)


def make_network_diagram(path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1440, 720), "#f5f5f7")
    draw = ImageDraw.Draw(image)
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/SFNS.ttf",
    ]
    font_path = next((p for p in candidates if Path(p).exists()), None)
    font = ImageFont.truetype(font_path, 30) if font_path else ImageFont.load_default()
    title = ImageFont.truetype(font_path, 45) if font_path else font
    draw.text((76, 58), "Путь запроса к сайту", font=title, fill="#1d1d1f")
    boxes = [(85, "Браузер"), (405, "DNS"), (725, "IP / TCP"), (1045, "Сервер")]
    for x, label in boxes:
        draw.rounded_rectangle((x, 285, x + 230, 410), radius=24, fill="#ffffff", outline="#b8dfe5", width=4)
        draw.text((x + 33, 327), label, font=font, fill="#165a66")
    for x1, x2 in ((315, 405), (635, 725), (955, 1045)):
        draw.line((x1, 347, x2, 347), fill="#00a6b8", width=8)
        draw.polygon(((x2 - 16, 332), (x2, 347), (x2 - 16, 362)), fill="#00a6b8")
    for x, text in ((335, "имя → адрес"), (656, "пакеты"), (972, "запрос")):
        draw.text((x - 20, 440), text, font=ImageFont.truetype(font_path, 22) if font_path else font, fill="#535860")
    draw.text((86, 545), "DNS находит адрес  ·  IP доставляет пакеты  ·  TCP сохраняет порядок", font=font, fill="#32343a")
    image.save(path)


def attach_class_data(db, teacher, students, klass):
    existing = db.query(Assignment).filter_by(class_id=klass.id, title="Схема пути веб-запроса").first()
    if existing:
        print(f"Demo data already attached to class {klass.id}.")
        return

    uploads_dir = Path(os.getenv("UPLOAD_DIR", "uploads")).resolve()
    demo_dir = uploads_dir / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    diagram_path = demo_dir / "tcp-ip-map.png"
    handout_path = demo_dir / "networks-handout.docx"
    make_network_diagram(diagram_path)
    make_handout(handout_path)

    base = os.getenv("APP_BASE_URL", "http://localhost:8000").rstrip("/")
    diagram_url = f"{base}/api/uploads/demo/tcp-ip-map.png#Схема_TCP_IP.png"
    handout_url = f"{base}/api/uploads/demo/networks-handout.docx#Конспект_по_сетям.docx"
    post = __import__("models").Posts(
        title=f"[LECTURE][{klass.id}] Как браузер находит сайт",
        body=json.dumps({
            "content": LECTURE_TEXT,
            "description": "DNS, IP и TCP на пути браузерного запроса.",
            "files": [handout_url, diagram_url],
        }, ensure_ascii=False),
        user_id=teacher.id,
        position=1,
    )
    db.add(post)
    db.flush()

    # The demo material has one source chunk. A real embedding is generated so
    # the existing class-chat RAG flow can retrieve it without a mock response.
    from services.chunking import count_tokens
    from services.embeddings import embed_texts
    vector = asyncio.run(embed_texts([LECTURE_TEXT]))[0]
    document = RagDocument(
        filename="Конспект по сетям", mime_type="text/plain", org_type="university",
        post_id=post.id, class_id=klass.id,
        file_url=f"lecture-body:{post.id}",
        content_hash=hashlib.sha256(LECTURE_TEXT.encode()).hexdigest(),
    )
    db.add(document)
    db.flush()
    db.add(RagChunk(
        document_id=document.id, chunk_index=0, text=LECTURE_TEXT,
        token_count=count_tokens(LECTURE_TEXT), embedding=json.dumps(vector),
        class_id=klass.id, post_id=post.id, org_type="university",
        page_number=None, source_type="text",
    ))

    assignment = Assignment(
        class_id=klass.id, title="Схема пути веб-запроса",
        description="Покажите путь от ввода адреса сайта до получения страницы. Подпишите роли DNS, IP и TCP.",
        criteria=json.dumps([
            {"name": "Верный порядок этапов", "weight": 40},
            {"name": "Объяснены DNS, IP и TCP", "weight": 40},
            {"name": "Схема читаема", "weight": 20},
        ], ensure_ascii=False),
        max_score=100, deadline=datetime.now() + timedelta(days=3),
        created_by=teacher.id, is_active=True,
    )
    db.add(assignment)
    db.flush()
    deadline = Deadline(
        cohort_id=klass.cohorts[0].id, assignment_id=assignment.id,
        due_date=datetime.now() + timedelta(days=3), is_published=True,
        no_deadline=False,
    )
    db.add(deadline)
    db.add(Submission(
        assignment_id=assignment.id, student_id=students[0].id,
        deadline_id=deadline.id,
        text_content=(
            "Браузер запрашивает у DNS IP-адрес сайта. Затем отправляет запрос "
            "по TCP: IP доставляет пакеты между сетями, а TCP проверяет их "
            "порядок и повторяет потерянные. Сервер возвращает страницу тем же путём."
        ),
        status="submitted",
    ))
    db.flush()
    print(f"Attached materials, one pending submission and RAG context to class {klass.id}.")
    print(f"DEMO_POST_ID={post.id} DEMO_ASSIGNMENT_ID={assignment.id}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--accounts-only", action="store_true", help="create the three demo accounts")
    mode.add_argument("--attach-to-class", type=int, metavar="CLASS_ID", help="attach the demo lesson, files, assignment and submission to a class created by the demo teacher")
    args = parser.parse_args()
    guard_database()

    db = SessionLocal()
    try:
        teacher, students = ensure_accounts(db)
        if args.accounts_only:
            db.commit()
            print("Created the teacher account and two student accounts.")
            return

        if args.attach_to_class:
            klass = db.query(Class).filter_by(id=args.attach_to_class, created_by=teacher.id, org_type="university").one_or_none()
            if klass is None:
                raise SystemExit("Class not found or not owned by the demo teacher.")
        else:
            klass = db.query(Class).filter_by(name="Информатика 10 класс", created_by=teacher.id, org_type="university").one_or_none()
            if klass is None:
                klass = Class(
                    name="Информатика 10 класс",
                    description="Сети, протоколы и устройство интернета.",
                    created_by=teacher.id, org_type="university", invite_code="482731",
                    teacher=TEACHER_NAME, period="2026/2027", rotation_mode="manual",
                    cover_color="teal", cover_icon="book",
                )
                db.add(klass)
                db.flush()
                cohort = Cohort(
                    class_id=klass.id, academic_year="2026/2027",
                    start_date=date(2026, 9, 1), status="active",
                )
                db.add(cohort)
                db.flush()
                for student in students:
                    klass.members.append(student)
                    cohort.students.append(student)
            else:
                cohort = db.query(Cohort).filter_by(class_id=klass.id, status="active").one()
                for student in students:
                    if student not in klass.members:
                        klass.members.append(student)
                    if student not in cohort.students:
                        cohort.students.append(student)

        db.flush()
        # Scene 4 shows the first student joining via the UI; the second account
        # is also a member of the fully seeded dataset.
        if args.attach_to_class:
            cohort = db.query(Cohort).filter_by(class_id=klass.id, status="active").one_or_none()
            if cohort is None:
                cohort = Cohort(class_id=klass.id, academic_year="2026/2027", start_date=date(2026, 9, 1), status="active")
                db.add(cohort)
                db.flush()
            for student in students[1:]:
                if student not in klass.members:
                    klass.members.append(student)
                if student not in cohort.students:
                    cohort.students.append(student)
        attach_class_data(db, teacher, students, klass)
        db.commit()
        print(f"Seed ready: Информатика 10 класс, invite code {klass.invite_code}.")
        print(f"Teacher: {TEACHER_EMAIL}; students: {', '.join(STUDENT_EMAILS)}; demo password: {DEMO_PASSWORD}")
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
