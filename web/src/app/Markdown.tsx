import { memo, useRef, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import "./markdown.css";

const URL_RE = /https?:\/\/[^\s<>"'`\\]+/g;
const plugins = [remarkGfm, remarkBreaks];

// Slack writes links as <url|label>; the rest is Markdown already.
export const slackLinks = (text: string) =>
  text.replace(/<(https?:\/\/[^|>\s]+)\|([^>\n]+)>/g, (_, url: string, label: string) => `[${label.replace(/[[\]]/g, "\\$&")}](<${url}>)`);

function Link({ href, children }: { href?: string; children?: React.ReactNode }) {
  if (!href) return <>{children}</>;
  if (href.startsWith("#/")) return <a href={href}>{children}</a>;
  // Agents name files as links (src/app.ts): there is nothing to open for those here.
  if (!/^(https?|mailto):/i.test(href)) return <code>{children}</code>;
  return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
}

export function CopyButton({ text, label = "Copy" }: { text: () => string; label?: string }) {
  const [state, setState] = useState<"" | "Copied" | "Couldn't copy">("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text());
      setState("Copied");
    } catch {
      setState("Couldn't copy"); // no permission, or not a secure page
    }
    window.setTimeout(() => setState(""), 1500);
  };
  return <button type="button" className="copy" onClick={() => void copy()}>{state || label}</button>;
}

function Code({ children }: { children?: React.ReactNode }) {
  const pre = useRef<HTMLPreElement>(null);
  return <div className="md-code"><pre ref={pre}>{children}</pre><CopyButton text={() => pre.current?.textContent?.replace(/\n$/, "") || ""} /></div>;
}

const components: Components = {
  pre: ({ children }) => <Code>{children}</Code>,
  a: ({ href, children }) => <Link href={href}>{children}</Link>,
  // A link, not the picture: loading one tells its server that you read this.
  img: ({ src, alt }) => <Link href={typeof src === "string" ? src : undefined}>{alt || "image"}</Link>,
  table: ({ children }) => <div className="md-table"><table>{children}</table></div>,
};

// What a person or an agent wrote, drawn as Markdown. HTML in it stays text (react-markdown's default).
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return <div className="md"><ReactMarkdown remarkPlugins={plugins} components={components}>{slackLinks(text)}</ReactMarkdown></div>;
});

// Plain output (a command's, a file's) kept as it is, with its web addresses clickable.
export function Linkify({ text }: { text: string }) {
  const out: React.ReactNode[] = [];
  let at = 0;
  for (const m of text.matchAll(URL_RE)) {
    let url = m[0].replace(/[.,;:!?\]}]+$/, "");
    if (url.endsWith(")") && !url.includes("(")) url = url.replace(/\)+[.,;:!?]*$/, "");
    out.push(text.slice(at, m.index), <a key={m.index} href={url} target="_blank" rel="noreferrer">{url}</a>);
    at = m.index + url.length;
  }
  out.push(text.slice(at));
  return <>{out}</>;
}
