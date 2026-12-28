import { Marked } from "marked";
import { guides } from "#lib/guides.ts";

export const GITHUB = "https://github.com/rohitjg13/ropaca/blob/main/";

const texts = import.meta.glob<string>(
  ["../../../docs/*.md", "../../../SAFETY.md", "../../../ros/README.md", "../../../lerobot_robot_ropaca/README.md"],
  { query: "?raw", import: "default", eager: true },
);
const pictures = import.meta.glob<string>("../../../docs/assets/*.png", {
  query: "?url",
  import: "default",
  eager: true,
});

function find(files: Record<string, string>, file: string): string {
  const found = files[`../../../${file}`];
  if (found === undefined) throw new Error(`The website doesn't know the file ${file}`);
  return found;
}

const escape = (text: string) =>
  text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");

/** The place in the repository that a link in `file` points at, or nothing if it leads elsewhere. */
function inRepository(href: string, file: string): URL | undefined {
  if (/^([a-z][a-z\d+.-]*:|\/\/|#)/i.test(href)) return undefined;
  return new URL(href, `file:///${file}`);
}

function link(href: string, file: string): string {
  const url = inRepository(href, file);
  if (!url && !/^(https?:|mailto:|#)/i.test(href)) throw new Error(`${file} has a strange link: ${href}`);
  if (!url) return href;
  const path = url.pathname.slice(1);
  const guide = guides.find((each) => each.file === path);
  return (guide ? `/docs/${guide.slug}/` : GITHUB + path) + url.hash;
}

function picture(src: string, file: string): string {
  const url = inRepository(src, file);
  if (!url) throw new Error(`${file} shows a picture from elsewhere, which the server's policy forbids: ${src}`);
  return find(pictures, url.pathname.slice(1));
}

/** Of raw HTML, only a picture gets through, and only with these attributes. The rest shows as text. */
function html(text: string, file: string): string {
  if (!/^<img\s[^<>]*>\s*$/.test(text)) return escape(text);
  const given = new Map([...text.matchAll(/\s(src|alt|width|height)="([^"]*)"/g)].map((each) => [each[1], each[2]]));
  given.set("src", picture(given.get("src") ?? "", file));
  // The values keep the character references that they have in the Markdown, and can't contain a quote.
  return `<img ${[...given].map(([name, value]) => `${name}="${value}"`).join(" ")}>\n`;
}

export function titleOf(file: string): string {
  const title = /^# (.+)$/m.exec(find(texts, file))?.[1];
  if (!title) throw new Error(`${file} has no title`);
  return title;
}

export function render(file: string) {
  const sections: { id: string; name: string }[] = [];
  const ids = new Set<string>();

  /** The same name that GitHub gives a heading, so that links work in both places. */
  function name(heading: string): string {
    const base = heading.toLowerCase().replace(/[^\p{L}\p{N}_ -]/gu, "").replaceAll(" ", "-");
    let id = base;
    for (let again = 1; ids.has(id); again++) id = `${base}-${again}`;
    ids.add(id);
    return id;
  }

  const marked = new Marked({
    walkTokens(token) {
      if (token.type === "link") token.href = link(token.href, file);
      if (token.type === "image") token.href = picture(token.href, file);
    },
    renderer: {
      html: ({ text }) => html(text, file),
      heading({ depth, text, tokens }) {
        const inner = this.parser.parseInline(tokens);
        if (depth === 1) return `<h1>${inner}</h1>\n`;
        const id = name(text);
        if (depth === 2) sections.push({ id, name: inner });
        return `<h${depth} id="${id}"><a href="#${id}">${inner}</a></h${depth}>\n`;
      },
      // Both can be wider than a phone. `tabindex` lets people scroll them with the keyboard.
      code: ({ text }) => `<pre tabindex="0"><code>${escape(text)}\n</code></pre>\n`,
      table(token) {
        const row = (cells: typeof token.header, tag: string) =>
          `<tr>${cells.map((cell) => `<${tag}>${this.parser.parseInline(cell.tokens)}</${tag}>`).join("")}</tr>\n`;
        // Markdown can't leave out the headings of a table, only leave them empty.
        const head = token.header.some((cell) => cell.text) ? `<thead>${row(token.header, "th")}</thead>` : "";
        const body = token.rows.map((cells) => row(cells, "td")).join("");
        return `<div class="wide" tabindex="0"><table>${head}<tbody>${body}</tbody></table></div>\n`;
      },
    },
  });
  return { title: titleOf(file), html: marked.parse(find(texts, file), { async: false }), sections };
}
