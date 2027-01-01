"""File search, organisation and approved changes. Nothing here overwrites or permanently deletes."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import shutil
import time
import unicodedata
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from backend.policies import paths
from backend.tools.base import (
    Change,
    Journal,
    Model,
    NothingToDo,
    Preview,
    Tool,
    ToolContext,
    ToolError,
    Verification,
    folder,
    unique,
)

CATEGORIES: dict[str, set[str]] = {
    "Documents": {"pdf", "doc", "docx", "odt", "rtf", "txt", "md", "tex", "epub"},
    "Spreadsheets": {"xls", "xlsx", "ods", "csv", "tsv"},
    "Presentations": {"ppt", "pptx", "odp", "key"},
    "Images": {"jpg", "jpeg", "png", "gif", "webp", "svg", "bmp", "tif", "tiff", "heic", "ico"},
    "Videos": {"mp4", "mkv", "mov", "avi", "webm", "wmv"},
    "Audio": {"mp3", "wav", "flac", "m4a", "ogg", "aac"},
    "Archives": {"zip", "rar", "7z", "tar", "gz", "bz2", "xz"},
    "Installers": {"exe", "msi", "dmg", "pkg", "deb", "rpm", "appimage", "msix", "apk"},
    "Code": {"py", "js", "ts", "tsx", "jsx", "java", "c", "cpp", "h", "cs", "go", "rs", "html", "css", "json", "xml",
             "yml", "yaml", "sql", "sh", "ps1", "ipynb"},
}
_BY_EXT = {e: cat for cat, exts in CATEGORIES.items() for e in exts}
_IN_PROGRESS = {"crdownload", "part", "partial", "download", "tmp", "opdownload"}
_SKIP_DIRS = {"node_modules", "__pycache__", "venv", "site-packages", "$recycle.bin", "target"}
MAX_WALK = 200_000


def category(path: Path) -> str:
    return _BY_EXT.get(path.suffix.lower().lstrip("."), "Other")


def fold(text: str) -> str:
    """Lower-case and strip accents, so 'résumé' matches 'resume'."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


_STOP = set("a an the of for to in on my our your and or with about related all any file files document documents from "
            "that is are was project folder".split())


