# Research-Agent

[日本語](README.md) | English

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/konnnyakuimo2000/Research-Agent?quickstart=1)

> How do the goals of Hayabusa and Hayabusa2 differ?

Research-Agent looks for answers on the web and in your own files, and writes a report with sources.
Press a citation number in the report to see the page and the passage it rests on. What it could not confirm is listed
separately in the report.

![A comparison report (left) and the evidence opened from a citation number (right). In the middle, the flow of the research](docs/media/comparison-sources.png)

▶ [30-second video (MP4, 2 MB)](https://github.com/konnnyakuimo2000/Research-Agent/releases/download/v0.1.0-beta.1/research-agent-demo.mp4): the comparison table → following one of the two investigations → which questions were answered → opening the evidence from a citation number. The captions are in Japanese.

*The screenshot and the video replay a test recording (not a real search or model run).*

**Language**: the research views, the reports and the detailed documents (`docs/`) are in Japanese for now. The rest of
the UI can be switched to English in **Settings › General › Language**.

## Choose how to use it

| Way | For | First step |
|---|---|---|
| ① GitHub Codespaces | Trying it without installing anything | Press **Open in GitHub Codespaces** above ([guide](docs/codespaces.md), Japanese) |
| ② Browser on your own PC | Using it on your own machine | Start it with Docker and open http://localhost:8100/ui/ ([guide](docs/setup.md), Japanese) |
| ③ Desktop app (Windows) | Keeping it in the tray and getting notifications | An app that connects to ②. For now, build it from source ([guide](docs/setup.md), section "デスクトップアプリ") |

In every case you bring the model: an API key from Anthropic, OpenAI, Google Gemini or OpenRouter, or your own model
server (Ollama and the like).

## A first request

Once a model is set up (press **Set up a model** above the chat, paste an API key and pick a model), send for example:

```
Compare the launch years and goals of Hayabusa and Hayabusa2 in a table, with sources. List what you could not confirm separately.
```

The flow of the research (decisions, searches, pages read) grows on the right; the report appears on the left when it
is done.

## Which agent for which request

Pick an agent in the menu above the chat. You can add more agents (that is what [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub) is for).

| Agent | Good for | Example |
|---|---|---|
| Research-Agent V2.0 | Comparing, listing, researching with attached files. Splits the request into questions and shows which were answered and which were not | "Compare the founding year and main products of company A and company B", "Back up the claims in this PDF" |
| Research-Agent V1.0 | Researching one subject end to end | "The height and completion year of Tokyo Tower" |
| Chat | Answering without research (short questions, rewording) | "Make this sentence shorter" |

## Before you try it

- **You need an API key** to use a commercial model. Each provider bills you at its own prices. This is separate from
  what GitHub charges for Codespaces beyond the free quota.
- **Spending limits**: one research run calls the model tens to hundreds of times. To stay within the limits (default:
  $5 a day, $1 a run), each call's worst-case cost is checked before it is sent. Close to a limit, a long answer can be
  cut short. A model with an unknown price is never treated as free.
- **What leaves your machine**: the request, search terms, the text of pages read, and the text and images taken from
  attached files go to the provider of the model you chose. Searches go through SearXNG to search engines, and pages
  are fetched from their sites. See [PRIVACY.md](PRIVACY.md) (Japanese).
- **Check citations against the original**: only statements found in the original text are kept as quotes, but their
  meaning is not fully verified. Read the source before an important decision.

## Start and stop

### ① GitHub Codespaces

1. **Open in GitHub Codespaces** → "Create codespace". Wait for the setup (5–10 minutes the first time; it is done when
   the terminal prints `Research-Agent の画面: https://…/ui/`).
2. In the **Ports** tab, open port **8100** with the globe icon. Keep the port **Private**: only you can open it, through
   your GitHub login. A public port would let anyone use your API keys.
3. **Set up a model** with your API key, pick a model, and send a request.

Stop: "Stop codespace" in the GitHub Codespaces list (your records stay). Before deleting a codespace, make a copy of
your records with `scripts/backup.sh` and download it.

### ② Browser on your own PC (Windows + Docker Desktop, macOS, Linux)

```sh
git clone --recurse-submodules https://github.com/konnnyakuimo2000/Research-Agent.git
cd Research-Agent
scripts/bootstrap.sh          # creates .env, builds the image and starts it. On Windows, use Git Bash or WSL
```

Open http://localhost:8100/ui/. Stop: `scripts/stop.sh` (your records stay). Copy of your records: `scripts/backup.sh`.
For PowerShell only, your own model server, or sharing it on a network, see [docs/setup.md](docs/setup.md).

**From Open WebUI (optional)**: `scripts/start.sh --with-openwebui` also starts http://localhost:3000. Pick
`research-agent` (V1.0) or `research-agent-v2` (V2.0) as the model. The research flow and sources open from the history
in the main UI. Open WebUI keeps its chats in its own place; `scripts/backup.sh` does not include them.

### ③ Desktop app (Windows)

An app that connects to the Research-Agent started in ② (the research itself runs there). Enter `http://localhost:8100`
as the first connection. Closing the window keeps it in the tray, and it notifies you when a run finishes or waits for
your answer. Quit from the tray (② keeps running). There is no installer yet; build it from source
([docs/setup.md](docs/setup.md), section "デスクトップアプリ（Windows）").

## Main settings

| `.env` / environment variable | Values | Meaning |
|---|---|---|
| `APP_ENV` | `local` (default), `codespaces` (default in Codespaces), `lab` | Where it runs. `lab` (a shared entrance) requires the UI key `AGENT_API_KEY` |
| `MODEL_MODE` | `external`, `lab`, `hybrid` | Whether to use your own model server (`VL_BASE_URL`). Default: `external` in Codespaces, otherwise `hybrid` when `VL_BASE_URL` is set |

When your own model server is unreachable, it never falls back to a paid API on its own. Check with `scripts/doctor.sh`.

## Documents

The list of documents is in [docs/README.md](docs/README.md) (Japanese). Also:
[PRIVACY.md](PRIVACY.md) (data), [SECURITY.md](SECURITY.md) (reporting vulnerabilities),
[CONTRIBUTING.md](CONTRIBUTING.md) (contributing), [CHANGELOG.md](CHANGELOG.md).

Put keys and server addresses in `.env` (outside git) or in Codespaces secrets, never in the repository.

## License

[Apache License 2.0](LICENSE). The UI and the shared parts are [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub) (also Apache-2.0).
