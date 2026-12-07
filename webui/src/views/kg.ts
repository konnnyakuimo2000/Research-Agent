// 知識グラフの図（Graph）。調査で分かったことを「実体 ─述語→ 値（主張）」のノードと線で描く
// （docs/research_agent_v2_spec.md 8.2.6）。流れの図と同じ土台（FlowBase）で、ノードは実るように膨らみ、線は伸びる。
//
// 並べ方: 左から「実体 → 述語 → 主張」の 3 列。主張は述語ごとに縦に並べ、述語は主張の真ん中、実体は述語の真ん中に置く。
// 控えの実体（同名の候補・ページに出てきた別の対象）は、実体の列の下に点線で結ぶ。食い違う主張どうしは、右側を回る点線で結ぶ。
// 中身（core/kg.ts）は、V2.0 の kg.update と、拡張の変換（ExtensionDef.kg。research/v1 は extensions/research-v1/kg.ts）から作る
import { esc, host, icon, link, tier } from "../core/util.ts";
import type { Curve } from "../core/util.ts";
import { ctx } from "../core/ctx.ts";
import { active } from "../core/events.ts";
import { KnowledgeGraph } from "../core/kg.ts";
import type { KgClaim } from "../core/kg.ts";
import { FlowBase } from "./flow.ts";
import type { FlowEdge, NodeDef } from "./flow.ts";
import type { Details } from "../panels/details.ts";
import type { UIEvent } from "../types/api.ts";

const COL = { entity: 0, predicate: 300, claim: 560 };
const GAP = 14, GROUP_GAP = 28, STUB_GAP = 46;
const MAX_CHIPS = 4;

const entId = (id: string) => "e:" + id;
const predId = (subject: string, name: string) => "p:" + subject + "|" + name;
const claimId = (id: string) => "c:" + id;

export class KgView extends FlowBase {
  declare g: KnowledgeGraph;
  declare seen: number;                       // 最後に描いた中身の版
  declare evidenceCount: Record<string, number>;
  host(): [string, string] { return ["kg", "kgedges"]; }
  viewName(): string { return "kg"; }
  reset(): void {
    super.reset();
    this.g = new KnowledgeGraph(); this.seen = -1; this.evidenceCount = {};
  }
  isEmpty(): boolean { return this.g.isEmpty(); }
  // 主張・食い違いの線には、通った回数を書かない
  labelled(): boolean { return false; }

  def(id: string): NodeDef {
    if (id.startsWith("e:")) {
      const e = this.g.entities.get(id.slice(2));
      return e?.focus ? { w: 220, label: e.type ? `実体 · ${e.type}` : "実体", cls: "kgent" }
                      : { w: 200, label: e?.relation || "関係する実体", cls: "kgent stub" };
    }
    if (id.startsWith("p:")) return { w: 210, label: "述語", cls: "kgpred" };
    return { w: 270, label: "主張", cls: "kgclaim" };
  }
  body(id: string): string { return id.startsWith("c:") ? `<div class="srcs"></div>` : ""; }

  // エージェントが知識グラフを自分で送ってくる（kg.update。V2.0）なら、それだけで描く。拡張の変換（V1.0 の記録から組み立てる）が
  // 先に作った分は捨てる（V2.0 は値の照合で捨てた事実を知識グラフに入れないが、V1.0 の形の page.done には残っているため）
  declare native: boolean;
  on(e: UIEvent): void {
    if (e.type === "kg.update" || e.type === "research/v2:kg.update") {
      if (!this.native) { this.reset(); this.native = true; }
      this.g.applyKgUpdate(e);
    } else if (!this.native) active().forEach((x) => x.kg?.(e, this.g));
    if (this.g.version !== this.seen) this.sync();
  }

