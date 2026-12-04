"""Discord command adapter. Run this file to start the bot."""
import asyncio
import logging
import os
from pathlib import Path

import discord
import httpx
from discord.ext import commands
from dotenv import load_dotenv
from openai import OpenAIError

from ai_evaluator import rank_articles, summarize_articles
from article_fetcher import fetch_article_content
from logging_config import configure_logging
from openai_errors import describe_openai_error
from news_service import filter_candidates, get_top_news, merge_articles, search_topic

logger = logging.getLogger(__name__)
NEWS_LIMIT = 5
MAX_TOPICS = 5
MAX_TOPIC_CHARS = 100
VERIFICATION_LIMIT = 15

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents,
                   allowed_mentions=discord.AllowedMentions.none())


@bot.event
async def on_ready() -> None:
    logger.info("bot_ready")


async def send_text(ctx: commands.Context, text: str) -> None:
    """Deliver all content within Discord's 2,000 character limit."""
    while text:
        end = min(len(text), 2000)
        if end < len(text):
            boundary = text.rfind("\n", 0, end)
            if boundary > 0:
                end = boundary + 1
        await ctx.send(text[:end])
        text = text[end:]


@bot.command()
@commands.max_concurrency(1, per=commands.BucketType.user, wait=False)
@commands.cooldown(1, 30, commands.BucketType.user)
async def news(ctx: commands.Context, *, topics: str | None = None) -> None:
    """Get general tech news or search up to five comma-separated topics."""
    topic_list = list(dict.fromkeys(
        " ".join(topic.split()) for topic in (topics or "").split(",") if topic.strip()
    ))
    if topics is not None and not topic_list:
        await ctx.send("Please enter a valid topic, for example: !news Python")
        return
    if len(topic_list) > MAX_TOPICS or any(len(t) > MAX_TOPIC_CHARS for t in topic_list):
        await ctx.send("Please use up to 5 topics, each at most 100 characters.")
        return
    ai_stage = "preliminary_ranking"
    try:
        async with ctx.typing():
            async with httpx.AsyncClient(timeout=15.0) as client:
                if topic_list:
                    results = await asyncio.gather(
                        *(search_topic(client, topic) for topic in topic_list),
                        return_exceptions=True,
                    )
                    successful = [r for r in results if isinstance(r, list)]
                    if len(successful) < len(results):
                        logger.warning("topic_search_partial_failure")
                        await ctx.send("Some topic searches failed; showing available results.")
                    if not successful:
                        await ctx.send("Unable to fetch news right now. Please try again later.")
                        return
                    candidates = merge_articles(successful)
                else:
                    candidates = await get_top_news(client)
                candidates = filter_candidates(candidates)
                logger.info("candidates_retrieved", extra={"count": len(candidates)})
                if not candidates:
                    await ctx.send("No matching Hacker News articles found in the last 7 days.")
                    return
                preliminary = await rank_articles(candidates, topic_list, preliminary=True)
                verification = preliminary[:VERIFICATION_LIMIT]
                contents = await asyncio.gather(
                    *(fetch_article_content(client, a["url"]) for a in verification)
                )
                for article, content in zip(verification, contents):
                    article["content"] = content or ""
            # Final verification uses the downloaded content and requires direct relevance,
            # a score of at least 80, and evidence present in the supplied source text.
            ai_stage = "final_verification"
            ranked = await rank_articles(verification, topic_list)
            articles = ranked[:NEWS_LIMIT]
            if not articles:
                await ctx.send("No articles met the AI relevance requirements. Try broader topics.")
                return
            summaries = {}
            try:
                with_content = [a for a in articles if a.get("content")]
                if with_content:
                    summaries = await summarize_articles(with_content)
            except OpenAIError as error:
                metadata, _ = describe_openai_error(error)
                logger.warning("summary_unavailable", extra={**metadata, "ai_stage": "summarization"})
            except (ValueError, KeyError, TypeError):
                logger.warning("summary_unavailable")
            heading = "News: " + ", ".join(topic_list) if topic_list else "Top Tech News"
            await ctx.send(f"**{discord.utils.escape_markdown(heading)}**")
            for index, article in enumerate(articles, 1):
                summary = summaries.get(str(article["id"]), {})
                points = "\n".join("• " + discord.utils.escape_markdown(p)
                                   for p in summary.get("key_points", []))
                explanation = summary.get("why_it_matters", "Summary unavailable.")
                if not article.get("content"):
                    explanation = "Full article content unavailable; relevance checked using metadata."
                title = discord.utils.escape_markdown(article["title"])
                await send_text(ctx, (
                    f"**{index}. {title}**\n"
                    f"**AI Score:** {article['ai_score']}/100\n\n"
                    f"**Key Points**\n{points or 'Unavailable'}\n\n"
                    f"**Why It Matters**\n{discord.utils.escape_markdown(explanation)}\n\n"
                    f"**Source:** <{article['url']}>"
                ))
    except httpx.HTTPError:
        logger.warning("news_api_unavailable")
        await ctx.send("Unable to fetch news right now. Please try again later.")
    except OpenAIError as error:
        metadata, message = describe_openai_error(error)
        logger.warning("ai_api_unavailable", extra={**metadata, "ai_stage": ai_stage})
        await ctx.send(message)
    except (ValueError, KeyError, TypeError):
        logger.warning("invalid_upstream_response")
        await ctx.send("The news service returned an invalid response. Please try again later.")


@bot.command()
async def whoistheauthor(ctx: commands.Context) -> None:
    """Show the project author and source repository."""
    await ctx.send("Created by Hanzhuo Gong: https://github.com/Hanzhuo-Gong/TechNewsBot")


@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError) -> None:
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(f"Please try again in {error.retry_after:.0f} seconds.")
    elif isinstance(error, commands.MaxConcurrencyReached):
        await ctx.send("Your previous news request is still running.")
    elif isinstance(error, commands.CommandNotFound):
        await ctx.send("Unknown command. Try !help or !news.")
    else:
        logger.error("command_failed", extra={"error_type": type(error).__name__})
        await ctx.send("Unable to complete that command right now.")


def main() -> None:
    load_dotenv(Path(__file__).with_name(".env"))
    configure_logging()
    for variable in ("DISCORD_TOKEN", "OPENAI_API_KEY"):
        if not os.getenv(variable):
            raise RuntimeError(f"{variable} is missing; configure your .env file")
    bot.run(os.environ["DISCORD_TOKEN"], log_handler=None)


if __name__ == "__main__":
    main()
