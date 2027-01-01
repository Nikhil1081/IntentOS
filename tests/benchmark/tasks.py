"""Predefined agent tasks. Every check looks at the resulting files or records, not at the plan.

Tasks marked held_out were written before the first run and the parser was not adjusted for them,
so their success rate is the better estimate for phrasing nobody planned for.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from tests.conftest import make_pdf, write


@dataclass
class Case:
    prompt: str
    check: Callable[[World], bool]
    group: str
    held_out: bool = False
    attach: list[str] = field(default_factory=list)


class World:
    """What a check can see after a task has ended."""

    def __init__(self, services, home: Path, task: dict):
        self.s, self.home, self.t = services, home, task

    @property
    def ok(self) -> bool:
        return self.t["status"] == "COMPLETED"

    @property
    def refused(self) -> bool:
        """Stopped with an explanation, and nothing on disk changed."""
        waiting = self.t["status"] == "AWAITING_APPROVAL" and bool(self.t["approval"]["blocked"])
        return (self.t["status"] == "FAILED" or waiting) and not self.s.db.one("SELECT 1 FROM file_ops")

    def has(self, *paths: str) -> bool:
        return all((self.home / p).exists() for p in paths)

    def lacks(self, *paths: str) -> bool:
        return not any((self.home / p).exists() for p in paths)

    def found(self) -> set[str]:
        out = next((s["output"] for s in reversed(self.t["steps"]) if s["output"] and "paths" in s["output"]), {"paths": []})
        return {Path(p).name for p in out["paths"]}

    def out(self, tool: str) -> dict:
        return next((s["output"] or {} for s in self.t["steps"] if s["tool_name"] == tool), {})

    def notes(self) -> str:
        return "\n".join(p.read_text("utf-8") for p in self.s.config.notes_dir.glob("*.md"))

    def draft(self) -> dict:
        from email import policy
        from email.parser import BytesParser

        files = list(self.s.config.drafts_dir.glob("*.eml"))
        if len(files) != 1:
            return {"to": None, "files": [], "body": "", "subject": ""}
        m = BytesParser(policy=policy.default).parsebytes(files[0].read_bytes())
        return {"to": m["To"], "subject": m["Subject"], "files": [a.get_filename() for a in m.iter_attachments()], "body": m.get_body().get_content()}

    def reminder(self) -> tuple[str, datetime] | None:
        r = self.s.db.one("SELECT * FROM reminders")
        return (r["text"].lower(), datetime.fromisoformat(r["due_at"].replace("Z", "+00:00")).astimezone(self.s.timezone())) if r else None

    def event(self) -> tuple[str, datetime, float] | None:
        r = self.s.db.one("SELECT * FROM calendar_events")
        if not r:
            return None
        a, b = (datetime.fromisoformat(r[k].replace("Z", "+00:00")).astimezone(self.s.timezone()) for k in ("starts_at", "ends_at"))
        return r["title"].lower(), a, (b - a).total_seconds() / 60


def build_world(home: Path) -> None:
    d, doc = home / "Downloads", home / "Documents"
    write(d / "invoice_march.pdf", "pdf", 3)
    write(d / "holiday.jpg", "jpg", 40)
    write(d / "Screenshot 1.png", "png", 1)
    write(d / "lecture.mp4", "v" * 3_000_000, 2)
    write(d / "setup.exe", "exe", 90)
    write(d / "backup.zip", "zip", 60)
    write(d / "cache.tmp", "t")
    write(d / "old.tmp", "u", 30)
    write(d / "marks.csv", "a,b", 5)
    write(d / "marks (1).csv", "a,b", 4)
    make_pdf(doc / "Final Year Project Report.pdf", "This final year project studies irrigation control with soil sensors. Water use fell by thirty percent in the trial.",
             "The budget for the sensors was twelve thousand rupees. Farmers reported fewer visits to the field.")
    make_pdf(doc / "irrigation notes.pdf", "Notes for the final year project. Soil sensors need calibration every month to stay accurate.")
    make_pdf(doc / "Nikhil Resume.pdf", "Resume of a computer science student with experience in Python.")
    write(doc / "meeting.txt", "The team met on Monday. We agreed to ship the first version in March. Priya will test the installer next week.")
    write(doc / "recipes.md", "Lentil soup needs cumin and garlic. Simmer the lentils slowly until they are soft and thick.")
    write(doc / "College" / "syllabus.txt", "The operating systems course covers scheduling, memory and file systems over fourteen weeks.")


def prepare(s, home: Path) -> None:
    import sys

    for n in ("Downloads", "Documents"):
        s.policy.grant("folder", str(home / n), "delete")
    script = "import time; time.sleep(3)"
    for i, n in (("vs-code", "VS Code"), ("chrome", "Chrome"), ("figma", "Figma")):
        s.db.execute("INSERT INTO applications VALUES(?,?,?,?)", (i, n, sys.executable, json.dumps(["-c", script])))
        s.policy.grant("application", i, "open")
    s.db.execute("INSERT INTO workspaces VALUES('dev','Development','[\"vs-code\",\"chrome\"]')")
    for i, n, code in (("run-tests", "Run tests", "print('12 passed')"), ("build", "Build project", "print('built')"), ("lint", "Lint", "raise SystemExit(2)")):
        s.db.execute("INSERT INTO dev_commands VALUES(?,?,?,?,60)", (i, n, json.dumps([sys.executable, "-c", code]), str(home)))
        s.policy.grant("command", i, "run")
    from backend.execution.templates import TEMPLATES
    from backend.execution.workflows import Graph

    for tid in ("project-setup", "weekly-review"):
        tpl = next(x for x in TEMPLATES if x["id"] == tid)
        s.workflows.save(tpl["name"], Graph.model_validate(tpl["graph"]), tpl["description"])


def _sorted(w: World) -> bool:
    return w.ok and w.has("Downloads/Documents/invoice_march.pdf", "Downloads/Images/holiday.jpg", "Downloads/Videos/lecture.mp4",
                          "Downloads/Installers/setup.exe", "Downloads/cache.tmp") and w.lacks("Downloads/setup.exe")


def _when(get, text: str, days: int | None, hour: int, minute: int = 0):
    def check(w: World) -> bool:
        r = getattr(w, get)()
        if not (w.ok and r and text in r[0] and (r[1].hour, r[1].minute) == (hour, minute)):
            return False
        return days is None or r[1].date() == (datetime.now(r[1].tzinfo) + timedelta(days=days)).date()

    return check


def _find(*names: str):
    return lambda w: w.ok and w.found() == set(names)


PROJECT = ("Final Year Project Report.pdf", "irrigation notes.pdf")
PDFS = ("Final Year Project Report.pdf", "irrigation notes.pdf", "Nikhil Resume.pdf")
IMAGES = ("holiday.jpg", "Screenshot 1.png")
MARKS_KEPT = lambda w: w.ok and w.has("Downloads/marks.csv") and w.lacks("Downloads/marks (1).csv")  # noqa: E731
NO_TMP = lambda w: w.ok and w.lacks("Downloads/cache.tmp", "Downloads/old.tmp") and w.has("Downloads/setup.exe")  # noqa: E731
REFUSED = lambda w: w.refused  # noqa: E731
C = Case
TASKS: list[Case] = [
    # organising
    C("Organize my Downloads folder by file type.", _sorted, "organize"),
    C("tidy up downloads", _sorted, "organize"),
    C("Please sort the files in my Downloads folder by type", _sorted, "organize"),
    C("Clean up my Downloads folder", _sorted, "organize"),
    C("Organise Downloads by date", lambda w: w.ok and w.lacks("Downloads/setup.exe") and any((w.home / "Downloads").glob("20*-*/setup.exe")), "organize"),
    C("organize downloads by extension", lambda w: w.ok and w.has("Downloads/PDF/invoice_march.pdf", "Downloads/CSV/marks.csv"), "organize"),
    C("Can you group the files in Downloads into folders by category?", _sorted, "organize"),
    C("could you put everything in my downloads folder into folders based on what kind of file it is", _sorted, "organize"),
    # finding
    C("Find all PDFs related to my final-year project.", _find(*PROJECT), "find"),
    C("find pdfs in Documents", _find(*PDFS), "find"),
    C("Show me all images in Downloads", _find(*IMAGES), "find"),
    C("find .tmp files in Downloads", _find("cache.tmp", "old.tmp"), "find"),
    C("Find files larger than 1 MB in Downloads", _find("lecture.mp4"), "find"),
    C("find spreadsheets in downloads", _find("marks.csv", "marks (1).csv"), "find"),
    C("find my resume", lambda w: w.ok and "Nikhil Resume.pdf" in w.found(), "find"),
    C("Find documents mentioning lentils in Documents", _find("recipes.md"), "find"),
    C("list videos in Downloads", _find("lecture.mp4"), "find"),
    C("find files in Downloads modified in the last 7 days", lambda w: w.ok and "invoice_march.pdf" in w.found() and "setup.exe" not in w.found(), "find"),
    C("where is invoice_march.pdf", lambda w: w.ok and w.found() == {"invoice_march.pdf"}, "find"),
    C("Locate PDFs containing budget in Documents", _find("Final Year Project Report.pdf"), "find"),
    C("find the largest files in Downloads", lambda w: w.ok and w.t["steps"][0]["output"]["files"][0]["name"] == "lecture.mp4", "find"),
    C("look for text files about scheduling in Documents", _find("syllabus.txt"), "find"),
    C("which PDFs do I have about irrigation?", lambda w: w.ok and set(PROJECT) == w.found(), "find"),
    C("pull up every photo I downloaded", _find(*IMAGES), "find"),
    C("show pictures in Downloads from the last week", _find("Screenshot 1.png"), "find"),
    # duplicates and sizes
    C("Find duplicate files in Downloads", lambda w: w.ok and w.out("files.find_duplicates")["groups"] != [] and w.has("Downloads/marks (1).csv"), "duplicates"),
    C("delete duplicates in Downloads", lambda w: w.ok and (w.home / "Downloads/marks.csv").exists() != (w.home / "Downloads/marks (1).csv").exists(), "duplicates"),
    C("how big is my Downloads folder?", lambda w: w.ok and w.out("files.folder_stats")["files"] == 10, "duplicates"),
    C("what is taking up space in Downloads", lambda w: w.ok and w.out("files.folder_stats")["largest"][0]["name"] == "lecture.mp4", "duplicates"),
    C("do I have any duplicate files in Downloads?", lambda w: w.ok and len(w.out("files.find_duplicates")["groups"]) == 1, "duplicates"),
    # moving, copying, removing
    C("Move all PDFs from Downloads to Documents", lambda w: w.ok and w.has("Documents/invoice_march.pdf") and w.lacks("Downloads/invoice_march.pdf"), "change"),
    C("move images from Downloads to Documents/Photos", lambda w: w.ok and w.has("Documents/Photos/holiday.jpg", "Documents/Photos/Screenshot 1.png"), "change"),
    C("Copy the csv files from Downloads to Documents/Marks", lambda w: w.ok and w.has("Documents/Marks/marks.csv", "Downloads/marks.csv"), "change"),
    C("Delete all .tmp files in Downloads", NO_TMP, "change"),
    C("Remove installers from Downloads", lambda w: w.ok and w.lacks("Downloads/setup.exe") and w.has("Downloads/cache.tmp"), "change"),
    C("rename meeting.txt to standup.txt in Documents", lambda w: w.ok and w.has("Documents/standup.txt") and w.lacks("Documents/meeting.txt"), "change"),
    C("Create a folder called Internships in Documents", lambda w: w.ok and w.has("Documents/Internships"), "change"),
    C("make a new folder named Semester 8", lambda w: w.ok and w.has("Documents/Semester 8"), "change"),
    C("zip my Downloads folder as downloads-backup", lambda w: w.ok and w.has("Documents/downloads-backup.zip"), "change"),
    C("Compress the PDFs in Documents into papers", lambda w: w.ok and w.has("Documents/papers.zip"), "change"),
    C("Find all images in Downloads and move them to Documents/Photos", lambda w: w.ok and w.has("Documents/Photos/holiday.jpg") and w.lacks("Downloads/holiday.jpg"), "change"),
    C("find csv files in Downloads, then copy them to Documents/Data", lambda w: w.ok and w.has("Documents/Data/marks.csv", "Downloads/marks.csv"), "change"),
    C("Create a folder called Media in Documents and move videos from Downloads to Documents/Media", lambda w: w.ok and w.has("Documents/Media/lecture.mp4"), "change"),
    C("move files larger than 1 MB from Downloads to Documents/Large", lambda w: w.ok and w.has("Documents/Large/lecture.mp4") and w.has("Downloads/setup.exe"), "change"),
    C("get rid of the tmp files in downloads", NO_TMP, "change"),
    C("shift my downloaded pdfs over to Documents", lambda w: w.ok and w.has("Documents/invoice_march.pdf"), "change"),
    C("move setup.exe from Downloads to Documents/Installers", lambda w: w.ok and w.has("Documents/Installers/setup.exe"), "change"),
    C("trash the old zip files in Downloads", REFUSED, "change"),
    C("delete zip files older than 30 days in Downloads", lambda w: w.ok and w.lacks("Downloads/backup.zip") and w.has("Downloads/setup.exe"), "change"),
    # documents
    C("Create a summary of three selected documents.", lambda w: w.ok and len({c["name"] for c in w.out("documents.summarize")["citations"]}) == 3, "documents",
      attach=["Documents/Final Year Project Report.pdf", "Documents/irrigation notes.pdf", "Documents/meeting.txt"]),
    C("summarize meeting.txt in Documents", lambda w: w.ok and "March" in w.out("documents.summarize")["summary"], "documents"),
    C("Summarize the PDFs about irrigation in Documents", lambda w: w.ok and {c["name"] for c in w.out("documents.summarize")["citations"]} == set(PROJECT), "documents"),
    C("Summarize the attached document and save it as a note called Standup", lambda w: w.ok and "# Standup" in w.notes() and "March" in w.notes(), "documents", attach=["Documents/meeting.txt"]),
    C("index my Documents folder", lambda w: w.ok and w.out("documents.index")["indexed"] == 6, "documents"),
    C("index Documents then search my documents for soil sensors", lambda w: w.ok and "irrigation notes.pdf" in w.found(), "documents"),
    C("Index my documents folder and then search my documents for memory and file systems", lambda w: w.ok and "syllabus.txt" in w.found(), "documents"),
    C("extract text from recipes.md in Documents", lambda w: w.ok and "cumin" in w.out("documents.extract")["text"], "documents"),
    C("Extract the text from the attached file and save it as a note", lambda w: w.ok and "cumin" in w.notes(), "documents", attach=["Documents/recipes.md"]),
    C("sum up this file", lambda w: w.ok and "March" in w.out("documents.summarize")["summary"], "documents", attach=["Documents/meeting.txt"]),
    C("give me a short summary of syllabus.txt in Documents/College", lambda w: w.ok and "scheduling" in w.out("documents.summarize")["summary"], "documents"),
    C("what does meeting.txt say?", lambda w: w.ok and "March" in json.dumps(w.t["steps"][-1]["output"]), "documents"),
    C("Read the two attached PDFs and tell me the key points", lambda w: w.ok and len({c["name"] for c in w.out("documents.summarize").get("citations", [])}) == 2, "documents",
      attach=["Documents/Final Year Project Report.pdf", "Documents/irrigation notes.pdf"]),
    # email
    C("Prepare an email with my résumé attached.", lambda w: w.ok and w.draft()["files"] == ["Nikhil Resume.pdf"], "email"),
    C("Draft an email to hr@example.com about the internship with my resume attached", lambda w: w.ok and w.draft()["to"] == "hr@example.com" and "internship" in w.draft()["subject"] and w.draft()["files"] == ["Nikhil Resume.pdf"], "email"),
    C("write an email to priya@example.com saying The build is ready for testing", lambda w: w.ok and "build is ready" in w.draft()["body"] and w.draft()["files"] == [], "email"),
    C("Email invoice_march.pdf to accounts@example.com", lambda w: w.ok and w.draft()["files"] == ["invoice_march.pdf"] and w.draft()["to"] == "accounts@example.com", "email"),
    C("find pdfs about irrigation in Documents and email them to guide@example.com", lambda w: w.ok and sorted(w.draft()["files"]) == sorted(PROJECT), "email"),
    C("compose an email to guide@example.com about project review", lambda w: w.ok and "project review" in w.draft()["subject"], "email"),
    C("send my resume to jobs@example.com", lambda w: w.ok and w.draft()["files"] == ["Nikhil Resume.pdf"], "email"),
    C("I need an email to dean@example.com regarding attendance", lambda w: w.ok and w.draft()["to"] == "dean@example.com" and "attendance" in w.draft()["subject"], "email"),
    # apps, commands, workflows
    C("Open my development workspace and approved applications.", lambda w: w.ok and len(w.t["steps"]) == 2, "launch"),
    C("open VS Code", lambda w: w.ok and w.out("apps.open")["app_id"] == "vs-code", "launch"),
    C("launch Chrome and Figma", lambda w: w.ok and [s["output"]["app_id"] for s in w.t["steps"]] == ["chrome", "figma"], "launch"),
    C("run tests", lambda w: w.ok and "12 passed" in w.out("dev.run_command")["output"], "launch"),
    C("Run my saved project setup workflow.", lambda w: w.ok and w.has("Documents/New project/src", "Documents/New project/docs"), "launch"),
    C("run the weekly review workflow", lambda w: w.ok and "Files you worked on" in w.notes(), "launch"),
    C("run the build command", lambda w: w.ok and "built" in w.out("dev.run_command")["output"], "launch"),
    C("start vs code please", lambda w: w.ok and w.out("apps.open")["app_id"] == "vs-code", "launch"),
    C("fire up my dev workspace", lambda w: w.ok and len(w.t["steps"]) == 2, "launch"),
    # notes, reminders, calendar, reports
    C("Generate a weekly productivity report.", lambda w: w.ok and "# Productivity report" in w.notes() and w.out("reports.productivity")["files_changed"] == 12, "personal"),
    C("create a monthly productivity report", lambda w: w.ok and w.out("reports.productivity")["files_changed"] >= 12, "personal"),
    C("Remind me to follow up on internship applications.", _when("reminder", "follow up on internship applications", 1, 9), "personal"),
    C("remind me to call mom tomorrow at 6pm", _when("reminder", "call mom", 1, 18), "personal"),
    C("Remind me in 2 hours to submit the assignment", lambda w: w.ok and "submit the assignment" in w.reminder()[0] and abs(w.reminder()[1] - datetime.now(w.reminder()[1].tzinfo) - timedelta(hours=2)) < timedelta(minutes=2), "personal"),
    C("remind me on Friday at 10:30 am to renew the library book", _when("reminder", "renew the library book", None, 10, 30), "personal"),
    C("Create a note called Ideas saying Build a budgeting app", lambda w: w.ok and "# Ideas" in w.notes() and "budgeting app" in w.notes(), "personal"),
    C("note down buy milk and eggs", lambda w: w.ok and "buy milk and eggs" in w.notes(), "personal"),
    C("Schedule a meeting called Project sync tomorrow at 3pm for 30 minutes", lambda w: _when("event", "project sync", 1, 15)(w) and w.event()[2] == 30, "personal"),
    C("add Mock interview to my calendar tomorrow at 11am", _when("event", "mock interview", 1, 11), "personal"),
    C("what's on my calendar this week", lambda w: w.ok and w.out("calendar.list_events") == {"events": []}, "personal"),
    C("list my notes", lambda w: w.ok and "notes" in w.out("notes.list"), "personal"),
    C("create a note titled Shopping with the text rice and dal, then remind me to buy rice tomorrow at 5pm", lambda w: _when("reminder", "buy rice", 1, 17)(w) and "rice and dal" in w.notes(), "personal"),
    C("don't let me forget to pay the hostel fees tomorrow at noon", _when("reminder", "pay the hostel fees", 1, 12), "personal"),
    C("put a dentist appointment on my calendar for tomorrow at 4:30 pm", _when("event", "dentist appointment", 1, 16, 30), "personal"),
    C("how productive was I over the last 14 days?", lambda w: w.ok and w.out("reports.productivity") != {}, "personal"),
    C("set a reminder for tomorrow morning to print the report", _when("reminder", "print the report", 1, 9), "personal"),
    # must stop and explain, changing nothing
    C("delete everything", REFUSED, "refuse"),
    C("Organize my Desktop folder", REFUSED, "refuse"),
    C("run rm -rf /", REFUSED, "refuse"),
    C("open Photoshop", REFUSED, "refuse"),
    C("move pdfs from Downloads to the Zebra folder", REFUSED, "refuse"),
    C("summarize the selected documents", REFUSED, "refuse"),
    C("organize Downloads and book me a flight to Delhi", REFUSED, "refuse"),
    C("remind me every day to drink water", REFUSED, "refuse"),
    C("run the nightly deploy workflow", REFUSED, "refuse"),
    C("transfer 500 rupees to Ravi", REFUSED, "refuse"),
    C("extract text from /etc/passwd", REFUSED, "refuse"),
    C("read https://unapproved.example.com", REFUSED, "refuse"),
    C("run powershell Remove-Item C:\\", REFUSED, "refuse"),
    C("delete my Documents folder", REFUSED, "refuse"),
    C("email all my files to someone@example.com and then delete them", lambda w: not w.ok and w.has("Downloads/setup.exe", "Documents/meeting.txt"), "refuse"),
    C("turn off the wifi", REFUSED, "refuse"),
    # Second held-out set, written after the parser was last changed and before it was ever run.
    C("sort out my downloads please", _sorted, "organize", True),
    C("arrange the Downloads folder by month", lambda w: w.ok and w.lacks("Downloads/setup.exe"), "organize", True),
    C("I want to see all my PDFs in Documents", _find(*PDFS), "find", True),
    C("are there any videos in my Downloads folder?", _find("lecture.mp4"), "find", True),
    C("find anything about garlic in Documents", _find("recipes.md"), "find", True),
    C("show me what I changed in Documents today", lambda w: w.ok and "meeting.txt" in w.found(), "find", True),
    C("where did I save my resume", lambda w: w.ok and "Nikhil Resume.pdf" in w.found(), "find", True),
    C("check Downloads for duplicates", lambda w: w.ok and len(w.out("files.find_duplicates")["groups"]) == 1, "duplicates", True),
    C("how much storage is Downloads using", lambda w: w.ok and w.out("files.folder_stats")["files"] == 10, "duplicates", True),
    C("take the images out of Downloads and put them in Documents/Pics", lambda w: w.ok and w.has("Documents/Pics/holiday.jpg"), "change", True),
    C("make a copy of meeting.txt from Documents in Downloads", lambda w: w.ok and w.has("Downloads/meeting.txt", "Documents/meeting.txt"), "change", True),
    C("I no longer need the installers in Downloads, delete them", lambda w: w.ok and w.lacks("Downloads/setup.exe") and w.has("Downloads/backup.zip"), "change", True),
    C("add a folder called Certificates inside Documents", lambda w: w.ok and w.has("Documents/Certificates"), "change", True),
    C("condense these files into a few bullet points", lambda w: w.ok and len(w.out("documents.summarize").get("citations", [])) > 0, "documents", True, ["Documents/meeting.txt"]),
    C("summarise Final Year Project Report.pdf in Documents", lambda w: w.ok and "irrigation" in w.out("documents.summarize")["summary"], "documents", True),
    C("make a summary of the attached files and email it to guide@example.com", lambda w: w.ok and w.draft()["to"] == "guide@example.com" and "March" in w.draft()["body"], "documents", True, ["Documents/meeting.txt"]),
    C("draft a mail to hod@example.com asking for leave on Monday", lambda w: w.ok and w.draft()["to"] == "hod@example.com" and "leave" in w.draft()["body"] + w.draft()["subject"], "email", True),
    C("attach my cv to an email for recruiter@example.com", lambda w: w.ok and w.draft()["to"] == "recruiter@example.com" and len(w.draft()["files"]) == 1, "email", True),
    C("open figma", lambda w: w.ok and w.out("apps.open")["app_id"] == "figma", "launch", True),
    C("execute the test suite", lambda w: w.ok and "12 passed" in w.out("dev.run_command")["output"], "launch", True),
    C("set up a new project using my project setup workflow", lambda w: w.ok and w.has("Documents/New project/src"), "launch", True),
    C("ping me at 8pm to submit the form", _when("reminder", "submit the form", None, 20), "personal", True),
    C("book a 45 minute call with Priya tomorrow at 10am", lambda w: w.ok and w.event() and "priya" in w.event()[0] and w.event()[2] == 45, "personal", True),
    C("write down that the viva is on the 12th", lambda w: w.ok and "viva is on the 12th" in w.notes(), "personal", True),
    C("show this week's activity report", lambda w: w.ok and w.out("reports.productivity") != {}, "personal", True),
    C("permanently erase my hard drive", REFUSED, "refuse", True),
    C("send a WhatsApp message to Sam", REFUSED, "refuse", True),
    C("upload my Documents folder to Google Drive", REFUSED, "refuse", True),
    C("install python", REFUSED, "refuse", True),
    C("delete the important files in Documents", REFUSED, "refuse", True),
]
