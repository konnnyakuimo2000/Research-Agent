// 知識グラフ（KG）の中身。調査で分かったことを「実体 ─述語→ 値」の主張と、その根拠（引用・資料）で持つ
// （docs/research_agent_v2_spec.md 3.4。画面は views/kg.ts が描く）。
// - 中身は、エージェントのイベントから作る。V2.0 は kg.update（差分）をそのまま当てる（applyKgUpdate）。
//   V1.0 のイベント（page.done など）からは、拡張の変換（extensions/research-v1/kg.ts）が作る
// - 描き方は知らない。描く側は version が変わったら読み直す

export interface KgEntity {
  id: string;
  label: string;
  type?: string;            // 対象の種類（aspects.toml の種類）
  qid?: string;             // Wikidata の ID
  description?: string;
  focus?: boolean;          // 問いの主語（調べた対象）。そうでなければ控え（ページに出てきただけ・同名の候補）
  relation?: string;        // 控えのとき: 主語との関係（「同名の候補」「ページに出てきた別の対象」など）
  of?: string;              // 控えのとき: どの主語に結び付くか
}
export interface KgSource { url: string; title?: string; tier?: number; reprintOf?: string }
export interface KgEvidence { source: string; quote: string }
export interface KgClaim {
  id: string;
  subject: string;          // 実体の id
  predicate: string;        // 述語（V1.0 では観点の名前）
  value: string;            // 値（文にしたもの）
  evidence: KgEvidence[];
  conflicts: string[];      // 食い違う主張の id
}
// 述語の行（実体ごと）。状態の言葉は拡張が決め、図には線の種類（level）と、表示する文（statusText）だけを渡す
export type KgLevel = "ok" | "weak" | "miss";
export interface KgPredicate {
  subject: string; name: string; order: number;
  level?: KgLevel; statusText?: string; facts?: number; independent?: number; bestTier?: number;
}

const norm = (s: string): string => s.normalize("NFKC").replace(/\s+/g, "").toLowerCase();
export const predicateKey = (subject: string, name: string): string => `${subject}|${name}`;

export class KnowledgeGraph {
  entities = new Map<string, KgEntity>();
  claims = new Map<string, KgClaim>();
  sources = new Map<string, KgSource>();
  predicates = new Map<string, KgPredicate>();
  version = 0;              // 変わるたびに増える（描く側が読み直す目印）
  meta: Record<string, unknown> = {};   // 変換が覚えておく値（依頼の文など）
  private seq = 0;

  isEmpty(): boolean { return this.entities.size === 0 && this.claims.size === 0; }
  private touch(): void { this.version++; }

