import type { ReactNode } from "react";

/** The small part of Markdown that notes and summaries use. Text is never treated as HTML. */
export function Markdown({ text }: { text: string }) {
  const out: ReactNode[] = [];
  let list: string[] = [];
  const inline = (s: string) => s.split(/(\*\*[^*]+\*\*)/).map((p, i) => (p.startsWith("**") && p.endsWith("**") && p.length > 4 ? <strong key={i}>{p.slice(2, -2)}</strong> : p));
  const flush = () => {
    if (list.length) out.push(<ul key={out.length} className="list-disc space-y-1 pl-5 marker:text-faint">{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>);
    list = [];
  };
  for (const line of text.split("\n")) {
    const item = /^\s*[-*] (.*)/.exec(line);
    if (item) { list.push(item[1]); continue; }
    flush();
    const head = /^(#{1,4}) (.*)/.exec(line);
    if (head) out.push(<h4 key={out.length} className={`font-display font-semibold ${head[1].length === 1 ? "text-lg" : ""} pt-2`}>{head[2]}</h4>);
    else if (line.trim()) out.push(<p key={out.length}>{inline(line)}</p>);
  }
  flush();
  return <div className="max-w-[72ch] space-y-2 break-words">{out}</div>;
}
