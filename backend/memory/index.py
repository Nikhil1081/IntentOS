"""Local document index: keyword ranking (FTS5) fused with vector similarity."""

from __future__ import annotations

import logging
import re
import threading
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import httpx
import numpy as np

from backend.database.db import Database, dumps, now
from backend.memory.extract import SUPPORTED, ExtractionError, chunks, extract
from backend.policies.injection import scan

if TYPE_CHECKING:
    from backend.tools.base import ToolContext

log = logging.getLogger(__name__)


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> np.ndarray: ...


class HashingEmbedder:
    """Needs no model download. Matches words, word stems and misspellings, but not synonyms.

    Switch the setting to Ollama for embeddings that understand meaning.
    """

    name = "hashing-512-v1"
    dims = 512

    def embed(self, texts: list[str]) -> np.ndarray:
        from backend.tools.files import fold

        out = np.zeros((len(texts), self.dims), dtype=np.float32)
        for row, text in enumerate(texts):
            counts: dict[int, float] = {}
            for word in re.findall(r"[a-z0-9]{2,}", fold(text)):
                padded = f"<{word}>"
                features = [(word, 1.0), (word[:5], 0.5)] + [(padded[i : i + 3], 0.25) for i in range(len(padded) - 2)]
                for feature, weight in features:
                    h = zlib.crc32(feature.encode())
                    counts[h % self.dims] = counts.get(h % self.dims, 0) + (weight if h & 0x80000000 else -weight)
            for i, v in counts.items():
                out[row, i] = np.sign(v) * np.log1p(abs(v))
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str):
        self.url, self.model, self.name = base_url.rstrip("/") + "/embeddings", model, f"ollama:{model}"

    def embed(self, texts: list[str]) -> np.ndarray:
        r = httpx.post(self.url, json={"model": self.model, "input": texts}, timeout=120)
        r.raise_for_status()
        out = np.array([d["embedding"] for d in r.json()["data"]], dtype=np.float32)
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


