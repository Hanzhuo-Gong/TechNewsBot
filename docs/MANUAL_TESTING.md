# Live verification and screenshots

Offline tests cannot prove Discord permissions, OpenAI account access, live ranking quality, or public repository visibility. Run these checks in your own test server after configuring `.env`.

1. Start `tech_news_bot.py`. Confirm a `bot_ready` JSON log appears.
2. Send `!news`. Confirm recent technology stories appear with source links, or a clear explanation if no candidates qualify. Check each story's relevance and source.
3. After the cooldown, send `!news Python`, then `!news AI, cybersecurity`. Confirm articles concern at least one requested topic, rather than merely mentioning it.
4. Try an obscure topic and six comma-separated topics. Confirm helpful empty-result and input-limit messages.
5. Send two news requests quickly. Confirm cooldown/concurrency messages.
6. Open source links and compare summaries to their article text. A blocked or non-HTML source should show that content or a summary is unavailable.
7. Open the GitHub repository in a signed-out/private browser. Confirm that its Code tab and files are accessible.

## Screenshots for the README

Capture actual successful Discord command results for `!news` and `!news Python` after the live checks. Crop out unrelated conversations, member details, and private server information. Never include `.env`, tokens, or developer portal credentials.

Save approved images as `docs/screenshots/general-news.png` and `docs/screenshots/topic-news.png`, then add these lines to the README:

```markdown
![General technology news command](docs/screenshots/general-news.png)
![Python topic news command](docs/screenshots/topic-news.png)
```

Screenshots are not included yet because the implementation was tested offline without sending Discord messages. Do not use fabricated output as evidence of a live command.
