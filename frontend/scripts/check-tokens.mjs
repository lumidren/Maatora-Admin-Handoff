// npm run check:tokens (tasks/T001, engineering/design-system/usage.md rule 1)
// Fails when frontend/src uses a raw colour or size instead of a token:
// #hex, rgb()/hsl(), px values, or arbitrary Tailwind value classes like w-[37px].
// src/styles/tokens.css is the one place raw values are allowed.
// Arbitrary *variants* such as data-[state=open]: are selectors, not values, so they pass.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const RULES = [
  {
    name: "raw #hex colour",
    re: /(?<![\w&/])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b/g,
  },
  { name: "raw rgb()/hsl() colour", re: /\b(?:rgba?|hsla?)\(/g },
  { name: "raw px value", re: /(?<![\w-])\d+(?:\.\d+)?px\b/g },
  {
    name: "arbitrary Tailwind value class",
    re: /(?<![\w-])(?!(?:data|aria|group-data|peer-data|group-aria|peer-aria|has|supports|not|nth)-\[)[a-z][a-z0-9-]*-\[[^\]\s]+\]/g,
  },
];

export function findViolations(text) {
  const found = [];
  const lines = text.split(/\r?\n/);
  lines.forEach((line, i) => {
    for (const rule of RULES) {
      rule.re.lastIndex = 0;
      for (const m of line.matchAll(rule.re)) {
        found.push({ line: i + 1, rule: rule.name, match: m[0] });
      }
    }
  });
  return found;
}

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.(tsx?|css)$/.test(name)) out.push(full);
  }
  return out;
}

const isMain = process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1];
if (isMain) {
  const root = join(fileURLToPath(new URL("..", import.meta.url)), "src");
  const skip = join("styles", "tokens.css");
  let count = 0;
  for (const file of walk(root)) {
    const rel = relative(root, file);
    if (rel === skip || rel.split(sep).includes("test")) continue;
    for (const v of findViolations(readFileSync(file, "utf8"))) {
      console.error(`src/${rel.split(sep).join("/")}:${v.line}  ${v.rule}: ${v.match}`);
      count++;
    }
  }
  if (count) {
    console.error(`\ncheck:tokens failed: ${count} raw value(s). Use a token from tokens.css.`);
    process.exit(1);
  }
  console.log("check:tokens passed: no raw colours or sizes outside src/styles/tokens.css.");
}
