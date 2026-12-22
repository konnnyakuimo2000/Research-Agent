// プラグインの iframe の中身。図の部品（@ui/views・@ui/core/camera・@ui/panels/details）は読み込んだときに要素を探すので、
// main.ts はこれを最初に読み込む。言語は iframe の URL（#lang=）で受け取る（sandbox の中では保存した値を読めない）
import css from "@ui/style.css?inline";
import research from "./research.css?inline";
import { setLang, t } from "@ui/i18n/index.ts";

const params = new URLSearchParams(location.hash.slice(1));
const l = params.get("lang");
if (l === "en" || l === "ja") setLang(l, false);
export const AGENT_ID = params.get("agent") || "";

// 画面と同じ見た目（style.css）に、iframe いっぱいに広げる分だけ足す
const STAGE = `html, body { height: 100%; margin: 0; overflow: hidden; }
.tele.stage { position: fixed; inset: 0; }`;
const style = document.createElement("style");
style.textContent = css + "\n" + research + "\n" + STAGE;
document.head.appendChild(style);

const a = (s: string) => s.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
document.body.innerHTML = `<section class="tele stage">
  <div class="flow" id="flow">
    <div class="canvas" id="canvas" hidden><svg class="edges" id="edges"></svg></div>
    <div class="canvas graph" id="graph"><svg class="edges" id="gedges"></svg></div>
    <div class="canvas graph" id="qtree" hidden><svg class="edges" id="qedges"></svg></div>
    <p class="flow-empty" id="flowEmpty"><span>${a(t("views.empty1"))}</span><br><span>${a(t("views.empty2"))}</span></p>
    <div class="hud hud-right" role="group" aria-label="${a(t("zoom.group"))}">
      <button type="button" id="zoomOut" aria-label="${a(t("zoom.out"))}">−</button>
      <button type="button" id="zoomFit" aria-pressed="true">${a(t("zoom.fit"))}</button>
      <button type="button" id="zoomIn" aria-label="${a(t("zoom.in"))}">＋</button>
    </div>
  </div>
  <aside class="drawer" id="drawer" aria-label="${a(t("details.title"))}">
    <header><h3 id="dTitle">${a(t("details.title"))}</h3><button type="button" id="dClose" aria-label="${a(t("common.close"))}">✕</button></header>
    <div class="inner" id="dBody"></div>
  </aside>
</section>`;
