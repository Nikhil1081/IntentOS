import type { DocumentRow, Permissions, SearchHit, Task } from "@intentos/schemas";
import { Button, Empty, Input, Notice, Section, Select } from "@intentos/ui";
import { FolderPlus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { FileLine, Hit, More } from "../components/Output";
import { Page } from "../components/Page";
import { api } from "../lib/api";
import { pickFolder } from "../lib/desktop";
import { ago, fileName } from "../lib/format";
import { useAction, useGet, useStore } from "../lib/store";

export function Documents() {
  const { go } = useStore();
  const { data } = useGet<{ documents: DocumentRow[]; duplicates: string[][] }>("/documents");
  const perms = useGet<Permissions>("/permissions").data;
  const [q, setQ] = useState("");
  const [ext, setExt] = useState("");
  const search = useAction(() => api.post<SearchHit[]>("/search", { query: q, extension: ext || null }));
  const index = useAction((folder: string) => api.post<Task>("/documents/index", { folder }), { refresh: ["/tasks"], then: (t) => go("runs", t.id) });
  const forget = useAction((id: number) => api.del(`/documents/${id}`), { refresh: ["/documents"], done: "Removed from the index. The file itself was not touched." });
  const add = async () => {
    const f = await pickFolder();
    if (!f) return;
    await api.post("/permissions", { resource_type: "folder", resource: f, capability: "read" });
    return api.post<Task>("/documents/index", { folder: f });
  };
  const addFolder = useAction(add, { refresh: ["/permissions", "/tasks"], then: (t) => t && go("runs", t.id) });
  const folders = [...new Set(perms?.grants.filter((g) => g.resource_type === "folder").map((g) => g.resource))];
  const docs = data?.documents ?? [];
  const exts = [...new Set(docs.map((d) => d.metadata.extension))].sort();
  const flagged = docs.filter((d) => d.flagged).length;
  return (
    <Page title="Documents" intro="Search inside folders you choose. The index stays on this computer." action={<Button variant={docs.length ? "default" : "primary"} disabled={addFolder.isPending} onClick={() => addFolder.mutate()}><FolderPlus />Index a folder</Button>}>
      {docs.length === 0 ? (
        <Empty title="No documents are indexed yet">
          <p>Choose a folder with PDFs, Word, PowerPoint, Excel or text files.</p>
          {folders.length > 0 && <div className="mt-4 flex flex-wrap gap-2">{folders.map((f) => <Button key={f} onClick={() => index.mutate(f)}>Index {fileName(f)}</Button>)}</div>}
        </Empty>
      ) : (
        <>
          <form className="mb-8 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (q.trim()) search.mutate(); }}>
            <Input type="search" aria-label="Search documents" placeholder="What are you looking for?" value={q} onChange={(e) => setQ(e.target.value)} className="min-w-52 flex-1" />
            <Select aria-label="File type" value={ext} onChange={(e) => setExt(e.target.value)} className="w-36"><option value="">All types</option>{exts.map((e) => <option key={e}>{e}</option>)}</Select>
            <Button type="submit" variant="primary" disabled={!q.trim() || search.isPending}>Search</Button>
          </form>
          {search.data && <Section title={search.data.length ? `${search.data.length} passages` : "Nothing matched"}><More items={search.data} show={6}>{(h) => <Hit hit={h} />}</More></Section>}
          {flagged > 0 && <div className="mb-6"><Notice>{flagged} {flagged === 1 ? "document contains" : "documents contain"} text that looks like instructions to an AI. IntentOS treats document text as information only, and leaves those passages out of summaries.</Notice></div>}
          <Section title={`${docs.length} documents`} action={<div className="flex flex-wrap gap-2">{folders.map((f) => <Button key={f} size="sm" onClick={() => index.mutate(f)} title={f}><RefreshCw />Update {fileName(f)}</Button>)}</div>}>
            <More items={docs} show={12}>{(d) => (
              <div className="flex items-center gap-2"><div className="min-w-0 flex-1"><FileLine path={d.path} note={`${d.metadata.words.toLocaleString()} words, ${ago(d.indexed_at)}`} /></div>
                <Button variant="quiet" size="icon" aria-label={`Remove ${d.metadata.name} from the index`} onClick={() => forget.mutate(d.id)}><Trash2 /></Button></div>)}</More>
          </Section>
          {(data?.duplicates.length ?? 0) > 0 && <Section title="Identical documents"><More items={data!.duplicates} show={5}>{(g) => <>{g.map((p) => <FileLine key={p} path={p} />)}</>}</More></Section>}
        </>)}
    </Page>
  );
}
