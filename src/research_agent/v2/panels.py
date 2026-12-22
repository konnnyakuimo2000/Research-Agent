"""V2.0 の問いの木と行動計画を、共通の画面のパネル（docs/oss_webui_design.md 5.2）でも出す。

V2.0 のイベント（question.*・action_plan・plan.update）を受けて、同じ中身の panel イベント（木と一覧）を返す。
調査の拡張（research/v2）の図はそのまま。拡張の部品を読み込まない画面（コードのプラグインのない Hub など）でも、
問いの木と行動計画を見られるようにするため。
"""

from __future__ import annotations

from research_agent.agentkit import panels
from research_agent.v2 import action_plan as ap
from research_agent.v2 import qtree

QUESTIONS, PLAN = "questions", "plan"
Q_STATUS = {qtree.OPEN: "planned", qtree.WAITING: "planned", qtree.ANSWERED: "done", qtree.UNANSWERED: "failed",
            qtree.SKIPPED: "skipped"}
STEP_STATUS = {ap.PLANNED: "planned", ap.RUNNING: "running", ap.DONE: "done", ap.EMPTY: "done", ap.SKIPPED: "skipped"}
KIND = {"file": "資料を読む", "lookup": "データベース", "search": "検索", "read": "ページを読む", "conflicts": "食い違い",
        "images": "画像", "list_search": "対象を探す", "list": "対象を抜き出す", "official": "公式サイト"}


class PanelMirror:
    """1 つの依頼の、パネルへの写し。手順の一言（狙う観点の名前）のために、問いの観点を覚える。"""

    def __init__(self) -> None:
        self.predicates: dict[str, str] = {}

    def _p(self, widget: str, id_: str, op: str, title: str, **data) -> dict:
        return panels.panel_event(id_, widget, op, title=title, **data)

    def _question(self, e: dict) -> dict:
        qid = e["qid"]
        item: dict = {"id": qid}
        if "parent" in e:
            item["parent"] = e.get("parent")
        text = e.get("text")
        if text:
            item["label"] = text
        if e.get("status"):
            item["status"] = Q_STATUS.get(e["status"], "planned")
        if e.get("coverage"):
            item["badge"] = e["coverage"]
        answers = e.get("answers") or []
        if answers:
            item["sub"] = " / ".join(str(a.get("value", "")) for a in answers[:3])
            item["details"] = {"kv": [{"label": "答え", "value": a.get("value", "")} for a in answers]
                               + [{"label": "出典", "value": ev.get("source", "")} for a in answers for ev in a.get("evidence", [])[:3]]}
        return item

    def _step(self, s: dict) -> dict:
        names = [self.predicates.get(q, "") for q in s.get("questions", [])]
        names = [n for n in names if n]
        what = (s.get("args") or {}).get("query") or ("観点 %d つ" % len(names) if len(names) > 2 else "・".join(names))
        item = {"id": s["id"], "title": f"{KIND.get(s.get('kind', ''), s.get('kind', ''))} {what}".strip(),
                "status": STEP_STATUS.get(s.get("status", ""), "planned")}
        if s.get("origin") and s["origin"] != "計画":
            item["badge"] = s["origin"]
        if s.get("why"):
            item["sub"] = s["why"]
        return item

    def feed(self, e: dict) -> list[dict]:
        """V2.0 のイベント 1 つから、出す panel イベント（なければ空）。"""
        type_ = e.get("type", "")
        out: list[dict] = []
        if type_ == "question.created":
            self.predicates[e["qid"]] = (e.get("form") or {}).get("predicate", "")
            out.append(self._p("tree", QUESTIONS, "upsert", "問いの木", nodes=[self._question(e)]))
        elif type_ == "question.update" and e.get("qid"):
            out.append(self._p("tree", QUESTIONS, "upsert", "問いの木", nodes=[self._question(e)]))
        elif type_ == "question.op":
            if e.get("op") == "reset":
                self.predicates.clear()
                out += [self._p("tree", QUESTIONS, "clear", "問いの木"), self._p("list", PLAN, "clear", "行動計画")]
            elif e.get("qids"):
                out.append(self._p("tree", QUESTIONS, "upsert", "問いの木",
                                   nodes=[{"id": q, "status": "skipped", "badge": e.get("why") or "外した"} for q in e["qids"]]))
        elif type_ == "action_plan":
            out.append(self._p("list", PLAN, "set", "行動計画", items=[self._step(s) for s in e.get("steps", [])]))
        elif type_ == "plan.update":
            items = [self._step(s) for s in (e.get("revision") or {}).get("added", [])]
            if e.get("step_id"):
                item = {"id": e["step_id"], "status": STEP_STATUS.get(e.get("status", ""), "planned")}
                result = e.get("result") or {}
                if result.get("claims"):
                    item["badge"] = f"+{result['claims']}"
                elif result.get("why"):
                    item["sub"] = result["why"]
                items.append(item)
            if items:
                out.append(self._p("list", PLAN, "upsert", "行動計画", items=items))
        return out
