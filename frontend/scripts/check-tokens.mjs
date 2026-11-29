// Guard for FRONTEND_PLAN §4.2: components use semantic tokens only — no hex colours and no raw
// Tailwind palette colours. Theme preset files (src/styles/themes) are the only place for values.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const root = new URL("../src", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const allowed = [join("styles", "themes")];
const hex = /#[0-9a-fA-F]{3,8}\b/;
const palette =
  /\b(?:bg|text|border|ring|fill|stroke|from|to|via|outline|divide|placeholder|accent|caret|decoration|shadow)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|white|black)(?:-\d{2,3})?\b/;

const problems = [];
function walk(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.(tsx?|css)$/.test(name)) {
      const rel = relative(root, p);
      if (allowed.some((a) => rel.startsWith(a)) || rel.startsWith("test") || rel.endsWith(".d.ts")) continue;
      readFileSync(p, "utf8")
        .split("\n")
        .forEach((line, i) => {
          if (line.includes("token-check-ignore")) return;
          if (hex.test(line) || palette.test(line)) problems.push(`${rel}:${i + 1}: ${line.trim()}`);
        });
    }
  }
}
walk(root);
if (problems.length) {
  console.error("Raw colours found (use semantic tokens):\n" + problems.join("\n"));
  process.exit(1);
}
console.log("Token check passed.");