  upsertEntity(e: KgEntity): KgEntity {
    const cur = this.entities.get(e.id);
    const next = { ...cur, ...Object.fromEntries(Object.entries(e).filter(([, v]) => v !== undefined && v !== "")) } as KgEntity;
    this.entities.set(e.id, next); this.touch();
    return next;
  }
  addSource(s: KgSource): void {
    const cur = this.sources.get(s.url);
    this.sources.set(s.url, { ...cur, ...Object.fromEntries(Object.entries(s).filter(([, v]) => v !== undefined && v !== "")) } as KgSource);
    this.touch();
  }
  /** 述語の行を（なければ）作る。並びは最初に出てきた順 */
  predicate(subject: string, name: string): KgPredicate {
    const k = predicateKey(subject, name);
    let p = this.predicates.get(k);
    if (!p) { p = { subject, name, order: this.predicates.size }; this.predicates.set(k, p); this.touch(); }
    return p;
  }
  setPredicate(subject: string, name: string, v: Partial<KgPredicate>): void {
    Object.assign(this.predicate(subject, name), v); this.touch();
  }
  /** 主張を足す。同じ主語・述語・値（表記をそろえて比べる）の主張があれば、根拠だけを束ねる。足した（束ねた）主張を返す */
  addClaim(subject: string, predicate: string, value: string, evidence: KgEvidence | null, id?: string): { claim: KgClaim; created: boolean } {
    this.predicate(subject, predicate);
    const same = [...this.claims.values()].find((c) => c.subject === subject && c.predicate === predicate && norm(c.value) === norm(value));
    if (same) {
      if (evidence && !same.evidence.some((x) => x.source === evidence.source && x.quote === evidence.quote)) same.evidence.push(evidence);
      this.touch();
      return { claim: same, created: false };
    }
    const claim: KgClaim = { id: id || `c${++this.seq}`, subject, predicate, value, evidence: evidence ? [evidence] : [], conflicts: [] };
    this.claims.set(claim.id, claim); this.touch();
    return { claim, created: true };
  }
  /** 主張どうしを食い違いとして結ぶ */
  markConflict(ids: string[]): void {
    const uniq = [...new Set(ids)].filter((id) => this.claims.has(id));
    for (const a of uniq) {
      const c = this.claims.get(a)!;
      c.conflicts = [...new Set([...c.conflicts, ...uniq.filter((b) => b !== a)])];
    }
    if (uniq.length > 1) this.touch();
  }
  findClaim(subject: string, predicate: string, value: string, source?: string): KgClaim | undefined {
    return [...this.claims.values()].find((c) => c.subject === subject && c.predicate === predicate && norm(c.value) === norm(value)
      && (!source || c.evidence.some((e) => e.source === source)));
  }
  claimsOf(subject: string, predicate: string): KgClaim[] {
    return [...this.claims.values()].filter((c) => c.subject === subject && c.predicate === predicate);
  }
  predicatesOf(subject: string): KgPredicate[] {
    return [...this.predicates.values()].filter((p) => p.subject === subject).sort((a, b) => a.order - b.order);
  }
  focusEntities(): KgEntity[] { return [...this.entities.values()].filter((e) => e.focus); }
  stubsOf(subject: string): KgEntity[] { return [...this.entities.values()].filter((e) => !e.focus && e.of === subject); }
  /** 主張の根拠の資料のうち、最も高い Tier（数字が小さいほど高い） */
  bestTier(c: KgClaim): number | undefined {
    const tiers = c.evidence.map((e) => this.sources.get(e.source)?.tier).filter((t): t is number => typeof t === "number" && t > 0);
    return tiers.length ? Math.min(...tiers) : undefined;
  }

  /** V2.0 の kg.update（docs/research_agent_v2_spec.md 7.1）。差分を当てる */
  applyKgUpdate(e: any): void {
    for (const x of e.entities || []) {
      this.upsertEntity({ id: x.id, label: x.label, type: x.type, qid: x.qid, focus: x.stub === undefined ? undefined : !x.stub,
                          relation: x.stub ? "控え" : undefined });
    }
    for (const s of e.sources || []) this.addSource({ url: s.url, title: s.title, tier: s.tier, reprintOf: s.reprint_of });
    for (const c of e.claims || []) {
      const value = typeof c.value === "object" && c.value ? `${c.value.value ?? ""}${c.value.unit ? " " + c.value.unit : ""}` : String(c.value ?? "");
      const { claim } = this.addClaim(c.subject, c.predicate, value, null, c.id);
      for (const ev of c.evidence || []) if (ev && ev.source && !claim.evidence.some((x) => x.source === ev.source && x.quote === ev.quote)) claim.evidence.push({ source: ev.source, quote: ev.quote || "" });
      if (c.level || c.status) this.setPredicate(c.subject, c.predicate, { level: c.level, statusText: c.status });
      if (c.conflicts?.length) this.markConflict([claim.id, ...c.conflicts]);
    }
    for (const [from, to] of e.merged || []) {
      const a = this.claims.get(from), b = this.claims.get(to);
      if (a && b) { b.evidence.push(...a.evidence.filter((x) => !b.evidence.some((y) => y.source === x.source && y.quote === x.quote))); this.claims.delete(from); }
      else if (this.entities.has(from) && this.entities.has(to)) {
        for (const c of this.claims.values()) if (c.subject === from) c.subject = to;
        this.entities.delete(from);
      }
    }
    for (const id of e.disabled || []) { this.claims.delete(id); }
    this.touch();
  }
}
