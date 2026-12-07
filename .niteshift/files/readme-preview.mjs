// Dev preview of README.md styled like a GitHub profile page.
// Dependencies are installed by .niteshift/setup into /opt/readme-preview.
import { createServer } from "node:http";
import { readFile, stat } from "node:fs/promises";
import { extname, resolve, sep } from "node:path";

const DEPS = process.env.README_PREVIEW_DEPS || "/opt/readme-preview/node_modules";
const ROOT = process.cwd();
const README = resolve(ROOT, "README.md");
// Files the README references by relative path (assets/*.svg and friends).
const TYPES = { ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp" };
const PORT = Number(process.env.PORT || 3000);

const { marked } = await import(`${DEPS}/marked/lib/marked.esm.js`);
marked.setOptions({ gfm: true });

const css = {
  dark: await readFile(`${DEPS}/github-markdown-css/github-markdown-dark.css`, "utf8"),
  light: await readFile(`${DEPS}/github-markdown-css/github-markdown-light.css`, "utf8"),
};
const bg = { dark: "#0d1117", light: "#ffffff" };

const page = (body, theme, mtime) => `<!doctype html>
<html lang="en" data-theme="${theme}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>README preview — yethikrishna</title>
<style>${css[theme]}
body { margin: 0; background: ${bg[theme]}; }
.markdown-body { box-sizing: border-box; max-width: 894px; margin: 0 auto; padding: 24px; }
.bar { max-width: 894px; margin: 0 auto; padding: 8px 24px 0; font: 12px ui-monospace, monospace; color: #8b949e; }
.bar a { color: #58a6ff; }
</style>
</head>
<body>
<div class="bar">README.md preview · <a href="?theme=${theme === "dark" ? "light" : "dark"}">${theme === "dark" ? "light" : "dark"} theme</a></div>
<article class="markdown-body">${body}</article>
<script>
// Reload when README.md changes on disk.
const seen = ${JSON.stringify(mtime)};
setInterval(async () => {
  try {
    const r = await fetch("/__mtime", { cache: "no-store" });
    if ((await r.text()) !== seen) location.reload();
  } catch {}
}, 1000);
</script>
</body>
</html>`;

createServer(async (req, res) => {
  const url = new URL(req.url, "http://localhost");
  try {
    const assets = await stat(resolve(ROOT, "assets")).then((s) => s.mtimeMs, () => 0);
    const mtime = `${(await stat(README)).mtimeMs}-${assets}`;
    if (url.pathname === "/__mtime") {
      res.writeHead(200, { "content-type": "text/plain", "cache-control": "no-store" });
      return res.end(mtime);
    }
    if (url.pathname !== "/") {
      const file = resolve(ROOT, "." + decodeURIComponent(url.pathname));
      const type = TYPES[extname(file).toLowerCase()];
      if (!type || !file.startsWith(ROOT + sep)) {
        res.writeHead(404, { "content-type": "text/plain" });
        return res.end("not found");
      }
      const data = await readFile(file).catch(() => null);
      if (!data) {
        res.writeHead(404, { "content-type": "text/plain" });
        return res.end("not found");
      }
      res.writeHead(200, { "content-type": type, "cache-control": "no-store" });
      return res.end(data);
    }
    const theme = url.searchParams.get("theme") === "light" ? "light" : "dark";
    const html = marked.parse(await readFile(README, "utf8"));
    res.writeHead(200, { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" });
    res.end(page(html, theme, mtime));
  } catch (err) {
    res.writeHead(500, { "content-type": "text/plain" });
    res.end(`Failed to render README.md: ${err.message}`);
  }
}).listen(PORT, () => console.log(`README preview on http://localhost:${PORT}`));
