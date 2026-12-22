// Plugin API (docs/oss_webui_design.md 5.3). An agent can ship its own activity view as a script.
//
// - The agent names the script in its manifest: "ui": {"plugin": "/agent/v1/ui/plugin.js"}
// - The hub serves it at /plugins/<agent id>/plugin.js, and the UI runs it in a sandboxed iframe
//   (sandbox="allow-scripts allow-popups": no access to the UI's storage, keys or other runs).
//   The frame page reads #agent=<id>&lang=<en|ja>&theme=<light|dark|> and loads the script as a classic script.
// - The UI and the plugin talk only with postMessage. Messages are plain objects with a "type".
//
// Life of a run, as the plugin sees it:
//   hello (plugin) → init → ready (plugin) → (reset → event/feed …)* ; view, cite and theme can come at any time.
//   "event" comes once for every event of the run (count it, write chat lines).
//   "feed" comes for the events of what is on screen (draw them). After "reset" the UI sends the
//   events again as "feed" (for example when the user opens one task of the run), with instant: true.
//
// A plugin can be written in any framework. This file has only types and two small helpers.

/** An event of the run, flattened: {type, seq, t, task_id, ...data}. Extension prefixes of the agent are removed. */
export interface PluginEvent { type: string; seq?: number; t?: number; task_id?: string; [key: string]: unknown }

/** The agent's manifest (as the hub lists it in GET /api/agents) */
export interface PluginAgent { id: string; name: string; extensions?: string[]; graph?: unknown; [key: string]: unknown }

/** UI → plugin */
export type HostMessage =
  | { type: "init"; agent: PluginAgent; lang: string; theme: string; assetKey: string }
  | { type: "reset"; run: string | null; replay: boolean; tasks: boolean; scope: string; forget: boolean }
  | { type: "batch"; items: ({ type: "event"; e: PluginEvent } | { type: "feed"; e: PluginEvent; instant: boolean })[] }
  | { type: "view"; id: string }
  | { type: "cite"; n: number }
  | { type: "theme"; theme: string };

/** A view the plugin draws. The UI shows a button for each, next to the panel tabs */
export interface PluginView { id: string; label: string; title?: string }

/** Plugin → UI */
export type PluginMessage =
  | { type: "hello" }                          // the script has loaded and listens (the UI answers with "init")
  | { type: "ready"; views: PluginView[]; panels?: string[]; cite?: boolean }   // panels: panel ids the plugin draws itself (not shown as tabs)
  | { type: "status"; text: string }           // the one-line status in the chat ("Reading pages")
  | { type: "file"; name: string }             // a file the agent read (shown on the request bubble)
  | { type: "scope"; id: string }              // open one task of the run ("all" = the whole run)
  | { type: "details"; title: string; markdown?: string; kv?: [string, string][] };   // show details in the UI's drawer (text only)

/** Plugin side: send a message to the UI */
export const send = (m: PluginMessage): void => { window.parent.postMessage(m, "*"); };

/** Plugin side: receive the UI's messages (only from the parent window) */
export function listen(fn: (m: HostMessage) => void): void {
  window.addEventListener("message", (ev) => { if (ev.source === window.parent && ev.data && typeof ev.data.type === "string") fn(ev.data as HostMessage); });
}
