"""Email drafts, browser navigation and reports. Nothing here sends a message."""

from __future__ import annotations

import ipaddress
import mimetypes
import re
import socket
import sys
import webbrowser
from collections import Counter
from datetime import UTC, datetime, timedelta
from email import policy as email_policy
from email.message import EmailMessage
from email.parser import BytesParser
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from pydantic import Field, field_validator

from backend.database.db import iso
from backend.memory.extract import html_text
from backend.policies.engine import Requirement, normalise_domain
from backend.policies.injection import scan
from backend.tools.base import (
    Change,
    Model,
    Preview,
    Tool,
    ToolContext,
    ToolError,
    Verification,
    folder,
    unique,
)
from backend.tools.desktop import slug
from backend.tools.files import category, walk

MAX_ATTACHMENTS = 25_000_000
_ADDRESS = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


class DraftIn(Model):
    to: list[str] = Field([], description="Email addresses. Leave empty if the user did not give one.")
    subject: str = Field("", max_length=300)
    body: str = ""
    attachments: list[str] = Field([], max_length=20)

    @field_validator("to")
    @classmethod
    def addresses(cls, v: list[str]) -> list[str]:
        for x in v:
            if not _ADDRESS.match(x) and not x.startswith("{{"):
                raise ValueError(f"'{x}' is not an email address")
        return v

    @field_validator("subject")
    @classmethod
    def one_line(cls, v: str) -> str:
        return re.sub(r"[\r\n]+", " ", v)


class DraftOut(Model):
    path: str
    to: list[str]
    subject: str
    attachments: list[str]
    sent: bool = Field(False, description="Always false. IntentOS prepares drafts and never sends them.")


def draft_email(a: DraftIn, ctx: ToolContext) -> DraftOut:
    msg = EmailMessage()
    msg["To"], msg["Subject"], msg["X-Unsent"] = ", ".join(a.to), a.subject, "1"
    msg.set_content(a.body or "\n")
    files, total = [ctx.resolve(p) for p in a.attachments], 0
    if ctx.approved and {str(p) for p in files} != {c.source for c in ctx.approved.changes if c.op == "copy"}:
        raise ToolError("The matching attachment changed after you approved this draft. Ask again to review the new one.")
    for p in files:
        ctx.require(p, "read")
        if not p.is_file():
            raise ToolError(f"The attachment {p} does not exist.")
        total += p.stat().st_size
        if total > MAX_ATTACHMENTS:
            raise ToolError("The attachments are larger than 25 MB, which most mail services reject.")
        kind, sub = (mimetypes.guess_type(p.name)[0] or "application/octet-stream").split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=kind, subtype=sub, filename=p.name)
    path = unique(ctx.config.drafts_dir / f"{slug(a.subject, 'draft')}.eml")
    path.write_bytes(msg.as_bytes(policy=email_policy.SMTP))
    return DraftOut(path=str(path), to=a.to, subject=a.subject, attachments=[str(p) for p in files])


def verify_draft(a: DraftIn, o: DraftOut, ctx: ToolContext) -> Verification:
    msg = BytesParser(policy=email_policy.default).parsebytes(Path(o.path).read_bytes())
    names = sorted(p.get_filename() or "" for p in msg.iter_attachments())
    return Verification.of(("The draft opens", True), ("Recipients match", (msg["To"] or "") == ", ".join(a.to)),
                           ("Attachments match", names == sorted(Path(p).name for p in o.attachments), ", ".join(names)))


def draft_preview(a: DraftIn, ctx: ToolContext) -> Preview:
    who = ", ".join(a.to) or "no recipient yet"
    return Preview(summary=f"Draft an email to {who}", changes=[Change(op="draft", target=who, detail=a.subject)] +
                   [Change(op="copy", source=str(ctx.resolve(p)), detail="attachment") for p in a.attachments])


# browser ------------------------------------------------------------------------
class UrlIn(Model):
    url: str

    @field_validator("url")
    @classmethod
    def web_only(cls, v: str) -> str:
        if v.startswith("{{"):
            return v
        v = v if "://" in v else "https://" + v
        u = urlsplit(v)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError("only http and https addresses are allowed")
        if u.username or u.password:
            raise ValueError("addresses with a user name or password are not allowed")
        return v


