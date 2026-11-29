import os
import discord
import httpx  # httpx allows Python to send HTTP requests to APIs.
import asyncio
from discord.ext import commands
from dotenv import load_dotenv
from itertools import zip_longest
from datetime import datetime, timedelta, timezone
from ai_evaluator import summarize_articles, rank_articles
from openai import OpenAIError
from article_fetcher import fetch_article_content
from urllib.parse import urlparse

# Load environment variables
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")

# Number of articles to display
CANDIDATE_LIMIT = 20  # Articles retrieved per topic
NEWS_LIMIT = 5  # how many articles to display
NEWS_DAYS = 7  # how many days back to search for articles
DISCORD_MAX_MESSAGE_LENGTH = 2000  # Discord's message character limit

HN_TOP_URL = "https://hacker-news.firebaseio.com/v0/topstories.json"
HN_ITEM_URL = "https://hacker-news.firebaseio.com/v0/item/{}.json"
# HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search"
HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"

# Filter the search results to exclude retail product pages, which are often not relevant to tech news.
RETAIL_URL_RULES = {
    "amazon.com": ["/dp/", "/gp/product/"],
    "ebay.com": ["/itm/"],
    "walmart.com": ["/ip/"],
    "bestbuy.com": ["/site/"],
    "target.com": ["/p/"],
    "etsy.com": ["/listing/"],
    "newegg.com": ["/p/"],
    "aliexpress.com": ["/item/"],
    "costco.com": [".product."],
}


# Configure bot intents
intents = discord.Intents.default()
intents.message_content = True

# Create bot instance
bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user}")
    print("Bot is ready!")


async def get_top_news(client):
    """Fetch general top stories from Hacker News."""

    response = await client.get(HN_TOP_URL)
    response.raise_for_status()

    story_ids = response.json()[:CANDIDATE_LIMIT]
    articles = []

    for story_id in story_ids:
        response = await client.get(HN_ITEM_URL.format(story_id))
        response.raise_for_status()

        story = response.json()

        if not story or not story.get("title"):
            continue

        articles.append(
            {
                "id": str(story_id),
                "title": story["title"],
                "url": story.get("url")
                or (f"https://news.ycombinator.com/item?id={story_id}"),
                "published": (
                    datetime.fromtimestamp(story["time"], timezone.utc).isoformat()
                    if story.get("time")
                    else None
                ),
                "story_text": story.get("text") or "",
                "points": story.get("score") or 0,
                "num_comments": story.get("descendants") or 0,
            }
        )

    return articles


async def search_topic(client, topic):
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=NEWS_DAYS)
    cutoff_timestamp = int(cutoff_date.timestamp())

    # Remove unnecessary whitespace.
    topic = " ".join(topic.split())

    # Choose the search strategy.
    if len(topic.split()) == 1:
        search_query = f'"{topic}"'
        search_mode = "exact"
    else:
        search_query = topic
        search_mode = "flexible"

    print(f"Search topic: {topic}")
    print(f"Search mode: {search_mode}")
    print(f"Search query: {search_query}")

    params = {
        "query": search_query,
        "tags": "story",
        "hitsPerPage": CANDIDATE_LIMIT,
        "numericFilters": f"created_at_i>={cutoff_timestamp}",
    }

    response = await client.get(HN_SEARCH_URL, params=params)
    response.raise_for_status()

    articles = []

    for story in response.json().get("hits", []):
        if not story.get("title"):
            continue

        story_id = story["objectID"]

        articles.append(
            {
                "id": story_id,
                "title": story["title"],
                "url": story.get("url")
                or f"https://news.ycombinator.com/item?id={story_id}",
                "published": story.get("created_at"),
                "story_text": story.get("story_text") or "",
                "points": story.get("points") or 0,
                "num_comments": story.get("num_comments") or 0,
            }
        )

    print(f"Retrieved {len(articles)} articles for {topic}")

    return articles


def merge_articles(results):
    """Remove duplicates and balance results across topics."""

    seen_ids = set()
    seen_titles = set()
    merged = []

    for group in zip_longest(*results):
        for article in group:
            if article is None:
                continue

            article_id = article["id"]

            normalized_title = " ".join(article["title"].lower().split())

            if article_id in seen_ids or normalized_title in seen_titles:
                continue

            seen_ids.add(article_id)
            seen_titles.add(normalized_title)

            merged.append(article)

            # if len(merged) >= NEWS_LIMIT:
            # return merged

    return merged