class DocumentIndex:
    def __init__(self, db: Database):
        self.db = db
        self._lock = threading.Lock()
        self._cache: tuple[str, np.ndarray, np.ndarray] | None = None

    def embedder(self) -> Embedder:
        if self.db.get_setting("embedder") == "ollama":
            from backend.config import DEFAULT_SETTINGS as D

            return OllamaEmbedder(self.db.get_setting("ollama_base_url", D["ollama_base_url"]),
                                  self.db.get_setting("ollama_embed_model", D["ollama_embed_model"]))
        return HashingEmbedder()

    # indexing -----------------------------------------------------------
    def index_folder(self, root: Path, ctx: ToolContext) -> dict:
        from backend.policies.paths import is_within
        from backend.tools.files import digest, walk

        embedder = self.embedder()
        result = {"indexed": 0, "unchanged": 0, "removed": 0, "flagged": 0, "failed": []}
        files = [Path(e.path) for e in walk(root, ctx) if Path(e.path).suffix.lower().lstrip(".") in SUPPORTED]
        current = {str(p) for p in files}
        for row in self.db.all("SELECT id, path FROM documents"):
            if is_within(Path(row["path"]), root) and row["path"] not in current:
                self.db.execute("DELETE FROM documents WHERE id=?", (row["id"],))
                result["removed"] += 1
        for i, path in enumerate(files, 1):
            ctx.check()
            try:
                st = path.stat()
                old = self.db.one(
                    "SELECT d.id, d.hash, d.size, d.mtime, (SELECT embedder FROM chunks WHERE document_id=d.id LIMIT 1) e "
                    "FROM documents d WHERE path=?", (str(path),))
                if old and old["size"] == st.st_size and old["mtime"] == st.st_mtime and old["e"] == embedder.name:
                    result["unchanged"] += 1
                    continue
                sha = digest(path, ctx)
                if old and old["hash"] == sha and old["e"] == embedder.name:
                    self.db.execute("UPDATE documents SET mtime=? WHERE id=?", (st.st_mtime, old["id"]))
                    result["unchanged"] += 1
                    continue
                sections = extract(path)
                pieces = chunks(sections)
                # Flag whole neighbourhoods: an instruction can straddle a chunk boundary.
                flags = [scan(c.text) for c in pieces]
                vectors = np.vstack([embedder.embed([c.text for c in pieces[j : j + 64]]) for j in range(0, len(pieces), 64)])
                meta = {"name": path.name, "extension": path.suffix.lower().lstrip("."),
                        "pages": len(sections) if sections[0].page else None,
                        "words": sum(len(s.text.split()) for s in sections),
                        "modified": datetime.fromtimestamp(st.st_mtime, UTC).astimezone().isoformat(timespec="seconds")}
                with self.db.tx() as c:
                    c.execute("DELETE FROM documents WHERE path=?", (str(path),))
                    doc_id = c.execute(
                        "INSERT INTO documents(path,hash,metadata,size,mtime,flagged,indexed_at) VALUES(?,?,?,?,?,?,?)",
                        (str(path), sha, dumps(meta), st.st_size, st.st_mtime, int(any(flags)), now())).lastrowid
                    c.executemany(
                        "INSERT INTO chunks(document_id,ordinal,page,text,embedding,embedder,flag_reason) VALUES(?,?,?,?,?,?,?)",
                        [(doc_id, n, p.page, p.text, vectors[n].tobytes(), embedder.name, flags[n]) for n, p in enumerate(pieces)])
                result["indexed"] += 1
                result["flagged"] += any(flags)
            except (ExtractionError, OSError) as e:
                result["failed"].append({"path": str(path), "reason": str(e)})
            ctx.emit("step.progress", done=i, total=len(files))
        with self._lock:
            self._cache = None
        return result

    def remove_outside(self, allowed) -> int:
        """Drop documents whose folder is no longer readable."""
        gone = [r["id"] for r in self.db.all("SELECT id, path FROM documents") if not allowed(r["path"])]
        for i in gone:
            self.db.execute("DELETE FROM documents WHERE id=?", (i,))
        with self._lock:
            self._cache = None
        return len(gone)

    # search -------------------------------------------------------------
    def _vectors(self, name: str) -> tuple[np.ndarray, np.ndarray]:
        with self._lock:
            if self._cache is None or self._cache[0] != name:
                rows = self.db.all("SELECT id, embedding FROM chunks WHERE embedder=?", (name,))
                ids = np.array([r["id"] for r in rows], dtype=np.int64)
                matrix = np.array([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows]) if rows else np.zeros((0, 1))
                self._cache = (name, ids, matrix)
            return self._cache[1], self._cache[2]

    def search(self, query: str, limit: int = 10, extension: str | None = None, folder: str | None = None,
               include_flagged: bool = True) -> list[dict]:
        from backend.policies.paths import is_within
        from backend.tools.files import terms

        scores: dict[int, float] = {}
        words = terms(query)
        if words:
            match = " OR ".join(f'"{w}"' for w in words)
            for rank, r in enumerate(self.db.all(
                    "SELECT rowid id FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 200", (match,))):
                scores[r["id"]] = 1.5 / (30 + rank)
        embedder = self.embedder()
        try:
            ids, matrix = self._vectors(embedder.name)
            if len(ids):
                sims = matrix @ embedder.embed([query])[0]
                floor = 0.2 if isinstance(embedder, HashingEmbedder) else 0.3
                for rank, i in enumerate(np.argsort(-sims)[:200]):
                    if sims[i] < floor:
                        break
                    scores[int(ids[i])] = scores.get(int(ids[i]), 0) + 1.0 / (30 + rank)
        except httpx.HTTPError as e:
            log.warning("embedding service unavailable, using keyword search only: %s", type(e).__name__)
        hits = []
        for cid, score in sorted(scores.items(), key=lambda s: -s[1]):
            r = self.db.one("SELECT c.*, d.path, d.metadata FROM chunks c JOIN documents d ON d.id=c.document_id WHERE c.id=?", (cid,))
            if not r or (r["flag_reason"] and not include_flagged):
                continue
            if extension and not r["path"].lower().endswith("." + extension.lower().lstrip(".")):
                continue
            if folder and not is_within(Path(r["path"]), Path(folder)):
                continue
            hits.append({"path": r["path"], "name": Path(r["path"]).name, "page": r["page"], "text": r["text"],
                         "score": round(score * 30, 3), "flag_reason": r["flag_reason"]})
            if len(hits) >= limit:
                break
        return hits

    def duplicates(self) -> list[list[str]]:
        rows = self.db.all("SELECT hash, path FROM documents WHERE hash IN "
                           "(SELECT hash FROM documents GROUP BY hash HAVING COUNT(*)>1) ORDER BY hash, path")
        groups: dict[str, list[str]] = {}
        for r in rows:
            groups.setdefault(r["hash"], []).append(r["path"])
        return list(groups.values())
