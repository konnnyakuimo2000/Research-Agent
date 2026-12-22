// UI text (docs/oss_webui_design.md 7). Every string the shared UI shows comes from a dictionary here.
// - English is the default; Japanese ships with it. The language is the one saved in Settings › Display,
//   otherwise the browser's language (ja* → Japanese, anything else → English)
// - en.ts is the source of the keys; ja.ts must have the same keys (the type checker enforces it)
// - Agent-specific views (extensions/) keep their own text
import en from "./en.ts";
import ja from "./ja.ts";

export type Key = keyof typeof en;
export type Lang = "en" | "ja";
export const LANGS: [Lang, string][] = [["en", "English"], ["ja", "日本語"]];
const DICTS: Record<Lang, Record<Key, string>> = { en, ja };
const SAVED = "lang";

function detect(): Lang {
  try {
    const saved = localStorage.getItem(SAVED);
    if (saved === "en" || saved === "ja") return saved;
  } catch (e) { /* no storage: use the browser's language */ }
  return (globalThis.navigator?.language || "").toLowerCase().startsWith("ja") ? "ja" : "en";
}
let current: Lang = detect();

export const lang = (): Lang => current;
/** BCP 47 locale for dates and numbers */
export const locale = (): string => (current === "ja" ? "ja-JP" : "en-US");

/** The text for a key, with {name} placeholders filled in */
export function t(key: Key, params?: Record<string, string | number>): string {
  const s = DICTS[current][key] ?? en[key] ?? key;
  return params ? s.replace(/\{(\w+)\}/g, (_, k: string) => (k in params ? String(params[k]) : `{${k}}`)) : s;
}

/** Change the language and reload (every view is rebuilt in the new language) */
export function setLang(l: Lang, reload = true): void {
  try { localStorage.setItem(SAVED, l); } catch (e) { /* not saved: this page only */ }
  current = l;
  if (reload) location.reload();
}

/** Fill static markup: data-i18n="key" sets the text, data-i18n-attr="title:key;aria-label:key" sets attributes */
export function translate(root: ParentNode = document): void {
  root.querySelectorAll<HTMLElement>("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n as Key); });
  root.querySelectorAll<HTMLElement>("[data-i18n-attr]").forEach((el) => {
    el.dataset.i18nAttr!.split(";").forEach((pair) => {
      const [attr, key] = pair.split(":").map((x) => x.trim());
      if (attr && key) el.setAttribute(attr, t(key as Key));
    });
  });
  if (root === document) document.documentElement.lang = current;
}
