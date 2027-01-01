"""Offline understanding of common requests.

The rules cover a whole instruction or refuse it. If any part is not understood the result is
None (so a language model may try) or a Clarify error, and never a partial plan.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from backend.agents.when import NUMBERS, find_time, number
from backend.execution.plan import Plan, Step
from backend.policies.engine import normalise_domain
from backend.tools.files import CATEGORIES, fold

if TYPE_CHECKING:
    from backend.services import Services


class Clarify(ValueError):
    """Understood, but something only the user knows is missing."""


_KINDS: dict[str, dict] = {
    r"pdfs?": {"extensions": ["pdf"]},
    r"(?:microsoft )?word (?:documents?|files?|docs?)": {"extensions": ["doc", "docx"]},
    r"(?:excel (?:files?|sheets?)|spreadsheets?)": {"category": "Spreadsheets"},
    r"(?:power ?points?|presentations?|slides|slide decks?)": {"category": "Presentations"},
    r"(?:images?|photos?|pictures?|screenshots)": {"category": "Images"},
    r"(?:videos?|movies?)": {"category": "Videos"},
    r"(?:audio|music|songs?)": {"category": "Audio"},
    r"(?:zip files?|archives?|zips?)": {"category": "Archives"},
    r"installers?": {"category": "Installers"},
    r"(?:text|markdown|csv|python|json|html|docx|xlsx|pptx|txt|png|jpe?g|mp[34]|exe|log|tmp)": {},
}
_LANG = {"text": "txt", "markdown": "md", "python": "py", "jpeg": "jpg"}
_VERB = (r"(?:find|search|locate|summari[sz]e|move|copy|email|save|zip|compress|archive|delete|remove|trash|open|create|make|draft|"
         r"prepare|remind|organi[sz]e|sort|tidy|index|rename|run|read|show|list|write|generate|add)")
_ASK = re.compile(r"^(?:hey |hi |ok(?:ay)? )?(?:intentos[, ]+)?(?:please |can you |could you |would you |i want (?:you )?to |i'd like (?:you )?to |i need (?:you )?to |"
                  r"help me (?:to )?|let's |just )*", re.I)


# Everyday phrasings rewritten to the wording the rules use. Each replaces the start of a clause.
_REWRITE = [(re.compile(rx, re.I), to) for rx, to in [
    (r"^(?:don't|do not) let me forget (?:to|about) ", "remind me to "),
    (r"^i(?:'ll)? (?:need|want|have) to remember to ", "remind me to "),
    (r"^(?:put|sort|arrange|file) (?:everything|all (?:the )?files|all (?:the )?stuff) (?:in|from) (.+?) (?:into|in) (?:separate )?folders(?: (?:by|based on|depending on|according to) (?:what )?(?:kind|type)?.*)?$", r"organize \1"),
    (r"^i(?:'d| would)? (?:need|want|like) (?=(?:an? |the |my )?(?:e-?mail|note|summary|report|weekly|monthly|folder|reminder))", "create "),
    (r"^(?:bring|pull|dig) up ", "find "), (r"^(?:display|give me|fetch me|get me) (?=(?:all|every|the|my|any)\b(?!.*\bsummary\b))", "find "),
    (r"^(?:fire up|boot up|start up) ", "open "),
    (r"^(?:shift|transfer|relocate|put) (?=.+\b(?:files?|pdfs?|images?|photos?|pictures?|videos?|documents?|installers?|spreadsheets?|zips?)\b.* (?:over )?(?:to|into|in) )", "move "),
    (r"^(?:do i have|are there|have i got) (?:any )?(?=duplicate)", "find "),
    (r"^(?:do i have|have i got) (?:any )?", "find "),
    (r"^(?:which|what) (.+?) (?:do i have|have i got|are there)\b", r"find \1"),
    (r"^what(?:'s| is) in (?=\S+\.\w{2,4}\b)", "extract text from "),
    (r"^what does (\S.*\.\w{2,4}(?: in .+?)?) say$", r"extract text from \1"),
    (r"^(?:read|go through|look at|review) (.+?) and (?:tell|give) me (?:the )?(?:key points|main points|highlights|gist|summary)$", r"summarize \1"),
    (r"^(?:tell me|give me|what are) (?:the )?(?:key points|main points|highlights|gist) (?:of|from|in) ", "summarize "),
    (r"^how productive (?:was|have) i (?:been )?(?:over|in|during|for)?", "create a productivity report for"),
    (r"^(?:wipe|erase|throw away|bin|discard) ", "delete "),
]]


def normalise(text: str) -> str:
    text = _ASK.sub("", re.sub(r"\s+", " ", text.replace("’", "'")).strip()).strip().rstrip(".?!").strip()
    text = re.sub(r",? (?:please|thanks|thank you|for me|right now|now)$", "", text, flags=re.I)
    for rx, to in _REWRITE:
        if rx.search(text):
            return rx.sub(to, text, count=1)
    return text


class Builder:
    def __init__(self, s: Services, attachments: list[str]):
        self.s, self.attachments = s, attachments
        self.steps: list[Step] = []
        self.assumptions: list[str] = []
        self.files: str | None = None  # reference to the files "them" points at
        self.text: str | None = None  # reference to the text "it" points at
        self.topic = ""
        self.bounded = True  # False while "them" means files from every granted folder

    def add(self, tool: str, title: str, /, **args: Any) -> str:
        sid = f"s{len(self.steps) + 1}"
        self.steps.append(Step(id=sid, tool=tool, title=title[:200], args={k: v for k, v in args.items() if v is not None}))
        return sid

    def snapshot(self):
        return len(self.steps), len(self.assumptions), self.files, self.text, self.topic, self.bounded

    def rollback(self, snap) -> None:
        del self.steps[snap[0]:]
        del self.assumptions[snap[1]:]
        self.files, self.text, self.topic, self.bounded = snap[2:]

    # folders --------------------------------------------------------------
    def folder(self, text: str) -> str | None:
        t = text.strip().strip("\"'“”").rstrip(".")
        t = re.sub(r"^(?:my|the|our)\s+", "", t, flags=re.I)
        t = re.sub(r"\s+(?:folder|directory)$", "", t, flags=re.I)
        if not t:
            return None
        if Path(t).is_absolute() or t.startswith("~") or re.match(r"^[A-Za-z]:[\\/]", t):
            return t
        head, _, rest = t.replace("\\", "/").partition("/")
        known = self.s.config.known_folders()
        for name in known:
            if head.lower() in (name, name.rstrip("s")) and not (head.lower() == "document"):
                return name.capitalize() + (f"/{rest}" if rest else "")
        for g in self.s.policy.grants("folder"):
            if fold(Path(g["resource"]).name) == fold(head):
                return g["resource"] + (f"/{rest}" if rest else "")
        for base in known.values():
            if base.is_dir() and not rest and "/" not in t:
                for child in base.iterdir():
                    if child.is_dir() and fold(child.name) == fold(t):
                        return str(child)
        return None

    def need_folder(self, text: str) -> str:
        if found := self.folder(text):
            return found
        raise Clarify(f"I don't know a folder called “{text.strip()}”. Use its full path, or grant access to it in Permissions.")

    # describing files -------------------------------------------------------
    def describe(self, text: str) -> dict | None:
        """Turn 'PDFs about X in Downloads from last week' into search arguments."""
        t, a = " " + text.strip().rstrip(".?!") + " ", {}
        t, n = re.subn(r"\b(?:that )?(?:i(?:'ve| have)? )?downloaded(?= $)|\bdownloaded (?=\w)", "", t, flags=re.I)
        if n and not re.search(r"\bdownloads\b", t, re.I):
            t = f"{t.rstrip()} in Downloads "

        def take(rx: str) -> re.Match | None:
            nonlocal t
            if m := re.search(rx, t, re.I):
                t = t[: m.start()] + " " + t[m.end():]
            return m

        if m := take(rf"\b(?:that (?:were|i) )?(?:modified|changed|created|edited|added|downloaded|from|in|within|over)?(?: (?:in|within|over|from|during))?(?: the)? (?:last|past) (?:{_num()} )?(day|week|month|year)s?\b"):
            a["modified_within_days"] = (number(m[1]) if m[1] else 1) * {"day": 1, "week": 7, "month": 30, "year": 365}[m[2].lower()]
        elif m := take(r"\b(?:modified|changed|created|edited|from) (today|this week|this month)\b"):
            a["modified_within_days"] = {"today": 1, "this week": 7, "this month": 30}[m[1].lower()]
        if m := take(rf"\b(?:that (?:are|were) )?(?:older than|(?:not|never) (?:modified|changed|opened|used|touched) (?:in|for)(?: the last)?|untouched for) {_num()} (day|week|month|year)s?\b"):
            a["older_than_days"] = number(m[1]) * {"day": 1, "week": 7, "month": 30, "year": 365}[m[2].lower()]
        if m := take(r"\b(?:that are |which are )?(?:larger|bigger|greater|over|more) (?:than )?(\d+(?:\.\d+)?) ?(kb|mb|gb)\b"):
            a["min_size_mb"] = float(m[1]) * {"kb": 0.001, "mb": 1, "gb": 1000}[m[2].lower()]
        for m in reversed(list(re.finditer(r"\b(?:in|from|inside|within|on|under) (?=(.+?) $)", t, re.I))):
            if place := self.folder(m[1]):
                a["folder"] = place
                t = t[: m.start()] + " "
                break
        # A folder can also come before the topic: "PDFs in Downloads about X".
        if "folder" not in a and (m := re.search(r"\b(?:in|from|inside) (.+?) (?=(?:related|about|containing|mentioning|named|called|matching|with)\b)", t, re.I)):
            if place := self.folder(m[1]):
                a["folder"] = place
                t = t[: m.start()] + t[m.end():]
        if m := take(r"\b(?:that (?:are|is) |which (?:are|is) )?(related to|about|regarding|on the topic of|containing|that contain|that mentions?|mentioning|with the words?) (.+?) $"):
            a["query"], a["content"] = _clean(m[2]), True
        elif m := take(r"\b(?:that (?:are|is) )?(?:named|called|matching|with the name|with) (.+?)(?: in (?:the|their) names?)? $"):
            a["query"] = _clean(m[1])
        if m := take(r"(?:^|\s)\*?\.([A-Za-z0-9]{1,6})(?: files?)?\b"):
            a["extensions"] = [m[1].lower()]
        for rx, spec in _KINDS.items():
            if m := take(rf"\b({rx})(?: files?| documents?)?\b"):
                word = m[1].lower()
                a |= spec or {"extensions": [_LANG.get(word, word)]}
                break
        if take(r"\b(?:largest|biggest)\b"):
            a["sort"], a["limit"] = "largest", 20
        elif take(r"\b(?:latest|newest|most recent|recent)\b"):
            a["sort"] = "newest"
        if m := take(rf"^\s*(?:top |first )?{_num()}\b(?=\s|$)"):
            a["limit"] = max(1, number(m[1]))
        if re.search(r"\b(?:old|outdated|unused|useless|unnecessary|unwanted|big|huge|important)\b", t, re.I):
            raise Clarify("Say exactly which files you mean, for example “older than 30 days” or “larger than 100 MB”.")
        left = re.sub(r"\b(?:all|any|anything|something|every|each|of|the|my|our|some|files?|documents?|docs?|items?|things?|stuff|that|are|is|which)\b", " ", t, flags=re.I)
        left = _clean(left)
        if left:
            if len(left.split()) > 5 or re.search(rf"\b(?:{_VERB}|to|and|then|if|when|unless)\b", left, re.I):
                return None
            a["query"] = f"{left} {a['query']}" if a.get("query") else left
        return a

    def select(self, text: str, folder_required: bool = False) -> str | None:
        """Add a search step for described files, or reuse 'them' / attachments. Returns a reference."""
        if re.fullmatch(rf"(?:them(?: all)?|these(?: files| documents)?|those(?: files)?|it|the (?:results|files|documents)|this(?: file| document)?|(?:the |these |my |this )?(?:{_num()} )?(?:selected|attached) (?:documents?|files?|pdfs?))", text.strip(), re.I):
            if self.files and not re.search("attached|selected", text):
                if folder_required and not self.bounded:
                    raise Clarify("Which folder should that apply to? For example: “in Downloads”.")
                return self.files
            if self.attachments:
                return "@attachments"
            raise Clarify("Which files do you mean? Attach them, or describe them by name, type or folder.")
        path = text.strip().strip("\"'“”")
        if Path(path).is_absolute() and Path(path).suffix:
            self.files = None
            return "@path:" + path
        spec = self.describe(text)
        if spec is None:
            return None
        if folder_required and "folder" not in spec:
            raise Clarify("Which folder should I look in? For example: “in Downloads”.")
        if not (set(spec) - {"folder"}):
            spec["recursive"] = False
        sid = self.add("files.search", f"Find {_short(text)}", **spec)
        self.topic = spec.get("query", "")
        self.bounded = "folder" in spec
        self.files = f"{{{{{sid}.paths}}}}"
        return self.files

    def path_args(self, ref: str) -> Any:
        if ref == "@attachments":
            return list(self.attachments)
        if ref.startswith("@path:"):
            return [ref[6:]]
        return ref


def _num() -> str:
    return r"(\d+|" + "|".join(k for k in NUMBERS if k not in ("zero",)) + ")"


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip(" ,.?!\"'“”")


def _short(text: str, n: int = 80) -> str:
    text = _clean(text)
    return text if len(text) <= n else text[: n - 1] + "…"


def _quoted(text: str) -> str:
    return text.strip().strip("\"'“”").strip()


# clause handlers ---------------------------------------------------------------
# Each returns True when it understood the whole clause.
def _organize(b: Builder, m: re.Match) -> bool:
    place = b.folder(m["folder"])
    if not place:
        if m["verb"].lower() in ("organize", "organise", "tidy", "tidy up", "clean up") and len(m["folder"].split()) <= 4:
            b.need_folder(m["folder"])
        return False
    word = (m["by"] or "type").lower()
    by = "date" if word in ("date", "month") else "extension" if word == "extension" else "type"
    b.add("files.organize", f"Organize {m['folder'].strip()} by {word}", folder=place, by=by)
    return True


def _duplicates(b: Builder, m: re.Match) -> bool:
    sid = b.add("files.find_duplicates", "Find duplicate files", folder=b.need_folder(m["folder"]))
    b.files = f"{{{{{sid}.paths}}}}"
    if m["verb"].lower() in ("delete", "remove", "trash", "clean up", "clear"):
        b.add("files.trash", "Move extra copies to recovery", paths=b.files)
        b.assumptions.append("The oldest file in each group is kept.")
    return True


def _trash(b: Builder, m: re.Match) -> bool:
    ref = b.select(m["what"], folder_required=True)
    if not ref:
        return False
    b.add("files.trash", f"Remove {_short(m['what'])}", paths=b.path_args(ref))
    b.assumptions.append("Files go to IntentOS recovery and can be restored with Undo.")
    b.files = None
    return True


def _transfer(b: Builder, m: re.Match) -> bool:
    what, dest_text = m["what"], m["dest"]
    dest = b.folder(dest_text)
    if not dest:
        # "a new folder called X in Y" or "Documents/X"
        if n := re.fullmatch(r"(?:an? )?(?:new )?folder (?:called|named) (.+?)(?: (?:in|inside|under) (.+))?", dest_text.strip(), re.I):
            dest = f"{b.need_folder(n[2]) if n[2] else 'Documents'}/{_quoted(n[1])}"
        else:
            b.need_folder(dest_text)
    ref = b.select(what, folder_required=True)
    if not ref:
        return False
    verb = m["verb"].lower()
    sid = b.add(f"files.{verb}", f"{verb.capitalize()} {_short(what)} to {_short(dest_text)}", paths=b.path_args(ref), destination=dest)
    b.files = f"{{{{{sid}.paths}}}}"
    return True


def _find(b: Builder, m: re.Match) -> bool:
    what = m["what"]
    if re.search(r"\b(?:calendar|reminders?|clipboard|notes?)\b", what, re.I) and not re.search(r"\b(?:files?|pdfs?|documents?)\b", what, re.I):
        return False
    return b.select(what) is not None


def _doc_search(b: Builder, m: re.Match) -> bool:
    sid = b.add("documents.search", f"Search documents for {_short(m['q'])}", query=_clean(m["q"]))
    b.files = f"{{{{{sid}.paths}}}}"
    return True


def _summarize(b: Builder, m: re.Match) -> bool:
    what = re.sub(rf"^(?:{_num()} )?(?:of )?(?:the |these |my |this )?(?:{_num()} )?(?:selected|attached) (?:documents?|files?|pdfs?)$", "@sel", m["what"].strip(), flags=re.I)
    if u := re.fullmatch(r"(?:the (?:page|website|article) (?:at )?)?(https?://\S+|(?:[\w-]+\.)+[a-z]{2,}(?:/\S*)?)", what, re.I):
        if Path(u[1]).suffix.lower().lstrip(".") not in {e for c in CATEGORIES.values() for e in c}:
            return False
    if what == "@sel" or (re.fullmatch(r"(?:this|these|the) (?:documents?|files?|pdfs?)", what, re.I) and not b.files):
        if not b.attachments:
            raise Clarify("Attach the documents you want summarized, or name them.")
        want = re.search(rf"\b{_num()} (?:selected|attached)", m["what"], re.I)
        if want and number(want[1]) != len(b.attachments):
            b.assumptions.append(f"You mentioned {want[1]} documents and attached {len(b.attachments)}. All attached ones are used.")
        ref = "@attachments"
    else:
        found = b.select(what)
        if not found:
            return False
        ref = found
        last = b.steps[-1] if b.steps else None
        if last and last.tool == "files.search" and ref.startswith("{{") and last.id in ref:
            last.args.setdefault("limit", 1 if re.fullmatch(r"(?:my |the )?[\w\- ]+\.\w{2,4}", what, re.I) else 10)
            if not any(k in last.args for k in ("extensions", "category")):
                last.args["extensions"] = ["pdf", "docx", "pptx", "txt", "md"]
    sid = b.add("documents.summarize", "Summarize the documents", paths=b.path_args(ref), focus=b.topic or None)
    b.text = f"{{{{{sid}.summary}}}}"
    return True


def _save_note(b: Builder, m: re.Match) -> bool:
    if not b.text:
        raise Clarify("There is nothing to save yet. Say what the note should contain.")
    title = _quoted(m["title"] or "") or (f"Summary: {b.topic}" if b.topic else "Summary")
    b.add("notes.create", f"Save the note “{title}”", title=title[:120], content=b.text)
    return True


def _note(b: Builder, m: re.Match) -> bool:
    g = m.groupdict()
    body, title = _quoted(g.get("body") or ""), _quoted(g.get("title") or "")
    if not title:
        title = " ".join(body.split()[:8])
    if not title:
        raise Clarify("What should the note say?")
    b.add("notes.create", f"Create the note “{_short(title)}”", title=title[:120], content=body)
    return True


def _mkdir(b: Builder, m: re.Match) -> bool:
    name = _quoted(m["name"])
    where = b.need_folder(m["where"]) if m["where"] else None
    if not where and (Path(name).is_absolute() or "/" in name):
        path = b.need_folder(name)
    else:
        if re.search(r'[\\/:*?"<>|]', name):
            raise Clarify(f"“{name}” contains characters that are not allowed in folder names.")
        path = f"{where or 'Documents'}/{name}"
        if not where:
            b.assumptions.append("No location was given, so the folder goes in Documents.")
    b.add("files.create_folder", f"Create the folder {name}", path=path)
    return True


def _rename(b: Builder, m: re.Match) -> bool:
    old, new = _quoted(m["old"]), _quoted(m["new"])
    if Path(old).is_absolute():
        b.add("files.rename", f"Rename {Path(old).name} to {new}", path=old, new_name=new)
        return True
    if not m["where"]:
        raise Clarify(f"Which folder is {old} in?")
    sid = b.add("files.search", f"Find {old}", folder=b.need_folder(m["where"]), pattern=re.sub(r"([\[\]*?])", r"[\1]", old), limit=1, recursive=False)
    b.add("files.rename", f"Rename {old} to {new}", path=f"{{{{{sid}.paths.0}}}}", new_name=new)
    return True


def _zip(b: Builder, m: re.Match) -> bool:
    what, name = m["what"].strip(), _quoted(m["name"] or "")
    place = b.folder(what)
    if place:
        sources: Any = [place]
        name = name or Path(place).name
    else:
        ref = b.select(what, folder_required=True)
        if not ref:
            return False
        sources = b.path_args(ref)
        name = name or "Archive"
    dest = name if Path(name).is_absolute() else f"Documents/{name}"
    if not Path(name).is_absolute():
        b.assumptions.append("The archive is saved in Documents.")
    b.add("files.archive", f"Zip {_short(what)}", paths=sources, destination=dest)
    return True


def _stats(b: Builder, m: re.Match) -> bool:
    place = b.folder(m["folder"])
    if not place:
        return False
    b.add("files.folder_stats", f"Measure {m['folder'].strip()}", folder=place)
    return True


def _index(b: Builder, m: re.Match) -> bool:
    b.add("documents.index", f"Index {m['folder'].strip()}", folder=b.need_folder(m["folder"]))
    return True


def _extract(b: Builder, m: re.Match) -> bool:
    what = _quoted(m["what"])
    ref = b.select(what)
    if not ref:
        return False
    if ref.startswith("{{"):
        b.steps[-1].args["limit"] = 1
        arg: Any = ref.replace(".paths", ".paths.0")
    else:
        found = b.path_args(ref)
        if len(found) != 1:
            raise Clarify("Choose one document at a time.")
        arg = found[0]
    sid = b.add("documents.extract", f"Read {_short(what)}", path=arg)
    b.text = f"{{{{{sid}.text}}}}"
    return True


def _email(b: Builder, m: re.Match) -> bool:
    t = " " + (m.groupdict().get("rest") or "") + " "
    if m.groupdict().get("what") and b.text and re.fullmatch(r"(?:it|this|that|the (?:summary|report|text))", m["what"].strip(), re.I):
        b.add("email.draft", f"Draft an email to {m['to']}", to=[m["to"].rstrip(".")], subject=f"Summary: {b.topic}" if b.topic else "Summary", body=b.text)
        return True
    if m.groupdict().get("what"):  # "email them to sam@x.com"
        t = f" to {m['to']} with {m['what']} attached "
    to = re.findall(r"[^\s<>,;]+@[^\s<>,;]+\.[A-Za-z]{2,}", t)
    to = [x.rstrip(".") for x in to]
    t = re.sub(r"\bto (?:[^\s<>,;]+@[^\s<>,;]+(?:,? (?:and )?)?)+", " ", t)
    body = ""
    if x := re.search(r"\b(?:saying|that says|with the (?:message|text|body))[: ]+(.+?)\s*$", t, re.I):
        body, t = _quoted(x[1]), t[: x.start()] + " "
    attach = None
    if x := re.search(r"\b(?:with|attaching|and attach|attach) (?:my |the |our )?(.+?)(?: as an attachment| attached)?(?=\s*$| about | regarding | for )", t, re.I):
        attach, t = x[1].strip(), t[: x.start()] + t[x.end():]
    subject = ""
    if x := re.search(r"\b(?:about|regarding|with (?:the )?subject|for|re:?) (.+?)\s*$", t, re.I):
        subject, t = _quoted(x[1]), t[: x.start()] + " "
    name = ""
    if x := re.search(r"\bto ([A-Z][\w'-]*(?: [A-Z][\w'-]*)?|my [a-z]+|the [a-z]+)\s*$", t.rstrip()):
        name, t = x[1], t[: x.start()] + " "
        b.assumptions.append(f"No email address was given for {name}, so the recipient is left empty.")
    if _clean(t):
        return False
    files: Any = []
    if attach:
        if fold(attach) in ("resume", "cv", "curriculum vitae"):
            sid = b.add("files.search", f"Find your newest {attach}", query="cv" if fold(attach) == "cv" else "resume", extensions=["pdf", "docx", "doc"], sort="newest", limit=1)
            files = f"{{{{{sid}.paths}}}}"
            b.assumptions.append("The most recently changed résumé is attached. Check the file name below.")
            subject = subject or "Résumé"
        else:
            ref = b.select(attach)
            if not ref:
                return False
            files = b.path_args(ref)
    if not to and not name:
        b.assumptions.append("No recipient was given, so you add one in your mail app.")
    b.add("email.draft", f"Draft an email{' to ' + (', '.join(to) or name) if to or name else ''}", to=to, subject=subject,
          body=body or f"Hello{' ' + name if name and name[0].isupper() else ''},\n\n" + (f"Please find the attached file{'s' if isinstance(files, list) and len(files) > 1 else ''}.\n\n" if attach else "") + "Regards,\n" + _profile_name(b),
          attachments=files)
    return True


def _profile_name(b: Builder) -> str:
    return (b.s.db.one("SELECT name FROM profiles") or {}).get("name") or ""


def _remind(b: Builder, m: re.Match) -> bool:
    now = datetime.now(b.s.timezone())
    if re.search(r"\b(?:every|each|daily|weekly) ?(?:day|week|month|morning|evening|monday|tuesday|wednesday|thursday|friday|saturday|sunday)?\b", m["rest"], re.I):
        raise Clarify("Repeating reminders are not supported. Build a workflow and give it a schedule instead.")
    try:
        text, due, note = find_time(m["rest"], now)
    except ValueError as e:
        raise Clarify(str(e)) from e
    text = re.sub(r"^(?:to|that|about)\s+", "", text.strip(), flags=re.I)
    if not text:
        raise Clarify("What should I remind you about?")
    if not due:
        due = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        note = f"No time was given, so the reminder is set for tomorrow at {due:%H:%M}."
    if note:
        b.assumptions.append(note)
    b.add("reminders.create", f"Remind you: {_short(text)}", text=text[0].upper() + text[1:], due_at=due.isoformat())
    return True


def _event(b: Builder, m: re.Match) -> bool:
    now = datetime.now(b.s.timezone())
    text, minutes = m["rest"], 60
    if d := re.search(rf"\bfor {_num()} (minute|hour)s?\b", text, re.I):
        minutes, text = number(d[1]) * (60 if d[2].lower() == "hour" else 1), text[: d.start()] + text[d.end():]
    try:
        title, when, note = find_time(re.sub(r"\b(?:to|in|on) (?:my |the )?calendar\b", " ", text, flags=re.I), now)
    except ValueError as e:
        raise Clarify(str(e)) from e
    if not when:
        raise Clarify("When should the event start?")
    title = re.sub(r"^(?:an? |the )?(?:(?:calendar )?event |meeting (?=called|named))?(?:called |named |for )?", "", title, flags=re.I).strip() or "Event"
    if note:
        b.assumptions.append(note)
    b.add("calendar.add_event", f"Add {_short(title)} to the calendar", title=title[0].upper() + title[1:], starts_at=when.isoformat(), duration_minutes=minutes)
    return True


def _agenda(b: Builder, m: re.Match) -> bool:
    days = {"today": 1, "tomorrow": 2, "this month": 30, "next month": 60}.get((m["span"] or "").lower(), 7)
    b.add("calendar.list_events", "List upcoming events", days=days)
    return True


def _report(b: Builder, m: re.Match) -> bool:
    days = {"daily": 1, "weekly": 7, "monthly": 30}.get((m["span"] or "").lower(), 7)
    if m["n"]:
        days = number(m["n"]) * {"day": 1, "week": 7, "month": 30}[m["unit"].lower()]
    sid = b.add("reports.productivity", "Build the productivity report", days=min(days, 90))
    b.text = f"{{{{{sid}.markdown}}}}"
    b.add("notes.create", "Save the report as a note", title=f"{{{{{sid}.title}}}}", content=b.text)
    return True


def _open(b: Builder, m: re.Match) -> bool:
    what = _clean(re.sub(r"\s+and (?:my |the |all )?(?:approved )?(?:applications|apps)$", "", m["what"], flags=re.I))
    db = b.s.db
    if re.fullmatch(r"https?://\S+|(?:[\w-]+\.)+[a-z]{2,}(?:/\S*)?", what, re.I) and not b.folder(what):
        url = what if "://" in what else "https://" + what
        b.add("browser.open", f"Open {normalise_domain(url)}", url=url)
        return True
    apps = {fold(r["name"]): r for r in db.all("SELECT id, name FROM applications")}
    import json

    if re.search(r"\bworkspace\b", what, re.I):
        spaces = db.all("SELECT * FROM workspaces")
        key = {w for w in re.findall(r"\w+", fold(what))} - {"my", "the", "workspace"}
        match = [w for w in spaces if any(n.startswith(k) for k in key for n in re.findall(r"\w+", fold(w["name"])))] or (spaces if len(spaces) == 1 and not key else [])
        if not match:
            raise Clarify(f"There is no workspace called “{what}” yet. Create one in Permissions, under Applications.")
        ids = json.loads(match[0]["app_ids"])
        names = {r["id"]: r["name"] for r in apps.values()}
        for i in ids:
            b.add("apps.open", f"Open {names.get(i, i)}", app_id=i)
        if not ids:
            raise Clarify(f"The workspace {match[0]['name']} has no applications yet.")
        return True
    wanted = [_clean(re.sub(r"^(?:my|the) ", "", p, flags=re.I)) for p in re.split(r",\s*(?:and )?|\s+and\s+", what)]
    found = []
    for w in wanted:
        row = apps.get(fold(w)) or next((r for n, r in apps.items() if fold(w) and fold(w) in n), None)
        if not row:
            if len(w.split()) <= 4 and not re.search(rf"\b{_VERB}\b", w, re.I):
                raise Clarify(f"“{w}” is not on the approved applications list. Add it in Permissions first.")
            return False
        found.append(row)
    for row in found:
        b.add("apps.open", f"Open {row['name']}", app_id=row["id"])
    return True


def _run(b: Builder, m: re.Match) -> bool:
    what = m["what"]
    if w := b.s.workflows.find(what):
        if b.steps:
            return False
        plan = b.s.workflows.plan(w["id"])
        b.steps, b.assumptions, b.workflow = plan.steps, plan.assumptions, plan  # type: ignore[attr-defined]
        return True
    words = set(re.findall(r"\w+", fold(what))) - {"my", "the", "command", "a"}
    for c in b.s.db.all("SELECT id, name FROM dev_commands"):
        if words and words <= set(re.findall(r"\w+", fold(c["name"] + " " + c["id"]))):
            b.add("dev.run_command", f"Run {c['name']}", command_id=c["id"])
            return True
    if re.search(r"\bworkflow\b", what, re.I):
        names = ", ".join(w["name"] for w in b.s.workflows.list()[:5])
        raise Clarify(f"There is no workflow called “{_clean(what)}”." + (f" You have: {names}." if names else " Create one in Workflows, or start from a template."))
    raise Clarify(f"“{_clean(what)}” is not a saved command or workflow. IntentOS only runs commands you have defined in Permissions.")


def _page(b: Builder, m: re.Match) -> bool:
    url = m["url"] if "://" in m["url"] else "https://" + m["url"]
    sid = b.add("browser.read_page", f"Read {normalise_domain(url)}", url=url.rstrip("."))
    b.text = f"{{{{{sid}.text}}}}"
    return True


def _clip_read(b: Builder, m: re.Match) -> bool:
    sid = b.add("clipboard.read", "Read the clipboard")
    b.text = f"{{{{{sid}.text}}}}"
    if m.groupdict().get("note"):
        b.add("notes.create", "Save it as a note", title="Clipboard", content=b.text)
    return True


def _clip_write(b: Builder, m: re.Match) -> bool:
    text = _quoted(m["text"])
    if text.lower() in ("it", "that", "the summary", "the text"):
        if not b.text:
            raise Clarify("There is nothing to copy yet.")
        text = b.text
    b.add("clipboard.write", "Copy to the clipboard", text=text)
    return True


def _notes(b: Builder, m: re.Match) -> bool:
    b.add("notes.list", "List notes")
    return True


_URL = r"(?P<url>https?://\S+|(?:[\w-]+\.)+(?:com|org|net|io|dev|in|edu|gov|ai|co)(?:/\S*)?)"
_MAKE = r"(?:generate|create|make|build|prepare|write|draft|compose|show(?: me)?|give me|get)"
RULES: list[tuple[re.Pattern, Any]] = [(re.compile(rf"^(?:{rx})$", re.I | re.S), fn) for rx, fn in [
    (r"(?:set (?:a |up a )?reminder|remind me|add a reminder|create a reminder)(?: for me)?(?P<rest> .+)", _remind),
    (r"(?:create|make|write|add|save|take|new)(?: a| me a)?(?: new| quick)? note (?:called|named|titled) (?P<title>.+?)(?: (?:saying|that says|with(?: the)? (?:text|content))[: ]+(?P<body>.+))?", _note),
    (r"(?:create|make|write|add|save|take|new)(?: a| me a)?(?: new| quick)? note(?: (?:saying|that says|about|that)|:) ?(?P<body>.+)", _note),
    (r"(?:note down|jot down|write down) (?P<body>.+)", _note),
    (r"(?:save|store|keep|write) (?:it|that|them|this|the (?:summary|result|report|text|page))(?: (?:as|to|in|into) (?:a )?(?:new )?notes?)(?: (?:called|named|titled) (?P<title>.+))?", _save_note),
    (rf"{_MAKE} (?:a |my |the |me a )*(?:(?P<span>daily|weekly|monthly) )?(?:productivity|activity|work) (?:report|summary)(?: for (?:the )?(?:last|past|this|previous) (?:(?P<n>\w+) )?(?P<unit>day|week|month)s?)?", _report),
    (r"(?P<verb>find|show(?: me)?|list|check for|look for|delete|remove|trash|clean up|clear) (?:all |any |the )*duplicates?(?: files?| copies)?,? (?:in|from|inside) (?P<folder>.+)", _duplicates),
    (r"(?P<verb>organi[sz]e|sort(?: out)?|tidy(?: up)?|clean up|arrange|group) (?:all )?(?:the )?(?:files in )?(?P<folder>.+?)(?: (?:in)?to folders)?(?: (?:by|based on|according to|depending on) (?:the )?(?:file )?(?P<by>type|kind|date|month|extension|category))?(?: into folders)?", _organize),
    (rf"(?:read|open and read|get the text (?:of|from)|fetch) (?:the )?(?:page |website |article )?(?:at )?{_URL}", _page),
    (r"(?:read|show|what(?:'s| is)(?: on| in)?)(?: me)? (?:my |the )?clipboard(?: text| contents?)?", _clip_read),
    (r"save (?:my |the )?clipboard(?: text| contents?)? (?:as|to|in) (?P<note>a note|notes)", _clip_read),
    (r"copy (?P<text>.+?) (?:to|onto|into) (?:my |the )?clipboard", _clip_write),
    (r"(?:what(?:'s| is| do i have)|show(?: me)?|list|check)(?: on| in)?(?: my| the)? (?:calendar|agenda|schedule|upcoming events|events)(?: (?:for )?(?P<span>today|tomorrow|this week|next week|this month|next month))?", _agenda),
    (r"(?:add|put|schedule|create|book|set up) (?P<rest>.+ (?:to|in|on) (?:my |the )?calendar.*)", _event),
    (r"(?:schedule|book|set up|create|add) (?P<rest>(?:an? |the )?(?:calendar )?(?:event|meeting|appointment|call|interview|session)\b.+)", _event),
    (r"(?:show|list|what are|open)(?: me)?(?: all)?(?: of)? (?:my |the )?(?:saved )?notes", _notes),
    (r"(?:create|make|add|new)(?: me)? (?:an? )?(?:new )?(?:folder|directory) (?:(?:called|named) )?(?P<name>.+?)(?: (?:in|inside|under|on) (?P<where>.+))?", _mkdir),
    (r"rename (?:the )?(?:file )?(?P<old>.+?) to (?P<new>.+?)(?: in (?P<where>.+))?", _rename),
    (r"(?P<verb>move|copy) (?P<what>.+?)(?: over)? (?:to|into) (?P<dest>.+)", _transfer),
    (r"(?:delete|remove|trash|get rid of|clear out) (?P<what>.+)", _trash),
    (r"(?:zip|compress|archive)(?: up)? (?P<what>.+?)(?: (?:as|into|to)(?: an?)?(?: archive| zip)?(?: (?:called|named))? (?P<name>.+))?", _zip),
    (r"(?:how (?:big|large) is|how much space (?:does|is)|what(?:'s| is) (?:using|taking(?: up)?)(?: the most)? space in|measure|analy[sz]e|show (?:me )?the size of|disk usage (?:of|for)) (?P<folder>.+?)(?: (?:take|use|using|taking)(?: up)?)?", _stats),
    (r"(?:index|add to the index|make searchable) (?:the )?(?:documents in |files in )?(?P<folder>.+?)(?: for search)?", _index),
    (r"search (?:in |through |inside )?(?:my |the |all )*(?:indexed )?(?:documents|files|notes|knowledge base) (?:for|about) (?P<q>.+)", _doc_search),
    (r"what (?:do|does) (?:my |the )?(?:indexed )?(?:documents?|files?|notes) say (?:about|on|regarding) (?P<q>.+)", _doc_search),
    (r"(?:extract|get|read|pull)(?: out)? (?:the )?text (?:from|of|in|out of) (?P<what>.+)", _extract),
    (r"(?:summari[sz]e|sum up|(?:create|make|write|give me|prepare|generate) (?:an? )?(?:short |brief )?summary (?:of|for)) (?P<what>.+)", _summarize),
    (rf"(?:{_MAKE}|start)(?: me)? (?:an? )?(?:new )?(?:draft )?(?:e-?mail|mail)(?: draft)?(?P<rest> .+)?", _email),
    (r"(?:e-?mail|send) (?P<what>.+?) to (?P<to>[^\s@]+@\S+)", _email),
    (r"(?:run|start|execute|launch) (?P<what>.+)", _run),
    (r"(?:open|launch|start)(?: up)? (?P<what>.+)", _open),
    (r"(?:find|search for|locate|show(?: me)?|list|look for|get|where (?:is|are)) (?P<what>.+)", _find),
]]


def _clause(b: Builder, text: str) -> bool:
    text = normalise(text)
    if not text:
        return False
    clarify: Clarify | None = None
    for rx, fn in RULES:
        if not (m := rx.match(text)):
            continue
        snap = b.snapshot()
        try:
            if fn(b, m):
                return True
        except Clarify as e:
            clarify = clarify or e
        b.rollback(snap)
    if clarify:
        raise clarify
    return False


def _parse(b: Builder, text: str) -> bool:
    text = text.strip()
    # Reminders and notes may contain anything, so only an explicit "then" ends them.
    free = re.match(r"^(?:please |can you )*(?:remind me|set (?:a )?reminder|(?:create|make|write|add|take) (?:a )?(?:new )?note|note down|jot down)", text, re.I)
    joins = [r"[,;.]?\s+(?:and )?then\s+"]
    if not free:
        joins += [r"[;.]\s+(?=\w)", rf",?\s+and\s+(?={_VERB}\b)", rf",\s+(?={_VERB}\b)"]
    for rx in joins:
        for cut in re.finditer(rx, text, re.I):
            snap = b.snapshot()
            try:
                if _parse(b, text[: cut.start()]) and _parse(b, text[cut.end():]):
                    return True
            except Clarify:
                b.rollback(snap)
                raise
            b.rollback(snap)
        if re.search(rx, text, re.I) and rx == joins[0]:
            return False
    return _clause(b, text)


def plan_offline(s: Services, prompt: str, attachments: list[str]) -> Plan | None:
    b = Builder(s, attachments)
    if not _parse(b, prompt):
        return None
    if wf := getattr(b, "workflow", None):
        return wf
    return Plan(goal=_short(prompt, 300), steps=b.steps, assumptions=b.assumptions, planner="offline")
