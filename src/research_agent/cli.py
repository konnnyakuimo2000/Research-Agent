"""調査エージェントを CLI で実行する（research-agent コマンドと scripts/agent.py の両方から使う）。

使い方:
    uv run research-agent "マーキュリーについて調べて"
    uv run research-agent "マーキュリーについて調べて" --verbose
    uv run scripts/agent.py "マーキュリーについて調べて"      （従来の呼び方。同じ処理）

聞き返されたら、ターミナルで答えを入力する。
1 回の実行の記録（各ノードの入出力）は runs/<日時>.json に、テレメトリーのイベントは
runs/<日時>.events.jsonl に保存する（git 管理外。画面 /ui/ で再生できる）。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import uuid

from langgraph.types import Command

from research_agent.agent.telemetry import Recorder
from research_agent.config import REPO_ROOT


def summarize(node: str, update: dict) -> str:
    if node == "decide":
        d = update["decision"]
        s = f"→ 次の行動: {d['action']}"
        if d.get("query"):
            s += f"「{d['query']}」"
        s += f"（{d.get('reason', '')}）"
        if d.get("guard"):
            s += f"\n   ⚠ プログラムが変更: {d['guard']}"
        return s
    if node == "check_feasibility":
        f = update["feasibility"]
        s = f"→ 調べられるか: {f['verdict']}（{f['reason']}）"
        if f["infeasible_parts"]:
            s += f"\n   調べられない部分: {f['infeasible_parts']}"
        return s
    if node == "find_images":
        lines = [f"   候補: {update['image_counts']}"]
        for r in update["image_log"]:
            detail = f"{r.get('context', '-')}/{r.get('visual', '-')} {r.get('description', '')}"
            lines.append(f"     {r['level']:<7} T{r['tier']} {r['stage']:<10} {detail} | {r.get('reason', '')}"
                         f" | {r['src'][:70]}")
        return "\n".join(lines)
    if node == "check_conflicts":
        lines = [f"   食い違い: {len(update['conflicts'])} 件"]
        for c in update["conflicts"]:
            lines.append(f"     - {c['aspect']}・{c['topic']}: " + " / ".join(f["text"] for f in c["facts"]))
        return "\n".join(lines)
    if node == "read_pages":
        lines = []
        for p in update["pages_read"][-len(update["trace"][0]["pages"]):]:
            status = f"事実 {p['verified']}/{p['extracted']} 件を照合" if p["ok"] else p["reason"]
            lines.append(f"   - {p['url'][:80]}  {status}")
        if update.get("subject_type"):
            lines.insert(0, f"   対象の種類: {update['subject_type']}")
        followed = update["trace"][0].get("followed", [])
        if followed:
            lines.append(f"   参照をたどって追加: {[u[:60] for u in followed]}")
        if update.get("new_ambiguity"):
            lines.append(f"   同名の別の対象を発見: {update['new_ambiguity']}")
        lines.append("   網羅表:")
        for r in update.get("coverage", []):
            tier = f"Tier {r['best_tier']}" if r["best_tier"] else "-"
            lines.append(f"     {r['status']:<5} {r['aspect']}（事実 {r['facts']} 件, 出典 {len(r['sources'])}, {tier}）")
        return "\n".join(lines)
    if node == "search":
        lines = ["   わかったこと:"]
        lines += [f"     - {k['text']}  <{k['source'] or '出典なし'}>" for k in update.get("known", [])]
        lines += [f"   わからないこと: {update.get('unknown', [])}",
                  f"   候補: {[c['label'] + '/' + c['description'] for c in update.get('candidates', [])]}",
                  f"   対象: {update.get('target')}"]
        return "\n".join(lines)
    return ""


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="調査エージェント（例 A: 調べる → 聞き返す → 応答）")
    p.add_argument("request", help="調査の依頼文")
    p.add_argument("--verbose", "-v", action="store_true", help="各ノードの状態を表示する")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="   [%(name)s] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    from research_agent.agent.graph import build_graph   # --help だけなら、グラフ（LLM・検索の設定）を読まない
    graph = build_graph()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 40}

    # 依頼ごとに一意の id（同じ秒に始めても重ならない）。モデルの窓口はこれを鍵に 1 つの調査の費用を数え、上限
    # （config/models.toml の run_usd）を当てる。聞き返しに答えた続きも同じ id のまま（グラフの状態に残る）。
    # 前は budget を渡していなかったので、CLI の調査には 1 回の上限が効かなかった（再レビュー P2-4）
    run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    recorder = Recorder(run_id, REPO_ROOT / "runs" / f"{run_id}.events.jsonl")
    recorder.add({"type": "run.start", "request": args.request})
    payload: object = {"request": args.request, "budget": run_id}
    while True:
        interrupted = None
        for mode, chunk in graph.stream(payload, config, stream_mode=["updates", "custom"]):
            if mode == "custom":
                recorder.add(chunk)
                continue
            for node, update in chunk.items():
                if node == "__interrupt__":
                    interrupted = update[0].value
                    continue
                print(f"[{node}]")
                if args.verbose and update:
                    text = summarize(node, update)
                    if text:
                        print(text)
        if interrupted is None:
            break
        print("\n" + interrupted["question"])
        try:
            answer = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 1
        payload = Command(resume=answer)

    state = graph.get_state(config).values
    recorder.add({"type": "run.end", "answer": state.get("answer", "")})
    print("\n" + state.get("answer", "(回答なし)"))

    # どの処理に時間がかかったか（利用者の入力待ちは含まない）
    times: dict[str, float] = {}
    for t in state.get("trace", []):
        if "seconds" in t:
            times[t["node"]] = times.get(t["node"], 0) + t["seconds"]
    if times:
        total = sum(times.values())
        print(f"\n(所要時間 {total:.0f} 秒: " + ", ".join(
            f"{k} {v:.0f}秒" for k, v in sorted(times.items(), key=lambda x: -x[1])) + ")")

    runs = REPO_ROOT / "runs"
    runs.mkdir(exist_ok=True)
    out = runs / f"{run_id}.json"
    out.write_text(json.dumps(state, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\n(実行記録: {out.relative_to(REPO_ROOT)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
