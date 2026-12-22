// パネル（views/panels.ts）: op の動きと、9 つの部品の描き方
import { describe, expect, it, beforeEach } from "vitest";

let P: typeof import("./panels.ts");
beforeEach(async () => {
  document.body.innerHTML = `<aside id="drawer"><h3 id="dTitle"></h3><button id="dClose"></button><div id="dBody"></div></aside><div id="panels"></div>`;
  P = await import("./panels.ts");
});

const ev = (data: Record<string, unknown>) => ({ type: "panel", ...data });

describe("panels", () => {
  it("set, append, upsert, remove and clear change the items", () => {
    const s = new P.PanelStore();
    s.apply(ev({ id: "src", widget: "table", title: "Sources", key: "url", rows: [{ url: "a", title: "A" }] }));
    s.apply(ev({ id: "src", op: "append", rows: [{ url: "b", title: "B" }] }));
    s.apply(ev({ id: "src", op: "upsert", rows: [{ url: "a", status: "done" }, { url: "c", title: "C" }] }));
    expect(s.get("src")!.items).toEqual([{ url: "a", title: "A", status: "done" }, { url: "b", title: "B" }, { url: "c", title: "C" }]);
    s.apply(ev({ id: "src", op: "remove", keys: ["b"] }));
    expect(s.get("src")!.items.map((r) => r.url)).toEqual(["a", "c"]);
    s.apply(ev({ id: "src", op: "set", rows: [{ url: "z" }] }));
    expect(s.get("src")!.items).toEqual([{ url: "z" }]);
    s.apply(ev({ id: "src", op: "clear" }));
    expect(s.get("src")!.items).toEqual([]);
    expect(s.get("src")!.title).toBe("Sources");
  });

  it("ignores unknown widgets and keeps the declared order", () => {
    const s = new P.PanelStore([{ id: "b", title: "B", widget: "list" }, { id: "a", title: "A", widget: "kv" }]);
    expect(s.apply(ev({ id: "x", widget: "chart" }))).toBe(false);
    s.apply(ev({ id: "a", widget: "kv", items: [{ label: "k", value: 1 }] }));
    expect(s.list().map((p) => p.id)).toEqual(["b", "a"]);
  });

  it("collects artifacts in an Outputs panel", () => {
    const s = new P.PanelStore();
    expect(s.list()).toEqual([]);
    s.apply({ type: "artifact", id: "t1", title: "Table", media_type: "text/csv", data: "a,b\n1,2" });
    expect(s.list()[0].items[0]).toMatchObject({ id: "t1", title: "Table", sub: "text/csv" });
    expect(P.artifactHtml(s.list()[0].items[0].artifact)).toContain("<td>1</td>");
    expect(P.artifactHtml({ media_type: "application/json", data: { a: 1 } })).toContain("&quot;a&quot;");
  });

  it("draws all nine widgets", () => {
    const s = new P.PanelStore();
    const draw = (data: Record<string, unknown>) => { s.apply(ev(data)); return P.widgetHtml(s.get(String(data.id))!); };
    expect(draw({ id: "m", widget: "markdown", text: "**bold**" })).toContain("<strong>bold</strong>");
    expect(draw({ id: "k", widget: "kv", items: [{ label: "Pages", value: 12 }] })).toContain("<dt>Pages</dt>");
    expect(draw({ id: "n", widget: "metrics", items: [{ label: "Cost", value: 3, unit: "USD", max: 10 }] })).toContain("width:30.0%");
    expect(draw({ id: "p", widget: "progress", value: 1, max: 4, label: "Steps" })).toContain("1 / 4");
    expect(draw({ id: "t", widget: "table", columns: [{ id: "u", title: "URL", format: "link" }], rows: [{ u: "https://x.org/a" }] })).toContain('href="https://x.org/a"');
    expect(draw({ id: "l", widget: "list", items: [{ id: "1", title: "Plan", status: "running", badge: "2/5" }] })).toContain('class="pst running"');
    const tree = draw({ id: "tr", widget: "tree", nodes: [{ id: "r", label: "Root" }, { id: "c", parent: "r", label: "Child" }] });
    expect(tree.indexOf("Child")).toBeGreaterThan(tree.indexOf("Root"));
    expect(tree).toMatch(/Root.*<ul>.*Child/s);
    expect(draw({ id: "g", widget: "graph", nodes: [{ id: "a" }, { id: "b" }], edges: [["a", "b"]] })).toContain("<path");
    expect(draw({ id: "i", widget: "images", items: [{ src: "https://x.org/a.png", caption: "A" }] })).toContain("<figcaption>A</figcaption>");
  });

  it("escapes what agents send", () => {
    const s = new P.PanelStore();
    s.apply(ev({ id: "l", widget: "list", items: [{ title: "<img src=x onerror=alert(1)>" }] }));
    expect(P.widgetHtml(s.get("l")!)).not.toContain("<img");
  });

  it("shows tabs and item details in the view", () => {
    let tabs = 0;
    const v = new P.PanelsView(document.getElementById("panels")!, [], () => tabs++);
    v.on(ev({ id: "l", widget: "list", title: "Plan", items: [{ id: "1", title: "Step", details: { kv: [{ label: "Took", value: "3 s" }] } }] }));
    expect(tabs).toBe(1);
    expect(v.tabs()).toEqual([{ id: "l", title: "Plan" }]);
    (document.querySelector("[data-pi]") as HTMLElement).click();
    expect(document.getElementById("dBody")!.innerHTML).toContain("<dt>Took</dt>");
  });
});
