import { spawnSync } from "node:child_process";
import {
  existsSync,
  lstatSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import pinReleaseLinks from "./release-links.cjs";

const { stripHeadingIds } = pinReleaseLinks;

const site = fileURLToPath(new URL(".", import.meta.url));
const library = join(site, "..", "..", "library");
const bundle = join(library, "docs-site");
const stage = join(site, ".bundle-build");
const pages = ["index.html", "search/index.html"];
const textFiles = ["llms.txt", "llms-full.txt"];
const fonts = [
  "LINESeedJP-Regular.woff2",
  "LINESeedJP-Bold.woff2",
  "OFL.txt",
  "SOURCES.txt",
];
const policy = JSON.parse(readFileSync(join(library, "figma-profile", "policy.json"), "utf8"));
const buildOrigin = `http://${policy.controlEndpoint.bindHost}`;

function assertPlainTree(directory) {
  if (!lstatSync(directory).isDirectory()) {
    throw new Error(`Expected a regular directory at ${directory}`);
  }
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) {
      assertPlainTree(path);
    } else if (!entry.isFile()) {
      throw new Error(`Unexpected non-regular bundle entry: ${path}`);
    } else if (/\.(?:html|js|css|json)$/.test(entry.name)) {
      const built = readFileSync(path, "utf8");
      if (built.includes(site) || built.includes(site.replaceAll("\\", "\\\\"))) {
        throw new Error(`Documentation bundle contains its source directory: ${entry.name}`);
      }
    }
  }
}

function documentationSlugs() {
  const source = join(site, "docs");
  const files = readdirSync(source, { recursive: true }).filter((path) => /\.mdx?$/.test(path));
  if (!files.length) throw new Error("No documentation sources found");
  const slugs = new Set();
  for (const file of files) {
    const path = join(source, file);
    const markdown = readFileSync(path, "utf8");
    const frontMatter = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/.exec(markdown)?.[1];
    const slug = frontMatter && /^slug:\s*\/([\w-]+(?:\/[\w-]+)*)\s*$/m.exec(frontMatter)?.[1];
    if (!slug || slugs.has(slug)) {
      throw new Error(`Expected a unique absolute documentation slug in ${path}`);
    }
    slugs.add(slug);
  }
  return slugs;
}

function assertNonemptyFile(path) {
  const entry = lstatSync(path, { throwIfNoEntry: false });
  if (!entry?.isFile() || entry.size === 0) {
    throw new Error(`Missing or empty documentation file: ${path}`);
  }
}

function validateIndex(directory, text, slugs) {
  const links = new Set();
  for (const [, href] of text.matchAll(/^- \[(?:\\.|[^\]])+\]\(([^)\s]+)\)/gm)) {
    if (!/^\/(?:[\w-]+\/)*[\w-]+\.md$/.test(href)) {
      throw new Error(`Unexpected documentation index link: ${href}`);
    }
    assertNonemptyFile(join(directory, href));
    links.add(href);
  }
  for (const slug of slugs) {
    const href = `/${slug}.md`;
    if (!links.has(href)) {
      throw new Error(`Missing documentation index link: ${href}`);
    }
  }
}

function validate(directory, normalize = false) {
  assertPlainTree(directory);
  const slugs = documentationSlugs();
  for (const page of pages) assertNonemptyFile(join(directory, page));
  for (const slug of slugs) {
    const htmlPath = join(directory, slug, "index.html");
    assertNonemptyFile(htmlPath);
    if (readFileSync(htmlPath, "utf8").includes("{#")) {
      throw new Error(`Raw heading ID syntax leaked into HTML: ${htmlPath}`);
    }
    const path = join(directory, `${slug}.md`);
    assertNonemptyFile(path);
    const markdown = readFileSync(path, "utf8");
    const normalized = stripHeadingIds(pinReleaseLinks(markdown));
    if (normalized !== markdown) {
      if (!normalize) throw new Error(`Unnormalized link or heading ID: ${path}`);
      writeFileSync(path, normalized);
    }
    if (normalized.includes("{#")) {
      throw new Error(`Raw heading ID syntax leaked into markdown: ${path}`);
    }
  }
  for (const textFile of textFiles) {
    const path = join(directory, textFile);
    const text = readFileSync(path, "utf8");
    const normalized = stripHeadingIds(pinReleaseLinks(text)).replaceAll(`${buildOrigin}/`, "/");
    if (!normalized.trim()) {
      throw new Error(`Empty documentation text: ${path}`);
    }
    if (normalize) {
      writeFileSync(path, normalized);
    } else if (normalized !== text) {
      throw new Error(`Documentation text contains an unnormalized link or heading ID: ${path}`);
    }
    if (normalized.includes("{#")) {
      throw new Error(`Raw heading ID syntax leaked into text: ${path}`);
    }
    if (textFile === "llms.txt") validateIndex(directory, normalized, slugs);
  }
  for (const name of fonts) {
    const original = readFileSync(join(site, "static", "fonts", name));
    const emitted = readFileSync(join(directory, "fonts", name));
    if (!original.equals(emitted)) {
      throw new Error(`Built font asset differs from the vendored source: ${name}`);
    }
  }
}

function build() {
  const output = join(stage, "site");
  const backup = join(stage, "previous");
  // An interrupted build leaves this folder. It holds the only copy of the old bundle if the swap did not finish.
  if (existsSync(backup) && !existsSync(bundle)) renameSync(backup, bundle);
  rmSync(stage, { recursive: true, force: true });
  mkdirSync(stage);
  let restoreFailed = false;
  try {
    const packageRoot = join(site, "node_modules", "@docusaurus", "core");
    const { bin } = JSON.parse(readFileSync(join(packageRoot, "package.json"), "utf8"));
    const cli = join(packageRoot, bin.docusaurus);
    const result = spawnSync(process.execPath, [cli, "build", "--out-dir", output], {
      cwd: site,
      env: { ...process.env, DOCUSAURUS_TELEMETRY_DISABLED: "1" },
      stdio: "inherit",
    });
    if (result.error) throw result.error;
    if (result.status !== 0) {
      throw new Error(`Docusaurus failed (${result.signal ?? result.status})`);
    }
    validate(output, true);

    const existing = lstatSync(bundle, { throwIfNoEntry: false });
    if (existing) {
      if (!existing.isDirectory()) {
        throw new Error(`Expected a regular directory at ${bundle}`);
      }
      renameSync(bundle, backup);
    }
    try {
      renameSync(output, bundle);
    } catch (error) {
      if (existing) {
        try {
          renameSync(backup, bundle);
        } catch (restoreError) {
          restoreFailed = true;
          throw new AggregateError([error, restoreError], `Recover the old bundle at ${backup}`);
        }
      }
      throw error;
    }
  } finally {
    if (!restoreFailed) rmSync(stage, { recursive: true, force: true });
  }
}

const args = process.argv.slice(2);
if (!lstatSync(library).isDirectory()) {
  throw new Error(`Expected a regular directory at ${library}`);
}
if (!args.length) {
  build();
} else if (args.length === 1 && args[0] === "--check") {
  validate(bundle);
} else {
  throw new Error("Usage: node build.mjs [--check]");
}