  // 中身に合わせて、ノードと線を足し・書き直す（消えた主張のノードは外す）
  sync(): void {
    const g = this.g;
    this.seen = g.version;
    for (const ent of g.focusEntities()) {
      const eid = entId(ent.id);
      this.node(eid);
      this.setText(eid, ent.label, [ent.qid, ent.description].filter(Boolean).join(" · "));
      const kind = this.n[eid].el.querySelector(".k span");   // 種類は後から分かる（V1.0 は aspects で）ので、見出しも書き直す
      if (kind) kind.textContent = this.def(eid).label;
      for (const p of g.predicatesOf(ent.id)) {
        const pid = predId(ent.id, p.name);
        this.node(pid); this.edge(eid, pid);
        const cls = p.level || "miss", word = p.statusText || "主張を待っている";
        const n = this.n[pid]; n.el.classList.remove("ok", "weak", "miss"); n.el.classList.add(cls);
        const claims = g.claimsOf(ent.id, p.name);
        this.setText(pid, p.name, `${word} · 主張 ${claims.length}${p.independent ? ` · 別サイト ${p.independent}` : ""}`);
        for (const c of claims) this.syncClaim(c, pid, cls);
      }
      for (const s of g.stubsOf(ent.id)) {
        const sid = entId(s.id);
        this.node(sid); this.edge(eid, sid, "data");
        this.setText(sid, s.label, [s.qid, s.description].filter(Boolean).join(" · "));
      }
    }
    // 食い違い
    for (const c of g.claims.values()) for (const o of c.conflicts) if (c.id < o && this.n[claimId(o)]) this.edge(claimId(c.id), claimId(o), "conflict");
    // 外れた主張（V2.0 のマージ・無効化）
    for (const id of Object.keys(this.n)) {
      if (id.startsWith("c:") && !g.claims.has(id.slice(2))) {
        Object.keys(this.e).filter((k) => k.split(">").includes(id)).forEach((k) => this.removeEdge(k));
        this.n[id].el.remove(); delete this.n[id];
      }
    }
    this.layout();
  }
  syncClaim(c: KgClaim, pid: string, cls: string): void {
    const cid = claimId(c.id), fresh = !this.n[cid];
    this.node(cid); this.edge(pid, cid);
    const n = this.n[cid];
    n.el.classList.toggle("conflict", c.conflicts.length > 0);
    n.el.classList.remove("ok", "weak", "miss"); n.el.classList.add(cls);
    const best = this.g.bestTier(c);
    this.setText(cid, c.value, `出典 ${c.evidence.length}${best ? ` · 最高 T${best}` : ""}${c.conflicts.length ? " · 食い違いあり" : ""}`);
    const hosts = [...new Set(c.evidence.map((x) => host(x.source)))];
    n.el.querySelector(".srcs")!.innerHTML = hosts.slice(0, MAX_CHIPS).map((h) => icon(h)).join("")
      + (hosts.length > MAX_CHIPS ? `<span class="more">+${hosts.length - MAX_CHIPS}</span>` : "");
    // 根拠が届いた分だけ、述語から主張へ粒を流す（新しい主張・束ねた根拠）
    const before = this.evidenceCount[cid] ?? 0, added = c.evidence.length - before;
    this.evidenceCount[cid] = c.evidence.length;
    if (added > 0 && (fresh || before > 0)) this.flow(pid, cid, added);
  }

