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
    """Generate summaries based on article content."""

    article_data = [
        {
            "id": article["id"],
            "title": article["title"],
            "content": article.get("content", "")
        }
        for article in articles
    ]

    response = client.responses.create(
        model="gpt-4.1-mini",
        instructions=(
            "You are a technology news analyst. "
            "Analyze the provided article content. "
            "For each article, identify 2-3 important key points "
            "and explain why the article matters to developers. "
            "Include technical details when supported by the text. "
            "Never invent facts or unsupported comparisons. "
            "If article content is missing, clearly state that "
            "a detailed summary is unavailable. "
            "Return a JSON object with a 'summaries' array. "
            "Each entry must contain 'id', 'key_points' "
            "(an array of strings), and 'why_it_matters' "
            "(a string)."
        ),
        input=(
            "Return valid JSON for these articles:\n"
            + json.dumps(article_data)
        ),
        text={"format": {"type": "json_object"}}
    )

    data = json.loads(response.output_text)

    return {
        str(item["id"]): {
            "key_points": item["key_points"],
            "why_it_matters": item["why_it_matters"]
        }
        for item in data["summaries"]
    }
    
async def summarize_articles(articles):
    """Run the OpenAI request without blocking Discord."""

    return await asyncio.to_thread(
        _summarize_articles,
        articles
    )