def terms(query: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", fold(query))
    return [w for w in words if w not in _STOP and len(w) > 1] or words


def walk(root: Path, ctx: ToolContext, recursive: bool = True) -> Iterator[os.DirEntry]:
    """Regular files only. Links, hidden entries and credential files are skipped."""
    stack, seen = [root], 0
    while stack:
        ctx.check()
        current = stack.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            seen += 1
            if seen > MAX_WALK:
                raise ToolError(f"{root} has more than {MAX_WALK:,} entries. Choose a smaller folder.")
            if e.name.startswith(".") or e.is_symlink() or getattr(e, "is_junction", lambda: False)():
                continue
            if paths.sensitive_reason(Path(e.path)):
                continue
            if e.is_dir(follow_symlinks=False):
                if recursive and e.name.lower() not in _SKIP_DIRS:
                    stack.append(Path(e.path))
            elif e.is_file(follow_symlinks=False):
                yield e


def digest(path: Path, ctx: ToolContext | None = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            if ctx:
                ctx.check()
            h.update(block)
    return h.hexdigest()


def existing_folder(raw: str, ctx: ToolContext) -> Path:
    p = ctx.resolve(raw)
    if not p.is_dir():
        raise ToolError(f"The folder {p} does not exist.")
    return p


class FileInfo(Model):
    path: str
    name: str
    size: int
    modified: str
    category: str
    matched: str = "filter"


def info(path: Path, matched: str = "filter") -> FileInfo:
    st = path.stat()
    return FileInfo(path=str(path), name=path.name, size=st.st_size, category=category(path), matched=matched,
                    modified=datetime.fromtimestamp(st.st_mtime, UTC).astimezone().isoformat(timespec="seconds"))


# search -------------------------------------------------------------------
class SearchIn(Model):
    folder: str | None = Field(None, description="Folder to search. Omit to search every folder with read access.")
    query: str = Field("", description="Words to match in file names, and in document text when content is true.")
    pattern: str = Field("", description="Glob such as '*.tmp' or 'report*'.")
    extensions: list[str] = Field([], description="Extensions without dots, e.g. ['pdf'].")
    category: str | None = Field(None, description="One of: " + ", ".join(CATEGORIES))
    content: bool = Field(False, description="Also look inside documents.")
    modified_within_days: int | None = Field(None, ge=1, le=36500)
    older_than_days: int | None = Field(None, ge=1, le=36500, description="Only files not changed for this many days.")
    min_size_mb: float | None = Field(None, ge=0)
    sort: Literal["relevance", "newest", "largest"] = "relevance"
    limit: int = Field(200, ge=1, le=5000)
    recursive: bool = True


class SearchOut(Model):
    paths: list[str]
    files: list[FileInfo]
    count: int
    total_matches: int
    content_checked: int = 0
    content_skipped: int = 0


def _roots(a_folder: str | None, ctx: ToolContext) -> list[Path]:
    if a_folder:
        return [existing_folder(a_folder, ctx)]
    found = [Path(g["resource"]) for g in ctx.services.policy.grants("folder")]
    roots = [p for p in dict.fromkeys(found) if p.is_dir()]
    return [p for p in roots if not any(p != o and paths.is_within(p, o) for o in roots)]


def search(a: SearchIn, ctx: ToolContext) -> SearchOut:
    from backend.memory.extract import SUPPORTED, extract

    roots = _roots(a.folder, ctx)
    if not roots:
        raise ToolError("No folder has read access yet. Grant one in Permissions.")
    exts = {e.lower().lstrip(".") for e in a.extensions}
    if a.category:
        exts |= CATEGORIES.get(a.category, set())
        if not exts:
            raise ToolError(f"Unknown file category '{a.category}'.")
    words = terms(a.query) if a.query else []
    cutoff = time.time() - a.modified_within_days * 86400 if a.modified_within_days else None
    oldest = time.time() - a.older_than_days * 86400 if a.older_than_days else None
    scored: list[tuple[float, Path, str]] = []
    checked = skipped = 0
    for root in roots:
        for e in walk(root, ctx, a.recursive):
            p = Path(e.path)
            if exts and p.suffix.lower().lstrip(".") not in exts:
                continue
            if a.pattern and not fnmatch.fnmatch(fold(e.name), fold(a.pattern)):
                continue
            st = e.stat(follow_symlinks=False)
            if (cutoff and st.st_mtime < cutoff) or (oldest and st.st_mtime > oldest):
                continue
            if a.min_size_mb is not None and st.st_size < a.min_size_mb * 1_000_000:
                continue
            if not words:
                scored.append((0, p, "filter"))
                continue
            name = fold(str(p.relative_to(root)))
            hits = sum(w in name for w in words)
            if hits == len(words) or (hits and hits / len(words) >= 0.5):
                scored.append((1 + hits / len(words), p, "name"))
            elif a.content and p.suffix.lower().lstrip(".") in SUPPORTED:
                if checked >= 300 or st.st_size > 20_000_000:
                    skipped += 1
                    continue
                checked += 1
                try:
                    text = fold(" ".join(s.text for s in extract(p, max_pages=10)))
                except Exception:
                    skipped += 1
                    continue
                found = sum(bool(re.search(rf"\b{re.escape(w)}", text)) for w in words)
                if found / len(words) >= 0.6:
                    scored.append((found / len(words), p, "content"))
    if a.sort == "newest" or (a.sort == "relevance" and not words):
        scored.sort(key=lambda s: -s[1].stat().st_mtime)
    elif a.sort == "largest":
        scored.sort(key=lambda s: -s[1].stat().st_size)
    else:
        scored.sort(key=lambda s: (-s[0], -s[1].stat().st_mtime))
    files = [info(p, m) for _, p, m in scored[: a.limit]]
    return SearchOut(paths=[f.path for f in files], files=files, count=len(files), total_matches=len(scored),
                     content_checked=checked, content_skipped=skipped)


def search_requirements(a: SearchIn, ctx: ToolContext):
    return [folder(ctx.resolve(a.folder), "read")] if a.folder else []


def verify_search(a: SearchIn, o: SearchOut, ctx: ToolContext) -> Verification:
    gone = [p for p in o.paths if not Path(p).is_file()]
    return Verification.of(("Every result exists on disk", not gone, f"{len(gone)} missing" if gone else ""))


# moving -------------------------------------------------------------------
class ChangeOut(Model):
    changed: int
    skipped: int = 0
    paths: list[str] = []
    changes: list[Change] = []
    notes: list[str] = []


def _carry_out(ctx: ToolContext, op: str, apply) -> ChangeOut:
    """Perform exactly the approved changes. Files that changed since approval are skipped and reported."""
    if ctx.approved is None:
        raise ToolError("This step has no approved preview.")
    journal, out = Journal(ctx), ChangeOut(changed=0)
    total = len(ctx.approved.changes)
    for i, ch in enumerate(ctx.approved.changes):
        ctx.check()
        assert ch.source
        if earlier := journal.done(op, ch.source):
            out.changes.append(Change(op=ch.op, source=ch.source, target=earlier["dst"]))
        elif not Path(ch.source).is_file():
            out.skipped += 1
            out.notes.append(f"{Path(ch.source).name} was no longer there.")
            continue
        else:
            try:
                target = apply(journal, Path(ch.source), ch)
            except (PermissionError, OSError) as e:
                if type(e).__name__ == "PolicyError":
                    raise
                out.skipped += 1
                out.notes.append(f"{Path(ch.source).name} could not be changed: {e.strerror or e}.")
                continue
            out.changes.append(Change(op=ch.op, source=ch.source, target=str(target)))
        out.changed += 1
        if i % 20 == 0 or i == total - 1:
            ctx.emit("step.progress", done=i + 1, total=total)
    out.paths = [c.target for c in out.changes if c.target]
    if total and not out.changed:
        raise ToolError("None of the files could be changed. " + " ".join(out.notes[:3]), transient=True)
    return out


def verify_moves(a, o: ChangeOut, ctx: ToolContext) -> Verification:
    missing = [c.target for c in o.changes if not c.target or not Path(c.target).exists()]
    left = [c.source for c in o.changes if c.source and Path(c.source).exists()]
    return Verification.of(
        ("Every file is at its new location", not missing, f"{len(missing)} missing" if missing else ""),
        ("No moved file is left at its old location", not left, f"{len(left)} left" if left else ""),
        ("Every approved change was made", o.skipped == 0, f"{o.skipped} skipped" if o.skipped else ""),
    )


def plan_target(dst: Path, taken: set[str]) -> Path:
    dst, base, i = unique(dst), dst, 1
    while os.path.normcase(dst) in taken or os.path.lexists(dst):
        dst, i = base.with_name(f"{base.stem} ({i}){base.suffix}"), i + 1
    taken.add(os.path.normcase(dst))
    return dst


class OrganizeIn(Model):
    folder: str
    by: Literal["type", "date", "extension"] = "type"


def organize_preview(a: OrganizeIn, ctx: ToolContext) -> Preview:
    root = existing_folder(a.folder, ctx)
    changes, taken = [], set()
    for e in walk(root, ctx, recursive=False):
        p = Path(e.path)
        ext = p.suffix.lower().lstrip(".")
        if ext in _IN_PROGRESS or e.name.lower() in ("desktop.ini", "thumbs.db"):
            continue
        sub = {"type": category(p), "extension": ext.upper() or "No extension",
               "date": datetime.fromtimestamp(e.stat().st_mtime, UTC).astimezone().strftime("%Y-%m")}[a.by]
        changes.append(Change(op="move", source=str(p), target=str(plan_target(root / sub / p.name, taken)), detail=sub))
    groups = len({c.detail for c in changes})
    summary = (f"Move {len(changes)} file{'s' * (len(changes) != 1)} into {groups} folder{'s' * (groups != 1)} in {root.name}"
               if changes else f"{root.name} has no loose files to organize")
    return Preview(summary=summary, changes=changes)


def move_approved(a, ctx: ToolContext) -> ChangeOut:
    return _carry_out(ctx, "move", lambda j, src, ch: j.move(src, Path(ch.target)))


class MoveIn(Model):
    paths: list[str] = Field(description="Files to move, usually '{{step.paths}}' from a search.")
    destination: str


def _source_files(raw: list[str], ctx: ToolContext) -> list[Path]:
    if not raw:
        raise NothingToDo("No matching files were found, so there was nothing to do.")
    files = []
    for r in raw:
        p = ctx.resolve(r)
        if not p.is_file():
            raise ToolError(f"{p} is not a file.")
        files.append(p)
    return files


def move_preview(a: MoveIn, ctx: ToolContext) -> Preview:
    dest, taken = ctx.resolve(a.destination), set()
    changes = [Change(op="move", source=str(p), target=str(plan_target(dest / p.name, taken)))
               for p in _source_files(a.paths, ctx) if p.parent != dest]
    return Preview(summary=f"Move {len(changes)} file{'s' * (len(changes) != 1)} to {dest}", changes=changes)


def move_requirements(a: MoveIn, ctx: ToolContext):
    parents = {ctx.resolve(p).parent for p in a.paths}
    return [folder(p, "write") for p in sorted(parents)] + [folder(ctx.resolve(a.destination), "write")]


class RenameIn(Model):
    path: str
    new_name: str = Field(min_length=1, max_length=200)


def rename_preview(a: RenameIn, ctx: ToolContext) -> Preview:
    src = _source_files([a.path], ctx)[0]
    if re.search(r'[\\/:*?"<>|]', a.new_name) or a.new_name.strip(". ") == "":
        raise ToolError("The new name contains characters that are not allowed in file names.")
    name = a.new_name if Path(a.new_name).suffix else a.new_name + src.suffix
    paths.check_syntax(name, windows=True)
    return Preview(summary=f"Rename {src.name} to {name}",
                   changes=[Change(op="move", source=str(src), target=str(unique(src.with_name(name))))])


class TrashIn(Model):
    paths: list[str] = Field(description="Files to remove, usually '{{step.paths}}' from a search.")


def trash_preview(a: TrashIn, ctx: ToolContext) -> Preview:
    files = _source_files(a.paths, ctx)
    size = sum(p.stat().st_size for p in files)
    amount = f"{size / 1e6:.1f} MB" if size >= 1e5 else f"{max(1, round(size / 1e3))} KB"
    return Preview(summary=f"Move {len(files)} file{'s' * (len(files) != 1)} ({amount}) to IntentOS recovery",
                   changes=[Change(op="trash", source=str(p)) for p in files])


# copying and creating -------------------------------------------------------
def copy_preview(a: MoveIn, ctx: ToolContext) -> Preview:
    dest, taken = ctx.resolve(a.destination), set()
    changes = [Change(op="copy", source=str(p), target=str(plan_target(dest / p.name, taken)))
               for p in _source_files(a.paths, ctx)]
    return Preview(summary=f"Copy {len(changes)} file{'s' * (len(changes) != 1)} to {dest}", changes=changes)


def copy_requirements(a: MoveIn, ctx: ToolContext):
    parents = {ctx.resolve(p).parent for p in a.paths}
    return [folder(p, "read") for p in sorted(parents)] + [folder(ctx.resolve(a.destination), "write")]


def copy_run(a: MoveIn, ctx: ToolContext) -> ChangeOut:
    def one(j: Journal, src: Path, ch: Change) -> Path:
        ctx.require(src, "read")
        return j.create(Path(ch.target or ""), lambda dst: shutil.copy2(src, dst))

    return _carry_out(ctx, "create", one)


def verify_copy(a, o: ChangeOut, ctx: ToolContext) -> Verification:
    bad = [c for c in o.changes if not Path(c.target or "").is_file()
           or digest(Path(c.target or ""), ctx) != digest(Path(c.source or ""), ctx)]
    return Verification.of(("Every copy matches its original", not bad, f"{len(bad)} differ" if bad else ""),
                           ("Every approved copy was made", o.skipped == 0))


class CreateFolderIn(Model):
    path: str = Field(description="Full path, or a known folder plus a name, e.g. 'Documents/Internships'.")


class PathOut(Model):
    path: str
    created: bool = True
    notes: list[str] = []


def create_folder(a: CreateFolderIn, ctx: ToolContext) -> PathOut:
    p = ctx.resolve(a.path)
    if p.is_dir():
        return PathOut(path=str(p), created=False, notes=["The folder already existed."])
    if p.exists():
        raise ToolError(f"A file named {p.name} is already there.")
    Journal(ctx).mkdir(p)
    return PathOut(path=str(p))


class ArchiveIn(Model):
    paths: list[str] = Field(description="Files or folders to put in the archive.")
    destination: str = Field(description="Where to create the .zip file.")


def archive(a: ArchiveIn, ctx: ToolContext) -> PathOut:
    dst = ctx.resolve(a.destination)
    if dst.suffix.lower() != ".zip":
        dst = dst.with_name(dst.name + ".zip")
    sources = [ctx.resolve(p) for p in a.paths]
    if not sources:
        raise ToolError("There is nothing to archive.")
    if missing := [s for s in sources if not s.exists()]:
        raise ToolError(f"{missing[0]} does not exist.")

    def write(target: Path) -> None:
        try:
            with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as z:
                for s in sources:
                    ctx.require(s, "read")
                    members = [Path(e.path) for e in walk(s, ctx)] if s.is_dir() else [s]
                    for m in members:
                        ctx.check()
                        if m != target:
                            z.write(m, m.relative_to(s.parent))
        except BaseException:
            target.unlink(missing_ok=True)
            raise

    return PathOut(path=str(Journal(ctx).create(dst, write)))


def verify_archive(a, o: PathOut, ctx: ToolContext) -> Verification:
    try:
        with zipfile.ZipFile(o.path) as z:
            ok, n = z.testzip() is None, len(z.namelist())
    except (OSError, zipfile.BadZipFile) as e:
        return Verification.of(("The archive opens", False, str(e)))
    return Verification.of(("The archive passes its integrity check", ok, f"{n} files"), ("It is not empty", n > 0))


# reporting ------------------------------------------------------------------
class FolderIn(Model):
    folder: str


class DuplicateOut(Model):
    groups: list[list[str]]
    paths: list[str] = Field(description="Every extra copy, leaving out the oldest file in each group.")
    wasted_bytes: int


def find_duplicates(a: FolderIn, ctx: ToolContext) -> DuplicateOut:
    by_size: dict[int, list[Path]] = {}
    for e in walk(existing_folder(a.folder, ctx), ctx):
        if size := e.stat().st_size:
            by_size.setdefault(size, []).append(Path(e.path))
    groups, extra, wasted = [], [], 0
    for size, files in by_size.items():
        if len(files) < 2:
            continue
        by_hash: dict[str, list[Path]] = {}
        for p in files:
            try:
                by_hash.setdefault(digest(p, ctx), []).append(p)
            except OSError:
                continue
        for same in by_hash.values():
            if len(same) > 1:
                same.sort(key=lambda p: (p.stat().st_mtime, len(p.name), p.name))
                groups.append([str(p) for p in same])
                extra += [str(p) for p in same[1:]]
                wasted += size * (len(same) - 1)
    return DuplicateOut(groups=groups, paths=extra, wasted_bytes=wasted)


def verify_duplicates(a, o: DuplicateOut, ctx: ToolContext) -> Verification:
    sample = o.groups[:5]
    return Verification.of(("Sampled groups are byte-identical",
                            all(len({digest(Path(p), ctx) for p in g}) == 1 for g in sample), f"{len(sample)} checked"))


class CategoryStat(Model):
    category: str
    files: int
    bytes: int


class StatsOut(Model):
    folder: str
    files: int
    bytes: int
    by_category: list[CategoryStat]
    largest: list[FileInfo]


def folder_stats(a: FolderIn, ctx: ToolContext) -> StatsOut:
    root, cats, all_files = existing_folder(a.folder, ctx), {}, []
    for e in walk(root, ctx):
        p, size = Path(e.path), e.stat().st_size
        n, b = cats.get(category(p), (0, 0))
        cats[category(p)] = (n + 1, b + size)
        all_files.append((size, p))
    all_files.sort(key=lambda t: -t[0])
    return StatsOut(folder=str(root), files=len(all_files), bytes=sum(s for s, _ in all_files),
                    by_category=sorted((CategoryStat(category=c, files=n, bytes=b) for c, (n, b) in cats.items()),
                                       key=lambda c: -c.bytes),
                    largest=[info(p) for _, p in all_files[:10]])


def exists_check(a, o: PathOut, ctx: ToolContext) -> Verification:
    return Verification.of(("It exists on disk", Path(o.path).exists()))


def _folder_req(cap: str):
    return lambda a, ctx: [folder(ctx.resolve(a.folder), cap)]


TOOLS = [
    Tool("files.search", "Find files", "Search granted folders by name, type, age, size or document text. Returns paths.",
         SearchIn, SearchOut, "read", search, verify_search, search_requirements, timeout=180, dry_runnable=True),
    Tool("files.organize", "Organize a folder", "Sort the loose files of one folder into subfolders by type, month or extension.",
         OrganizeIn, ChangeOut, "write", move_approved, verify_moves, _folder_req("write"), organize_preview,
         timeout=900, binds_preview=True),
    Tool("files.move", "Move files", "Move files to another folder. Never overwrites.", MoveIn, ChangeOut, "write",
         move_approved, verify_moves, move_requirements, move_preview, timeout=900, binds_preview=True),
    Tool("files.copy", "Copy files", "Copy files to another folder. Never overwrites.", MoveIn, ChangeOut, "write",
         copy_run, verify_copy, copy_requirements, copy_preview, timeout=900, binds_preview=True, idempotent=False),
    Tool("files.rename", "Rename a file", "Give one file a new name in the same folder.", RenameIn, ChangeOut, "write",
         move_approved, verify_moves, lambda a, c: [folder(c.resolve(a.path).parent, "write")], rename_preview, binds_preview=True),
    Tool("files.trash", "Remove files", "Move files to IntentOS recovery, from where they can be restored.", TrashIn, ChangeOut,
         "destructive", lambda a, c: _carry_out(c, "trash", lambda j, src, ch: j.trash(src)), verify_moves,
         lambda a, c: [folder(p, "delete") for p in sorted({c.resolve(x).parent for x in a.paths})], trash_preview,
         timeout=900, binds_preview=True, confirm="This removes files from their folder."),
    Tool("files.create_folder", "Create a folder", "Create a folder, including missing parents.", CreateFolderIn, PathOut, "write",
         create_folder, lambda a, o, c: Verification.of(("The folder exists", Path(o.path).is_dir())),
         lambda a, c: [folder(c.resolve(a.path), "write")],
         lambda a, c: Preview(summary=f"Create {c.resolve(a.path)}", changes=[Change(op="create", target=str(c.resolve(a.path)))])),
    Tool("files.archive", "Create a zip archive", "Compress files or folders into a new .zip file.", ArchiveIn, PathOut, "write",
         archive, verify_archive,
         lambda a, c: [folder(c.resolve(p), "read") for p in a.paths] + [folder(c.resolve(a.destination).parent, "write")],
         lambda a, c: Preview(summary=f"Create {c.resolve(a.destination).name}",
                              changes=[Change(op="create", target=str(c.resolve(a.destination)))]),
         timeout=900, idempotent=False),
    Tool("files.find_duplicates", "Find duplicate files", "Find byte-identical files. 'paths' lists the extra copies.", FolderIn,
         DuplicateOut, "read", find_duplicates, verify_duplicates, _folder_req("read"), timeout=600, dry_runnable=True),
    Tool("files.folder_stats", "Measure a folder", "Report file counts, sizes by category and the largest files.", FolderIn,
         StatsOut, "read", folder_stats,
         lambda a, o, c: Verification.of(("Category totals add up", sum(x.bytes for x in o.by_category) == o.bytes)),
         _folder_req("read"), timeout=180, dry_runnable=True),
]
