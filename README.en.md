# Research-Agent

[日本語](README.md) | English · [Choose a setup](#choose-a-setup) · [First request](#first-request) · [Documentation](docs/README.md)

**Research the web and your files, then check the passages behind each claim.**

How did the goals of Hayabusa and Hayabusa2 differ? In the demo, a click on a citation in the comparison table opens the source passage. The report also lists what the agent could not confirm.

<a href="https://github.com/konnnyakuimo2000/Research-Agent/releases/download/v0.1.0-beta.1/research-agent-demo.mp4">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/comparison-sources.png">
    <img src="docs/media/research-agent-demo.webp" alt="Follow the Hayabusa2 investigation and open a source from the comparison table. Click to download the MP4.">
  </picture>
</a>

[Download the demo (MP4, 27 seconds, 2.2 MB)](https://github.com/konnnyakuimo2000/Research-Agent/releases/download/v0.1.0-beta.1/research-agent-demo.mp4) · This replay uses sample search results and model responses. The captions are in Japanese.

Switch the interface to English in **Settings → General → Language**. The research views, reports and detailed guides are currently in Japanese.

## Choose a setup

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/konnnyakuimo2000/Research-Agent?quickstart=1)

| Setup | Best for | You need |
|---|---|---|
| [GitHub Codespaces](#github-codespaces) | Trying it in your browser without installing anything | A GitHub account and a model provider’s API key |
| [Local web app](#local-web-app) | Running on your own computer with an optional local model | Git, Docker and Docker Compose |
| [Desktop app](#desktop-app) | Getting notifications from the Windows system tray | A running local web app and a desktop build from source |

Research requires a model. You can use an API key from Anthropic, OpenAI, Google Gemini or OpenRouter. For a local setup, you can also connect a model server such as Ollama.

> **Costs** — One investigation can make tens to hundreds of model calls. The default budgets are USD 1 per investigation and USD 5 per day. These checks use estimates, so actual charges can be higher. Models you choose to use without a price bypass the budget checks. GitHub bills Codespaces separately. [Cost details](docs/codespaces.md)

### GitHub Codespaces

1. Select [Open in GitHub Codespaces](https://codespaces.new/konnnyakuimo2000/Research-Agent?quickstart=1) and then **Create codespace**. The first build takes about 5–10 minutes.
2. When the terminal prints “Research-Agent の画面”, open **Ports** and click the globe icon for **8100**.
3. Keep the port **Private**. A public URL lets anyone who has the link run queries with your API key.

Choose **Stop codespace** in [your codespaces](https://github.com/codespaces) when you finish. Before deleting a codespace, run `scripts/backup.sh` and download the backup. [Restart and backup guide](docs/codespaces.md)

### Local web app

Start Docker with Docker Compose 2.20 or later. On Windows, run these commands in Git Bash or WSL. [Manual setup](docs/setup.md)

```sh
git clone --recurse-submodules https://github.com/konnnyakuimo2000/Research-Agent.git
cd Research-Agent
scripts/bootstrap.sh
```

Open [http://localhost:8100/ui/](http://localhost:8100/ui/). Use `scripts/stop.sh` to stop the services, `scripts/start.sh` to restart them and `scripts/backup.sh` to back up your data.

<details>
<summary>Send requests from Open WebUI (optional)</summary>

Run `scripts/start.sh --with-openwebui` and open [Open WebUI](http://localhost:3000).
Choose `research-agent` (V1.0) or `research-agent-v2` (V2.0) as the model. Open the run in [Research-Agent](http://localhost:8100/ui/) to inspect its steps and sources.

Open WebUI stores chats separately. The `scripts/backup.sh` backup excludes them. [Storage details](docs/architecture.md)

</details>

### Desktop app

The Windows app currently requires a [build from source](docs/setup.md#デスクトップアプリwindows).
Start the [local web app](#local-web-app) and enter `http://localhost:8100` as the desktop app’s server address.
Closing the window keeps the app in the system tray so it can notify you when a run finishes or needs your input. Quitting from the tray leaves Docker services running.

## First request

1. Above the chat, select **Set up a model**, paste your API key and choose **Use this model**. To add a local server, open **Settings → Models**.
2. Switch from the default V1.0 to **Research-Agent V2.0** in the agent menu above the chat.
3. Send this request.

```text
Compare the launch years and goals of Hayabusa and Hayabusa2 in a table.
Cite a source for each entry and list anything you could not confirm separately.
```

The **問い** tab on the right shows which questions the agent could answer. When the report appears, click a citation and check that the original passage supports the claim.

## Choose an agent

| Agent | Best for | Example |
|---|---|---|
| Research-Agent V2.0 (in development) | Comparisons, shortlists and file attachments | “Find papers that support the claims in this PDF.” |
| Research-Agent V1.0 | Exploring a single subject | “How tall is Tokyo Tower and when was it completed?” |
| Chat | Requests that need no web search | “Shorten this paragraph.” |

[Interface and supported files](docs/usage.md) · [Add your own agent](https://github.com/konnnyakuimo2000/agent-hub#write-an-agent)

## Data and settings

- **External requests** — A hosted model may receive your prompt, search terms, page content, and text or images extracted from attachments. Even with a local model, web research sends queries to search engines via SearXNG and fetches pages from their sites. [Privacy](PRIVACY.md)
- **API keys** — Add keys in the app or set environment variables in `.env` or Codespaces secrets. Keep credentials out of Git.
- **Model connections** — `APP_ENV` defaults to `local` on your computer and `codespaces` in Codespaces. `MODEL_MODE` defaults to `external` or, when `VL_BASE_URL` is set locally, `hybrid`. If your server is unreachable, the app will not automatically switch to a paid API. Run `scripts/doctor.sh` to check connectivity.

## Documentation

[All guides](docs/README.md) · [Setup](docs/setup.md) · [Architecture and data removal](docs/architecture.md) · [Troubleshooting](docs/troubleshooting.md)

[Changelog](CHANGELOG.md) · [Report a vulnerability](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## License

[Apache License 2.0](LICENSE). The interface and shared services come from [Agent Hub](https://github.com/konnnyakuimo2000/agent-hub) (Apache-2.0).
