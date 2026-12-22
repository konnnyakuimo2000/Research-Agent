"""調査エージェントの図のプラグイン（webui/plugins/research。ビルドすると ui_plugins/research/plugin.js）。
プラグインの配り方そのもの（エージェント → ゲートウェイ → 画面）は Agent Hub の側で確かめる（vendor/agent-hub/tests/test_plugins.py）。"""

from __future__ import annotations

from agenthub_sdk.service import with_plugin
from research_agent.agents import research


def test_the_research_agents_name_the_plugin_only_when_it_is_built():
    assert research.PLUGIN_DIR.name == "research" and research.PLUGIN_DIR.parent.name == "ui_plugins"
    m = with_plugin(research.MANIFEST, research.PLUGIN_DIR)
    assert ("plugin" in m["ui"]) == (research.PLUGIN_DIR / "plugin.js").is_file()
    assert m["ui"]["greeting"] == research.MANIFEST["ui"]["greeting"]
