// node --test tests/markdown.test.js
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

// 只模拟渲染器需要的 DOM。innerHTML 没有可写接口，意外使用将直接失败。
function node(localName) {
  return {
    localName,
    children: [],
    append(...items) { this.children.push(...items); },
    set textContent(value) { this.children = [value]; },
    get textContent() { return this.children.map(item => item.textContent ?? item).join(""); },
    set innerHTML(_) { throw new Error("Unexpected HTML rendering"); },
  };
}
const context = vm.createContext({
  URL,
  document: { createDocumentFragment: () => node("#fragment"), createElement: node },
});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/js/markdown.js"), "utf8"), context);
const render = context.renderReleaseMarkdown;
function find(root, tag) {
  if (typeof root === "string") return [];
  return [...(root.localName === tag ? [root] : []), ...root.children.flatMap(child => find(child, tag))];
}

test("按段落、列表和引用渲染更新说明，保留标题、强调和代码", () => {
  const doc = render("## 新增功能\r\n\r\n- **设置** 中的 `VERSION`\r\n- *更新* 说明\r\n" +
    "3. 更新代码\n4. 重启\n\n---\n> __提示__\n> _请备份_\n\n安装\n完成");
  assert.deepEqual(doc.children.map(el => el.localName), ["h2", "ul", "ol", "hr", "blockquote", "p"]);
  assert.equal(find(doc, "ol")[0].start, 3);
  assert.equal(find(doc, "li").length, 4);
  assert.deepEqual(find(doc, "strong").map(el => el.textContent), ["设置", "提示"]);
  assert.deepEqual(find(doc, "em").map(el => el.textContent), ["更新", "请备份"]);
  assert.equal(find(doc, "code")[0].textContent, "VERSION");
  assert.equal(find(doc, "br").length, 2);
});

test("支持 Markdown 链接、GitHub 自动生成的纯网址和中文标点", () => {
  const doc = render('[提交](https://github.com/user/repo/commit/12 "查看")\n' +
    '**Full Changelog**: https://github.com/user/repo/compare/v1.0.0...v1.2.0。\n' +
    '[说明](http://example.org/docs_(zh))');
  const links = find(doc, "a");
  assert.deepEqual(links.map(el => el.href), [
    "https://github.com/user/repo/commit/12",
    "https://github.com/user/repo/compare/v1.0.0...v1.2.0",
    "http://example.org/docs_(zh)",
  ]);
  assert.equal(links[0].textContent, "提交");
  assert(links.every(el => el.target === "_blank" && el.rel === "noopener noreferrer"));
});

test("HTML 作为文字，图片不请求资源，不安全和无效链接不能点击", () => {
  const raw = '<script>alert("x")</script><img src=x onerror="alert(1)">';
  const doc = render(raw + "\n![截图](https://example.org/notice.png)\n" +
    "[1](javascript:alert(1)) [2](data:text/html,test) [3](//example.org)\n" +
    "[4](https://example.org@invalid.test/) [5](https://%) [6](/api/config)");
  assert(doc.textContent.includes(raw));
  assert(doc.textContent.includes("截图"));
  for (const tag of ["a", "script", "img", "iframe"]) assert.equal(find(doc, tag).length, 0);
});

test("行内和围栏代码不会继续解析内容，未闭合围栏保留余下文字", () => {
  const doc = render("`https://example.org`\n```sh\n  **bold**\n[link](https://example.org)\n```\n~~~\n# title");
  assert.deepEqual(find(doc, "code").map(el => el.textContent),
    ["https://example.org", "  **bold**\n[link](https://example.org)", "# title"]);
  assert.equal(find(doc, "pre").length, 2);
  assert.equal(find(doc, "a").length, 0);
});

test("不完整的标记不会丢失，超长说明回退为纯文本", () => {
  const partial = "[".repeat(50000) + "未闭合的 `code";
  assert.equal(render(partial).textContent, partial);
  const large = "- 更新\n".repeat(2500);
  const doc = render(large);
  assert.equal(doc.children.length, 1);
  assert.equal(doc.textContent, large);
  assert.equal(render("").textContent, "");
});