def is_retail_listing(url):
    """Determine whether a URL is a known retail listing."""

    parsed_url = urlparse(url)

    domain = (parsed_url.hostname or "").lower()
    path = parsed_url.path.lower()

    for retail_domain, patterns in RETAIL_URL_RULES.items():

        if domain == retail_domain or domain.endswith("." + retail_domain):
            if any(pattern in path for pattern in patterns):
                return True

    return False


def filter_candidates(articles):
    """Remove unwanted articles before AI evaluation."""

    filtered = []

    for article in articles:

        if is_retail_listing(article["url"]):
            print(f"Rejected retail listing: {article['title']}")
            continue

        filtered.append(article)

    return filtered


@bot.command()
async def news(ctx, *, topics: str = None):
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:

            if not topics or not topics.strip():
                topic_list = []
                candidates = await get_top_news(client)
                heading = "Top Tech News"

            else:
                topic_list = [
                    topic.strip() for topic in topics.split(",") if topic.strip()
                ]

                if not topic_list:
                    await ctx.send("Please enter a valid topic.")
                    return

                if len(topic_list) > 5:
                    await ctx.send("Please use up to 5 topics.")
                    return

                results = await asyncio.gather(
                    *[search_topic(client, topic) for topic in topic_list]
                )

                candidates = merge_articles(results)
                heading = "News: " + ", ".join(topic_list)

        # Remove unwanted retail listings.
        candidates = filter_candidates(candidates)

        # Check whether we retrieved any candidates.
        if not candidates:
            await ctx.send("No matching Hacker News articles found.")
            return

        print(f"Retrieved {len(candidates)} candidate articles.")

        # Ask OpenAI to evaluate and rank the candidates.
        ranked_articles = await rank_articles(candidates, topic_list)

        # Select the best five articles.
        articles = ranked_articles[:NEWS_LIMIT]

        print(f"Qualified articles: {len(ranked_articles)}")
        print(f"Selected articles: {len(articles)}")

        if not articles:
            await ctx.send("No articles met the AI relevance requirements.")
            return

        # Print ranking information for debugging.
        for article in articles:
            print(f"Score: {article['ai_score']} | " f"{article['title']}")

            print(f"Reason: " f"{article['ai_evaluation'].get('reason', '')}")

        # Fetch the full text of each selected article.
        async with httpx.AsyncClient(timeout=15.0) as client:
            contents = await asyncio.gather(
                *[fetch_article_content(client, article["url"]) for article in articles]
            )

        # Attach extracted content to each article.
        for article, content in zip(articles, contents):
            article["content"] = content or ""

        # Ask OpenAI to analyze the articles.
        summaries = await summarize_articles(articles)

        await ctx.send(f"**{heading}**")

        for index, article in enumerate(articles, start=1):
            summary = summaries.get(str(article["id"]), {})

            key_points = summary.get("key_points", [])
            why_it_matters = summary.get("why_it_matters", "Analysis unavailable.")

            if not article.get("content"):
                key_points = []
                why_it_matters = "Full article content could not be retrieved."

            points_text = "\n".join(f"• {point}" for point in key_points)

            message = (
                f"**{index}. {article['title']}**\n\n"
                f"**AI Score:** {article['ai_score']}/100\n\n"
                f"**📌 Key Points**\n"
                f"{points_text or 'Unavailable'}\n\n"
                f"**💡 Why It Matters**\n"
                f"{why_it_matters}\n\n"
                f"**🔗 Source:** {article['url']}"
            )

            if len(message) <= DISCORD_MAX_MESSAGE_LENGTH:
                await ctx.send(message)
            else:
                # Temporary fallback for long messages.
                await ctx.send(f"**{index}. {article['title']}**\n" f"{article['url']}")
                await ctx.send(message[: DISCORD_MAX_MESSAGE_LENGTH - 100])

    except httpx.HTTPError as error:
        print(f"News API error: {error}")
        await ctx.send("Unable to fetch news right now.")
    except OpenAIError as error:
        print(f"OpenAI API error: {error}")
        await ctx.send("Unable to summarize articles right now.")
    except (ValueError, KeyError, TypeError) as error:
        print(f"AI response processing error: {error}")
        await ctx.send("Unable to process the AI evaluation.")


@bot.command()
async def whoistheauthor(ctx):
    await ctx.send(
        "Just thinking about him makes my blood boil. "
        "Making me implement all those weird-ass functions... "
        "I swear I want to reach through the screen and punch him in the face!"
    )


if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing from .env")

bot.run(TOKEN)
