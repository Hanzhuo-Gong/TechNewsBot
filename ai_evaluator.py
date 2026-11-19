import os
import json
import asyncio
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("OPENAI_API_KEY")
)


def _summarize_articles(articles):
    """Call OpenAI to summarize article headlines."""

    article_data = [
        {
            "id": article["id"],
            "title": article["title"]
        }
        for article in articles
    ]

    response = client.responses.create(
        model="gpt-4.1-mini",
        instructions=(
            "You are a technology news assistant. "
            "For each article, write one short sentence "
            "explaining what its headline indicates. "
            "Do not invent details that are not in the title. "
            "Return a JSON object containing a 'summaries' "
            "array. Each entry must contain 'id' and 'summary'."
        ),
        input=(
            "Return your response as a valid JSON object. "
            "Here are the articles to summarize:\n"
            + json.dumps(article_data)
),
        text={"format": {"type": "json_object"}}
    )

    data = json.loads(response.output_text)

    return {
        str(item["id"]): item["summary"]
        for item in data["summaries"]
    }
    
async def summarize_articles(articles):
    """Run the OpenAI request without blocking Discord."""

    return await asyncio.to_thread(
        _summarize_articles,
        articles
    )