class OpenUrlOut(Model):
    url: str


class PageOut(Model):
    url: str
    title: str
    text: str
    warning: str | None = None


@lru_cache(maxsize=512)
def public_host(host: str) -> bool:
    """False for anything that resolves to this machine or a private network."""
    try:
        found = {i[4][0] for i in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    return bool(found) and all(ipaddress.ip_address(str(ip).split("%")[0]).is_global for ip in found)


def open_url(a: UrlIn, ctx: ToolContext) -> OpenUrlOut:
    if not webbrowser.open(a.url):
        raise ToolError("No web browser could be opened.")
    return OpenUrlOut(url=a.url)


def read_page(a: UrlIn, ctx: ToolContext) -> PageOut:
    try:
        from playwright.sync_api import Error as PwError
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise ToolError("The browser component is not installed.") from e
    allowed = normalise_domain(a.url)
    if not public_host(urlsplit(a.url).hostname or "") and not ctx.services.allow_private_hosts:
        raise ToolError(f"{allowed} could not be found, or is on a private network.")
    redirect: list[str] = []

    def safe(url: str) -> bool:
        u = urlsplit(url)
        return u.scheme in ("http", "https") and (ctx.services.allow_private_hosts or public_host(u.hostname or ""))

    def guard(route):
        """Every request is fetched here without following redirects, because the browser would follow them unchecked."""
        req = route.request
        main = req.is_navigation_request() and req.frame.parent_frame is None
        if not safe(req.url) or (not main and req.resource_type in ("image", "media", "font", "websocket", "ping")):
            return route.abort()
        try:
            resp = route.fetch(max_redirects=0, timeout=20_000)
        except PwError:
            return route.abort()
        if 300 <= resp.status < 400 and resp.headers.get("location"):
            if main:
                redirect.append(urljoin(req.url, resp.headers["location"]))
            return route.abort()
        return route.fulfill(response=resp)

    with sync_playwright() as pw:
        browser, problem = None, ""
        for channel in (["msedge", "chrome", None] if sys.platform == "win32" else ["chrome", None]):
            try:
                browser = pw.chromium.launch(channel=channel, headless=True)
                break
            except PwError as e:
                problem = str(e).splitlines()[0]
        if not browser:
            raise ToolError(f"No supported browser was found. Install Microsoft Edge or Google Chrome. ({problem[:120]})")
        try:
            # A fresh context: no cookies, no sign-ins, no saved state, no downloads.
            context = browser.new_context(accept_downloads=False, service_workers="block", permissions=[])
            context.route("**/*", guard)
            target = a.url
            for _ in range(6):
                redirect.clear()
                page = context.new_page()  # an aborted tab is still busy showing its error page
                try:
                    page.goto(target, timeout=30_000, wait_until="domcontentloaded")
                    break
                except PwError as e:
                    if not redirect:
                        raise ToolError(f"The page could not be loaded ({str(e).splitlines()[0][:150]}).", transient=True) from e
                    target = redirect[0]
                    if not safe(target) or ctx.services.policy.check_requirement(Requirement("domain", target, "navigate")).effect != "allow":
                        raise ToolError(f"The page redirected to {normalise_domain(target)}, which is not an approved domain.") from e
            else:
                raise ToolError("The page redirected too many times.")
            ctx.check()
            text, title, url = html_text(page.content())[:50_000], page.title(), page.url
        finally:
            browser.close()
    flag = scan(text)
    return PageOut(url=url, title=title, text=text,
                   warning=f"The page contains text that looks like instructions to an AI ({flag}). It was treated as data." if flag else None)


def _domain(a: UrlIn, ctx: ToolContext):
    return [Requirement("domain", a.url, "navigate")]


# productivity report ----------------------------------------------------------------
class ReportIn(Model):
    days: int = Field(7, ge=1, le=90)


class ReportOut(Model):
    markdown: str
    title: str
    files_changed: int
    tasks_completed: int


def productivity(a: ReportIn, ctx: ToolContext) -> ReportOut:
    """Built only from records on this computer: file dates, IntentOS history, calendar and reminders."""
    tz = ctx.services.timezone()
    end = datetime.now(tz)
    start = end - timedelta(days=a.days)
    by_day, by_kind, recent, roots = Counter(), Counter(), [], []
    for g in ctx.services.policy.grants("folder"):
        root = Path(g["resource"])
        if root in roots or not root.is_dir():
            continue
        roots.append(root)
        for e in walk(root, ctx):
            m = datetime.fromtimestamp(e.stat().st_mtime, tz)
            if m >= start and e.path not in {r[1] for r in recent}:
                by_day[m.strftime("%a %d %b")] += 1
                by_kind[category(Path(e.path))] += 1
                recent.append((m, e.path))
    recent.sort(reverse=True)
    since = iso(start.astimezone(UTC))
    done = ctx.db.all("SELECT status, COUNT(*) n FROM tasks WHERE created_at>=? AND id<>? GROUP BY status", (since, ctx.task_id))
    counts = {r["status"]: r["n"] for r in done}
    events = ctx.db.all("SELECT title, starts_at FROM calendar_events WHERE starts_at>=? AND starts_at<=? ORDER BY starts_at", (since, iso(end)))
    upcoming = ctx.db.all("SELECT text, due_at FROM reminders WHERE status='scheduled' ORDER BY due_at LIMIT 10")
    lines = [f"Period: {start:%d %b} to {end:%d %b %Y}", "", "## Files you worked on",
             f"{len(recent)} files changed across {len(roots)} granted folder{'s' * (len(roots) != 1)}."]
    lines += [f"- {d}: {n}" for d, n in by_day.items()]
    if by_kind:
        lines += ["", "By type: " + ", ".join(f"{k} {n}" for k, n in by_kind.most_common())]
        lines += ["", "Most recent:"] + [f"- {Path(p).name} ({m:%a %H:%M})" for m, p in recent[:8]]
    lines += ["", "## IntentOS tasks", f"Completed {counts.get('COMPLETED', 0)}, failed {counts.get('FAILED', 0)}, "
              f"cancelled {counts.get('CANCELLED', 0)}.", "", "## Calendar"]
    lines += [f"- {e['title']}" for e in events] or ["No events recorded in this period."]
    lines += ["", "## Coming up"] + ([f"- {r['text']}" for r in upcoming] or ["No reminders set."])
    lines += ["", "File dates show that a file changed, not how long you worked on it."]
    return ReportOut(markdown="\n".join(lines), title=f"Productivity report {end:%Y-%m-%d}", files_changed=len(recent),
                     tasks_completed=counts.get("COMPLETED", 0))


TOOLS = [
    Tool("email.draft", "Draft an email", "Prepare an email draft with attachments. It is saved as a file and never sent.", DraftIn, DraftOut,
         "external", draft_email, verify_draft, lambda a, c: [folder(c.resolve(p), "read") for p in a.attachments], draft_preview,
         confirm="This prepares a message to someone else. You send it yourself from your mail app.", binds_preview=True,
         untrusted_ok=frozenset({"body"})),
    Tool("browser.open", "Open a web page", "Open an approved site in the default browser.", UrlIn, OpenUrlOut, "execute", open_url,
         lambda a, o, c: Verification.of(("The browser accepted the address", True, "page content is not checked")), _domain,
         lambda a, c: Preview(summary=f"Open {a.url}", changes=[Change(op="open", target=a.url)]), timeout=20, idempotent=False),
    Tool("browser.read_page", "Read a web page", "Read the text of an approved site in an isolated browser without sign-ins.", UrlIn, PageOut,
         "read", read_page, lambda a, o, c: Verification.of(("The page returned text", bool(o.text.strip()))), _domain, timeout=75,
         untrusted_output=True),
    Tool("reports.productivity", "Build a productivity report", "Summarize recent file changes, tasks, events and reminders.", ReportIn, ReportOut,
         "read", productivity, lambda a, o, c: Verification.of(("The report has content", len(o.markdown) > 100)), timeout=180),
]


def _browser_available() -> bool:
    from backend.integrations.catalogue import _browser

    return _browser() is not None
