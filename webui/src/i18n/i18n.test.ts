// 辞書: 英語と日本語のキーがそろっていること・差し込み・言語の決め方
import { describe, expect, it } from "vitest";
import en from "./en.ts";
import ja from "./ja.ts";
import { lang, setLang, t } from "./index.ts";

describe("i18n", () => {
  it("has the same keys in every language", () => {
    expect(Object.keys(ja).sort()).toEqual(Object.keys(en).sort());
  });
  it("fills placeholders", () => {
    expect(t("model.calls", { n: 3 })).toBe("3 回");
    expect(en["model.calls"].replace("{n}", "3")).toBe("3 calls");
  });
  it("uses the saved language", () => {
    expect(lang()).toBe("ja");
  });
  it("shows English when English is chosen", () => {
    setLang("en", false);
    try { expect(t("model.calls", { n: 3 })).toBe("3 calls"); expect(lang()).toBe("en"); }
    finally { setLang("ja", false); }
  });
  it("has no empty strings", () => {
    for (const [k, v] of Object.entries(en)) if (!v.trim()) throw new Error(`empty en ${k}`);
  });
});
