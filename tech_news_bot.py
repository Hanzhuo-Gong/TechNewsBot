import os
import discord
import httpx # httpx allows Python to send HTTP requests to APIs.
import asyncio
from discord.ext import commands
from dotenv import load_dotenv
from itertools import zip_longest
from datetime import datetime, timedelta, timezone

# Load environment variables
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")

# Number of articles to display
NEWS_LIMIT = 5  # how many articles to display
NEWS_DAYS = 7   # how many days back to search for articles

HN_TOP_URL = (
    "https://hacker-news.firebaseio.com/v0/topstories.json"
)
HN_ITEM_URL = (
    "https://hacker-news.firebaseio.com/v0/item/{}.json"
)
#HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search"
HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"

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

    story_ids = response.json()[:NEWS_LIMIT]
    articles = []

    for story_id in story_ids:
        response = await client.get(
            HN_ITEM_URL.format(story_id)
        )
        response.raise_for_status()

        story = response.json()

        if story and story.get("title"):
            articles.append({
                "id": str(story_id),
                "title": story["title"],
                "url": story.get("url") or (
                    f"https://news.ycombinator.com/item?id={story_id}"
                ),
                "published": datetime.fromtimestamp(
                    story["time"], timezone.utc
                ).isoformat() if story.get("time") else None
            })

    return articles

 
async def search_topic(client, topic):
    """Search for recent Hacker News stories."""

    # Calculate the earliest acceptable publication date
    cutoff_date = datetime.now(timezone.utc) - timedelta(
        days=NEWS_DAYS
    )

    # Convert datetime into a Unix timestamp
    cutoff_timestamp = int(cutoff_date.timestamp())

    params = {
        "query": f'"{topic}"',
        "tags": "story",
        "hitsPerPage": NEWS_LIMIT,
        "numericFilters": f"created_at_i>={cutoff_timestamp}"
    }

    response = await client.get(
        HN_SEARCH_URL, params=params
    )
    response.raise_for_status()

    articles = []

    for story in response.json().get("hits", []):
        if not story.get("title"):
            continue

        story_id = story["objectID"]

        articles.append({
            "id": story_id,
            "title": story["title"],
            "url": story.get("url") or (
                f"https://news.ycombinator.com/item?id={story_id}"
            ),
            "published": story.get("created_at")
        })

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

            normalized_title = " ".join(
                article["title"].lower().split()
            )

            if (
                article_id in seen_ids
                or normalized_title in seen_titles
            ):
                continue

            seen_ids.add(article_id)
            seen_titles.add(normalized_title)

            merged.append(article)

            if len(merged) >= NEWS_LIMIT:
                return merged

    return merged


@bot.command()
async def news(ctx, *, topics: str = None):
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:

            if not topics or not topics.strip():
                articles = await get_top_news(client)
                heading = "Top Tech News"

            else:
                topic_list = [
                    topic.strip()
                    for topic in topics.split(",")
                    if topic.strip()
                ]

                if not topic_list:
                    await ctx.send("Please enter a valid topic.")
                    return

                if len(topic_list) > 5:
                    await ctx.send("Please use up to 5 topics.")
                    return

                results = await asyncio.gather(
                    *[
                        search_topic(client, topic)
                        for topic in topic_list
                    ]
                )

                articles = merge_articles(results)
                heading = "News: " + ", ".join(topic_list)

        if not articles:
            await ctx.send(
                f"No recent Hacker News articles found for "
                f"'{topics}' in the last {NEWS_DAYS} days."
            )
            return

        message = f"**{heading}**\n\n"

        for index, article in enumerate(articles, start=1):
            message += (
                f"{index}. **{article['title']}**\n"
                f"{article['url']}\n\n"
            )

        await ctx.send(message[:2000])

    except httpx.HTTPError as error:
        print(f"News API error: {error}")
        await ctx.send("Unable to fetch news right now.")


@bot.command()
async def whoistheauthor(ctx):
    user_id = 613579114720264202
    await ctx.send(f"<@{user_id}> Just thinking about him makes my blood boil. "
    "Making me implement all those weird-ass functions... "
    "I swear I want to reach through the screen and punch him in the face!")

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing from .env")

bot.run(TOKEN)