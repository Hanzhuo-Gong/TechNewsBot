# 📰 Tech News Bot

A Python Discord bot that finds recent Hacker News stories, checks their relevance with OpenAI, and summarizes available article text for developers.

## 💬 Commands

| Command | Behavior |
| --- | --- |
| `!news` | Find recent general technology news |
| `!news Python` | Find stories directly about Python |
| `!news AI, cybersecurity` | Search up to five comma-separated topics |
| `!whoistheauthor` | Show the author and repository |
| `!help` | List commands |

Results cover the last seven days and include up to five articles. Fewer results are returned when stories do not meet the relevance requirements. Each user can run one news request at a time, with a 30-second cooldown.

## 🛠 Getting started

Requires Python 3.11 or newer available as `python` in Git Bash, a Discord bot token, and an OpenAI API key with access to `gpt-4.1-mini`. OpenAI API requests can incur charges.

```bash
git clone https://github.com/Hanzhuo-Gong/TechNewsBot.git
cd TechNewsBot
python -m venv .venv
source .venv/Scripts/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
```

These commands use **Git Bash on Windows**. After activation, your prompt should begin with `(.venv)`. The `cp -n` command keeps an existing `.env` file intact.

On macOS/Linux, create the environment with `python3 -m venv .venv` and activate it with `source .venv/bin/activate`. The remaining commands are the same.

Fill in `.env` locally:

```dotenv
DISCORD_TOKEN=your_discord_bot_token
OPENAI_API_KEY=your_openai_api_key
```

In the [Discord Developer Portal](https://discord.com/developers/applications), create an application and bot, enable **Message Content Intent** on its Bot page, and invite it to your test server with the `bot` scope and View Channels, Send Messages, and Read Message History permissions. Give it access to the channel where you will test commands.

Start the bot:

```bash
python tech_news_bot.py
```

Run this command with the virtual environment activated. Keep this terminal running. Use Ctrl+C to stop. Imports do not start the bot or make API requests. `.env` is resolved relative to the project files, so launching from another working directory still works.

## 🧠 How it works

1. Retrieve up to 50 top stories for general news, or up to 50 recent search hits per topic.
2. Exclude old stories, known retail listings, and duplicate IDs, titles, and normalized URLs. Multiple-topic results are interleaved.
3. Run preliminary AI screening using story metadata.
4. Download article text for up to 15 promising candidates, then verify relevance using the available text.
5. Require direct relevance, a relevance score of at least 80/100, and an evidence quote found in the supplied text. Topic searches must also name one of the requested topics. General news intentionally has no matched-topic requirement.
6. Rank accepted stories by relevance (60%), technical depth (15%), importance (15%), and practical value (10%). Summarize up to five accepted stories.

The displayed AI Score is this weighted score, not the relevance threshold or an objective accuracy rating. Article text is treated as untrusted input. Summaries are generated from retrieved text, and source links are always shown.

## 📁 Project structure

```text
tech_news_bot.py     Discord commands, presentation, startup
news_service.py      Hacker News APIs, filtering, deduplication
ai_evaluator.py     AI screening, verification, summary validation
article_fetcher.py   Best-effort HTML article extraction
logging_config.py   JSON operational logging
openai_errors.py    Safe API error classification
tests/test_bot.py   Offline regression tests
docs/               Manual verification and screenshot instructions
```

## 🧪 Tests

With the virtual environment activated, run:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Tests mock external services and do not require API keys, Discord access, or paid OpenAI requests. They cover the general command, topic search parameters, relevance gates, fabricated evidence, malformed AI output, duplicates, freshness, partial API failures, summary fallback, content extraction, and Discord message limits.

See [manual verification](docs/MANUAL_TESTING.md) for live checks and screenshot capture.

## ⚙️ Reliability and limitations

- AI ranking evaluates at most 10 articles per request, with at most two ranking requests in flight per command. Results are combined and sorted globally.
- News requests have a 15-second HTTP timeout. OpenAI requests have a 60-second timeout and up to two SDK retries. Multiple AI stages and retries can take longer than a minute overall.
- Individual Hacker News item failures are skipped. If one topic search fails, the bot reports that failure and uses successful searches.
- When article extraction fails, verification can use metadata with matching evidence; a detailed summary is explicitly unavailable. If summarization fails, accepted stories and source links are still delivered.
- Invalid scores, unknown AI IDs, fabricated evidence, and unrequested matched topics cannot pass final verification.
- Search results and AI decisions can vary. The 15-candidate verification budget may miss relevant stories. This bot does not guarantee five results or factual perfection.
- HTML extraction does not bypass paywalls, execute JavaScript, or support PDF articles.
- Deduplication applies within a request. Persistent history, scheduled delivery, and preferences are future P2 work.
- JSON logs record operational events, counts, and error types without logging API credentials, full article text, or raw API error bodies.

## 🔐 Secrets and version control

Never commit `.env`, tokens, or private screenshots. `.env.example` contains placeholders only. The ignore rules cover local environments, caches, and common credential filenames. They cannot remove a secret already committed: if one is exposed, revoke it at its provider and clean repository history before publishing.

Check your commit identity before committing:

```bash
git config user.name
git config user.email
git log -5 --format="%h %an <%ae>"
git status --short
```

The repository must be publicly accessible for an anonymous reviewer to clone it. A URL alone does not establish public visibility. No license is implied; choose a license before granting reuse rights.

## 🙋‍♂️ FAQ

**How do I activate the virtual environment again in Git Bash?**

From your project folder:

```bash
source .venv/Scripts/activate
```

**How do I leave the virtual environment?**

```bash
deactivate
```

**Why does `!news` sometimes return fewer than five stories?**

Only recent, unique stories that pass the final relevance checks are returned. Try a broader topic, or use `!news` for general technology news.

**What if AI evaluation fails?**

The bot reports authentication, quota, rate-limit, model-access, connection, and timeout failures separately. Check the terminal JSON log for `ai_stage`, `error_type`, `http_status`, and `error_code`. These fields exclude API keys and raw response bodies. After changing `.env` or updating the code, stop the bot with Ctrl+C and restart it with `python tech_news_bot.py`.
