"""Starter workflows shown on the Templates screen."""

from __future__ import annotations


def _n(id_, tool, title, x, y, /, **args):
    return {"id": id_, "kind": "action", "tool": tool, "title": title, "args": args, "position": {"x": x, "y": y}}


def _t(x=0, y=120):
    return {"id": "start", "kind": "trigger", "title": "When run", "position": {"x": x, "y": y}}


def _e(a, b, branch=None):
    return {"source": a, "target": b, "branch": branch}


def _v(name, label, default):
    return {"name": name, "label": label, "default": default}


TEMPLATES: list[dict] = [
    {"id": "tidy-downloads", "name": "Tidy Downloads", "category": "Files",
     "description": "Sort loose files into folders by type, then save a note of what moved.",
     "graph": {"variables": [_v("folder", "Folder to tidy", "Downloads")],
               "nodes": [_t(), _n("tidy", "files.organize", "Sort by type", 260, 120, folder="{{vars.folder}}", by="type"),
                         _n("note", "notes.create", "Save a note", 540, 120, title="Tidied {{vars.folder}}", content="Files moved: {{tidy.changed}}")],
               "edges": [_e("start", "tidy"), _e("tidy", "note")]}},
    {"id": "clear-duplicates", "name": "Clear duplicate files", "category": "Files",
     "description": "Find identical files and, after you approve the list, move the extra copies to recovery.",
     "graph": {"variables": [_v("folder", "Folder to check", "Downloads")],
               "nodes": [_t(), _n("dupes", "files.find_duplicates", "Find duplicates", 250, 120, folder="{{vars.folder}}"),
                         _n("any", "control.condition", "Any found?", 500, 120, left="{{dupes.paths}}", operator="is_not_empty"),
                         _n("trash", "files.trash", "Remove extra copies", 760, 40, paths="{{dupes.paths}}"),
                         _n("clean", "notes.create", "Note: nothing to do", 760, 210, title="No duplicates found", content="{{vars.folder}} has no duplicate files.")],
               "edges": [_e("start", "dupes"), _e("dupes", "any"), _e("any", "trash", True), _e("any", "clean", False)]}},
    {"id": "weekly-review", "name": "Weekly review", "category": "Reports",
     "description": "Build a productivity report from this computer's records and save it as a note.",
     "graph": {"variables": [_v("days", "Days to cover", 7)],
               "nodes": [_t(), _n("report", "reports.productivity", "Build the report", 260, 120, days="{{vars.days}}"),
                         _n("note", "notes.create", "Save it", 540, 120, title="{{report.title}}", content="{{report.markdown}}")],
               "edges": [_e("start", "report"), _e("report", "note")]}},
    {"id": "research-digest", "name": "Research digest", "category": "Documents",
     "description": "Find recent PDFs on a topic, summarize them with page references and save the digest.",
     "graph": {"variables": [_v("folder", "Folder", "Documents"), _v("topic", "Topic", "final year project")],
               "nodes": [_t(), _n("find", "files.search", "Find PDFs", 240, 120, folder="{{vars.folder}}", query="{{vars.topic}}", extensions=["pdf"], content=True, limit=5),
                         _n("found", "control.condition", "Found any?", 480, 120, left="{{find.count}}", operator="greater_than", right=0),
                         _n("summary", "documents.summarize", "Summarize", 730, 40, paths="{{find.paths}}", focus="{{vars.topic}}"),
                         _n("note", "notes.create", "Save the digest", 980, 40, title="Digest: {{vars.topic}}", content="{{summary.summary}}"),
                         _n("none", "notes.create", "Note: nothing found", 730, 210, title="No documents on {{vars.topic}}", content="No PDFs matched in {{vars.folder}}.")],
               "edges": [_e("start", "find"), _e("find", "found"), _e("found", "summary", True), _e("summary", "note"), _e("found", "none", False)]}},
    {"id": "project-setup", "name": "Project setup", "category": "Development",
     "description": "Create a folder structure for a new project, with a planning note.",
     "graph": {"variables": [_v("name", "Project name", "New project"), _v("location", "Where", "Documents")],
               "nodes": [_t(), _n("docs", "files.create_folder", "Docs folder", 260, 20, path="{{vars.location}}/{{vars.name}}/docs"),
                         _n("source", "files.create_folder", "Source folder", 260, 130, path="{{vars.location}}/{{vars.name}}/src"),
                         _n("assets", "files.create_folder", "Assets folder", 260, 240, path="{{vars.location}}/{{vars.name}}/assets"),
                         _n("note", "notes.create", "Planning note", 560, 130, title="{{vars.name}} plan", content="## Goal\n\n## Milestones\n\n## Open questions")],
               "edges": [_e("start", "docs"), _e("start", "source"), _e("start", "assets"), _e("docs", "note"), _e("source", "note"), _e("assets", "note")]}},
    {"id": "application-pack", "name": "Internship application", "category": "Email",
     "description": "Find your newest résumé and draft an email with it attached.",
     "graph": {"variables": [_v("company", "Company", "Example Ltd"), _v("email", "Recruiter's email", "jobs@example.com"), _v("folder", "Résumé folder", "Documents")],
               "nodes": [_t(), _n("resume", "files.search", "Find résumé", 240, 120, folder="{{vars.folder}}", query="resume", extensions=["pdf", "docx"], sort="newest", limit=1),
                         _n("check", "control.approval", "Right résumé?", 490, 120, message="Attach {{resume.paths}} to the email to {{vars.company}}?"),
                         _n("draft", "email.draft", "Draft email", 740, 120, to=["{{vars.email}}"], subject="Internship application: {{vars.company}}",
                            body="Hello,\n\nPlease find my résumé attached for an internship at {{vars.company}}.\n\nThank you for your time.", attachments="{{resume.paths}}")],
               "edges": [_e("start", "resume"), _e("resume", "check"), _e("check", "draft")]}},
]
