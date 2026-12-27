"""V2.0 の状態（仕様書 4 章）。

V1.0 の状態（AgentState）に V2.0 の項目を足したものを、1 回の調査の状態にする。V1.0 の Action（包んだ層）は
V1.0 の項目（検索した言葉・読んだページ・照合した事実など）を読み書きし、V2.0 の制御は問いの木・行動計画を読み書きする。
V1.0 の報告（respond）と結果（result_of）も、この状態をそのまま読める。
作業（対象）ごとの V1.0 の状態は tasks に分けて持つ。単一の対象の依頼も、作業 t1 の 1 つとして持つ。
"""

from __future__ import annotations

from research_agent.agent.state import AgentState


class RunState(AgentState, total=False):
    qtree: dict             # 問いの木。分かったこと（答えと根拠）も葉に持つ（v2/qtree.py）
    plan: dict              # 行動計画（v2/action_plan.py）
    next_step: str          # 選んだ手順の id（decide → act）
    rounds: int             # 選んだ回数
    identify_tries: int     # 対象を決めるための検索の回数
    v2_step: int            # イベントの step の番号（依頼全体で数える。仕様書 7.1）
    rejected: list[dict]    # 値の照合で捨てた事実（文の数が引用にない）
    files: list[dict]       # 渡されたファイル（file_id・name）。中身は置き場（tools/files.FileStore）から読む
    file_use: str           # ファイルの使い方（none / source / only / targets / seed。仕様書 6.6）
    # ---- 作業（対象）ごと ----
    shape: str              # 依頼の型（single / list / compare / chain / enumerate。仕様書 1.2）
    title: str              # 報告の見出し
    compare: list[str]      # 比べる観点（比較表の列）
    tasks: dict             # 作業の id → その作業の V1.0 の状態（検索した言葉・読んだページ・事実など）
    task_order: list[str]   # 作業の並び
    labels: dict            # 作業の id → 対象の名前
    asking: str             # 聞き返している作業
    specs: dict             # 作業の id → 覚え書き（kind・context・spawned_from・row）
    expanded: list[str]     # 問いと手順を作り終えた作業
    new_tasks: list[str]    # 問いを作り、これから手順を作る作業（decompose → plan_actions）
    fresh: list[str]        # これから対象を決める、新しい作業
    extra_aspects: list[str]   # 計画の確かめで利用者が足した観点・依頼で聞かれている項目（必須にする）
    aliases: list[str]      # 単一の対象の、同じものの別の呼び方（同名の候補を探すのに使う）
    replanned: list[str]    # 途中で問いを足すか見直した作業（作業ごとに 1 回。v2/replan.py）
    new_questions: int      # 途中で足した問いの数
    comparison: dict        # 比較表（compare.table と同じ形）
    report_sources: list    # 報告の出典の表（番号の順。結果の成果物の s{n} もこの表から作る）
    # ---- 段をたどる（chain） ----
    stages: list[dict]      # 段（tid・subject・predicate・var・uses・depends_on・file）
    bindings: dict          # 決まった変数 → 名前
    chain_stop: str         # 先の段へ進めなかった理由
    # ---- 条件に合う対象を探す（enumerate） ----
    listing: dict           # 探し方（type・criteria・want）
    spawned: bool           # 見つけた対象の作業を作ったか
    spares: list[dict]      # 代わりに調べる候補
    checked: dict           # 条件を確かめた作業
    excluded: dict          # 条件に合わなかった・確かめられなかった作業 → 理由
    item_evidence: dict     # 作業 → 一覧のページで見つけたときの引用（種類に当てはまるかの材料）
    # ---- 計画の確かめ（confirm_plan） ----
    confirm_mode: str
    plan_state: str         # go / stop / changed / ask
