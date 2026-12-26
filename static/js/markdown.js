// 发布说明只支持常用 Markdown。标签由本地代码选择，远程内容一律作为文本写入。
function renderReleaseMarkdown(markdown) {
  const fragment = document.createDocumentFragment();
  const source = String(markdown ?? "").replace(/\r\n?/g, "\n");
  function add(parent, tag) {
    const element = document.createElement(tag);
    parent.append(element);
    return element;
  }

  // 异常长的说明保留全文，避免大量标记或换行一次生成过多 DOM 节点。
  if (source.length > 128 * 1024 || source.split("\n", 2001).length > 2000) {
    add(fragment, "pre").textContent = source;
    return fragment;
  }
  let tokensLeft = 2000;

  function link(parent, label, url) {
    if (/^https?:\/\/[^/]/i.test(url) && !/[\s\\\u0000-\u001f\u007f]/.test(url)) {
      try {
        const parsed = new URL(url);
        if (!parsed.username && !parsed.password) {
          const a = add(parent, "a");
          a.href = parsed.href;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = label || parsed.href;
          return;
        }
      } catch { /* 无效地址只保留文字。 */ }
    }
    parent.append(label);
  }

  // 行内代码优先于强调。链接只解析一层括号，图片只保留替代文字。
  const tokens = new RegExp([
    /`([^`]+)`/,
    /(!?)\[([^\[\]]*)\]\(([^()\s]*(?:\([^()\s]*\)[^()\s]*)*)(?:\s+"[^"]*")?\)/,
    /\*\*([^*]+)\*\*|(?<!\w)__([^_]+)__(?!\w)/,
    /\*([^*]+)\*|(?<!\w)_([^_]+)_(?!\w)/,
    /https?:\/\/[^\s<>"`，。；！？、）】]+/,
  ].map(pattern => pattern.source).join("|"), "gi");
  function inline(parent, text, depth = 0) {
    let pos = 0;
    for (const match of text.matchAll(tokens)) {
      if (tokensLeft-- <= 0 || depth >= 3) break;
      if (match.index > pos) parent.append(text.slice(pos, match.index));
      const [raw, code, image, label, href, bold, strong, italic, emphasis] = match;
      if (code) add(parent, "code").textContent = code;
      else if (image) parent.append(label);
      else if (href !== undefined) link(parent, label, href);
      else if (bold || strong) inline(add(parent, "strong"), bold || strong, depth + 1);
      else if (italic || emphasis) inline(add(parent, "em"), italic || emphasis, depth + 1);
      else {
        let end = raw.length;
        while (end && ".,;:!?".includes(raw[end - 1])) end--;
        if (raw[end - 1] === ")" && !raw.includes("(")) end--;
        const url = raw.slice(0, end);
        link(parent, url, url);
        if (raw.length > url.length) parent.append(raw.slice(url.length));
      }
      pos = match.index + raw.length;
    }
    if (pos < text.length) parent.append(text.slice(pos));
  }

  const lines = source.split("\n");
  let paragraph = null;
  let list = null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    const item = /^(?:[-+*]|(\d{1,9})[.)])\s+(.+)$/.exec(line);
    if (item) {
      paragraph = null;
      const type = item[1] ? "ol" : "ul";
      if (list?.localName !== type) {
        list = add(fragment, type);
        if (item[1]) list.start = Number(item[1]);
      }
      inline(add(list, "li"), item[2]);
      continue;
    }
    list = null;
    const fence = /^(`{3,}|~{3,})/.exec(line);
    const heading = /^(#{1,6})\s+(.+)$/.exec(line);
    if (fence) {
      const start = ++i;
      const end = new RegExp("^" + fence[1][0] + "{" + fence[1].length + ",}$");
      while (i < lines.length && !end.test(lines[i].trim())) i++;
      add(add(fragment, "pre"), "code").textContent = lines.slice(start, i).join("\n");
    } else if (heading) {
      inline(add(fragment, "h" + heading[1].length), heading[2]);
    } else if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(line)) {
      add(fragment, "hr");
    } else if (line) {
      const quote = line.startsWith(">");
      const tag = quote ? "blockquote" : "p";
      if (paragraph?.localName === tag) add(paragraph, "br");
      else paragraph = add(fragment, tag);
      inline(paragraph, quote ? line.slice(1).trimStart() : line);
      continue;
    }
    paragraph = null;
  }
  return fragment;
}
