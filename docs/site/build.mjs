import { spawnSync } from "node:child_process";
import {
  lstatSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmdirSync,
  rmSync,
  unlinkSync,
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
const locales = ["", "ja"];
const fonts = [
  "LINESeedKR-Rg.woff2",
  "LINESeedKR-Bd.woff2",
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

function documentationSlugs(locale, sourceFiles) {
  const source = locale
    ? join(site, "i18n", locale, "docusaurus-plugin-content-docs", "current")
    : join(site, "docs");
  const slugs = new Set();
  for (const file of sourceFiles) {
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

function validateIndex(directory, locale, text, slugs) {
  const prefix = locale ? `/${locale}/` : "/";
  const links = new Set();
  for (const [, href] of text.matchAll(/^- \[(?:\\.|[^\]])+\]\(([^)\s]+)\)/gm)) {
    if (!href.startsWith(prefix) ||
        (!locale && locales.slice(1).some((other) => href.startsWith(`/${other}/`)))) {
      throw new Error(`Documentation index links outside its locale: ${href}`);
    }
    const path = href.slice(prefix.length);
    if (!/^(?:[\w-]+\/)*[\w-]+\.md$/.test(path)) {
      throw new Error(`Unexpected documentation index link: ${href}`);
    }
    assertNonemptyFile(join(directory, locale, path));
    links.add(href);
  }
  for (const slug of slugs) {
    const href = `${prefix}${slug}.md`;
    if (!links.has(href)) {
      throw new Error(`Missing documentation index link: ${href}`);
    }
  }
}

function validate(directory, normalize = false) {
  assertPlainTree(directory);
  const sourceFiles = readdirSync(join(site, "docs"), { recursive: true })
    .filter((path) => /\.mdx?$/.test(path));
  if (!sourceFiles.length) throw new Error("No documentation sources found");
  const headingIdsByLocale = new Map();
  let defaultSlugs = null;
  for (const locale of locales) {
    const slugs = documentationSlugs(locale, sourceFiles);
    if (!defaultSlugs) defaultSlugs = slugs;
    const headingIds = new Map();
    headingIdsByLocale.set(locale, headingIds);
    for (const page of pages) assertNonemptyFile(join(directory, locale, page));
    for (const slug of slugs) {
      const htmlPath = join(directory, locale, slug, "index.html");
      assertNonemptyFile(htmlPath);
      const html = readFileSync(htmlPath, "utf8");
      if (html.includes("{#")) {
        throw new Error(`Raw heading ID syntax leaked into HTML: ${htmlPath}`);
      }
      headingIds.set(
        slug,
        [...html.matchAll(/<h[2-6][^>]*\bid="([^"]+)"/g)].map((match) => match[1]),
      );
      const path = join(directory, locale, `${slug}.md`);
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
      const path = join(directory, locale, textFile);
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
      if (textFile === "llms.txt") validateIndex(directory, locale, normalized, slugs);
    }
  }
  const baseHeadingIds = headingIdsByLocale.get(locales[0]);
  for (const locale of locales.slice(1)) {
    const localeHeadingIds = headingIdsByLocale.get(locale);
    for (const slug of defaultSlugs) {
      const expected = baseHeadingIds.get(slug) || [];
      const actual = localeHeadingIds.get(slug) || [];
      if (expected.length !== actual.length || expected.some((id, index) => id !== actual[index])) {
        throw new Error(
          `Heading ID parity mismatch for ${slug} (${locales[0] || "ko"} vs ${locale}): ` +
          `${JSON.stringify(expected)} !== ${JSON.stringify(actual)}`,
        );
      }
    }
  }
  for (const name of fonts) {
    const original = readFileSync(join(site, "static", "fonts", name));
    const emitted = readFileSync(join(directory, "fonts", name));
    if (!original.equals(emitted)) {
      throw new Error(`Built font asset differs from the vendored source: ${name}`);
    }
  }
}

function removeDuplicateFonts(directory) {
  const duplicate = join(directory, "ja", "fonts");
  if (!lstatSync(duplicate, { throwIfNoEntry: false })?.isDirectory()) return;
  const entries = readdirSync(duplicate, { withFileTypes: true });
  if (entries.length !== fonts.length ||
      !entries.every((entry) => entry.isFile() && fonts.includes(entry.name))) return;
  if (!fonts.every((name) => readFileSync(join(duplicate, name)).equals(
    readFileSync(join(directory, "fonts", name)),
  ))) return;

  const woff2 = fonts.filter((name) => name.endsWith(".woff2"));
  for (const locale of locales) {
    const cssDirectory = join(directory, locale, "assets", "css");
    if (!lstatSync(cssDirectory, { throwIfNoEntry: false })?.isDirectory()) return;
    const prefix = locale ? `${locale}/` : "";
    const cssBase = new URL(`/${prefix}assets/css/`, buildOrigin);
    const paths = new Set();
    for (const file of readdirSync(cssDirectory).filter((name) => name.endsWith(".css"))) {
      const css = readFileSync(join(cssDirectory, file), "utf8");
      for (const [, url] of css.matchAll(/url\(\s*["']?([^"'\s)]+)["']?\s*\)/gi)) {
        const target = new URL(url, cssBase);
        if (target.origin === cssBase.origin) paths.add(target.pathname);
      }
    }
    if ([...paths].some((path) => path.startsWith("/ja/fonts/"))) return;
    if (!woff2.every((name) => paths.has(`/fonts/${name}`))) return;
  }

  for (const name of fonts) unlinkSync(join(duplicate, name));
  rmdirSync(duplicate);
}

function build() {
  mkdirSync(stage);
  const output = join(stage, "site");
  const backup = join(stage, "previous");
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
    removeDuplicateFonts(output);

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