  layout(): void {
    if (this.el.hidden) return;   // 非表示の間は高さが測れない。表示を切り替えたときに並べ直す
    const h = (id: string) => this.n[id]?.el.offsetHeight || 56;
    let y = 0;
    for (const ent of this.g.focusEntities()) {
      const eid = entId(ent.id); if (!this.n[eid]) continue;
      const top = y, mids: number[] = [];
      for (const p of this.g.predicatesOf(ent.id)) {
        const pid = predId(ent.id, p.name); if (!this.n[pid]) continue;
        const claims = this.g.claimsOf(ent.id, p.name).map((c) => claimId(c.id)).filter((id) => this.n[id]);
        const ph = h(pid);
        if (!claims.length) { this.n[pid].tgt = { x: COL.predicate, y }; mids.push(y + ph / 2); y += ph + GROUP_GAP; continue; }
        const start = y;
        for (const cid of claims) { this.n[cid].tgt = { x: COL.claim, y }; y += h(cid) + GAP; }
        const mid = (start + y - GAP) / 2;
        this.n[pid].tgt = { x: COL.predicate, y: Math.max(start, mid - ph / 2) }; mids.push(mid);
        y = Math.max(y - GAP, this.n[pid].tgt.y + ph) + GROUP_GAP;
      }
      const em = mids.length ? (mids[0] + mids[mids.length - 1]) / 2 : y + h(eid) / 2;
      this.n[eid].tgt = { x: COL.entity, y: Math.max(top, em - h(eid) / 2) };
      let sy = Math.max(y, this.n[eid].tgt.y + h(eid) + STUB_GAP);
      for (const s of this.g.stubsOf(ent.id)) {
        const sid = entId(s.id); if (!this.n[sid]) continue;
        this.n[sid].tgt = { x: COL.entity, y: sy }; sy += h(sid) + GAP;
      }
      y = Math.max(y, sy) + GROUP_GAP * 2;
    }
    if (ctx.instant) Object.values(this.n).forEach((n) => { n.cur = { ...n.tgt }; });
  }
  // 控えの実体へは下へ回る線、食い違いは主張の右側を回る線
  geometry(e: FlowEdge): Curve {
    const a = this.boxOf(e.a), b = this.boxOf(e.b);
    if (e.kind === "conflict") {
      const p0 = { x: a.x + a.w, y: a.y + a.h / 2 }, p3 = { x: b.x + b.w, y: b.y + b.h / 2 };
      const out = Math.max(p0.x, p3.x) + 46;
      return [p0, { x: out, y: p0.y }, { x: out, y: p3.y }, p3];
    }
    if (e.kind === "data") {
      const p0 = { x: a.x + a.w / 2, y: a.y + a.h }, p3 = { x: b.x + b.w / 2, y: b.y };
      return [p0, { x: p0.x, y: (p0.y + p3.y) / 2 }, { x: p3.x, y: (p0.y + p3.y) / 2 }, p3];
    }
    return super.geometry(e);
  }

  details(id: string): Details {
    const g = this.g;
    if (id.startsWith("e:")) {
      const ent = g.entities.get(id.slice(2))!;
      const preds = ent.focus ? g.predicatesOf(ent.id) : [];
      return { title: ent.label, kv: [["種類", esc(ent.type)], ["関係", esc(ent.relation)],
        ["Wikidata", ent.qid ? link(`https://www.wikidata.org/wiki/${ent.qid}`) : ""], ["説明", esc(ent.description)],
        ["述語", preds.length ? `${preds.length}（主張 ${preds.reduce((s, p) => s + g.claimsOf(ent.id, p.name).length, 0)}）` : ""]] };
    }
    if (id.startsWith("p:")) {
      const [subject, name] = id.slice(2).split("|");
      const p = g.predicates.get(`${subject}|${name}`)!;
      return { title: `述語: ${name}`, kv: [["判定", esc(p.statusText || "まだ集計していない")],
        ["原文に引用が見つかった記述", p.facts != null ? `${p.facts} 件` : ""], ["別サイトとして数えた出典", p.independent != null ? `${p.independent}` : ""],
        ["最も高い Tier", p.bestTier ? `T${p.bestTier}` : ""]],
        list: g.claimsOf(subject, name).map((c) => esc(c.value)) };
    }
    const c = g.claims.get(id.slice(2))!;
    return { title: c.value, kv: [["主語", esc(g.entities.get(c.subject)?.label)], ["述語", esc(c.predicate)],
      ["食い違う主張", c.conflicts.map((o) => esc(g.claims.get(o)?.value)).join("<br>")]],
      list: c.evidence.map((x) => { const s = g.sources.get(x.source);
        return `${tier(s?.tier)} ${link(x.source)}${s?.reprintOf ? `（転載。元: ${link(s.reprintOf)}）` : ""}${x.quote ? `<div class="q">「${esc(x.quote)}」</div>` : ""}`; }),
      note: "引用が資料の本文に見つかった記述だけを主張にしている（数値や否定の意味までは確かめていない）。" };
  }
}
