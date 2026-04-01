import os
import requests
from typing import List, Dict, Optional
from ..logger import setup_logger

logger = setup_logger(__name__)

class WebSearchTool:

    def __init__(self):

        self.search_api_url = "https://api.duckduckgo.com/"
        logger.info("WebSearchTool initialized")

    def search_news(self, query: str, max_results: int = 10) -> List[Dict[str, str]]:
        try:
            logger.info(f"Searching for: {query}")

            params = {
                'q': query,
                'format': 'json',
                'no_html': 1,
                't': 'ai-news-bot'
            }

            response = requests.get(self.search_api_url, params=params, timeout=10)
            response.raise_for_status()

            data = response.json()
            results = []

            if 'RelatedTopics' in data:
                for topic in data['RelatedTopics'][:max_results]:
                    if isinstance(topic, dict) and 'Text' in topic:
                        result = {
                            'title': topic.get('FirstURL', '').split('/')[-1].replace('_', ' '),
                            'snippet': topic.get('Text', ''),
                            'url': topic.get('FirstURL', '')
                        }
                        if result['snippet']:
                            results.append(result)

            if data.get('Abstract'):
                results.insert(0, {
                    'title': data.get('Heading', query),
                    'snippet': data['Abstract'],
                    'url': data.get('AbstractURL', '')
                })

            logger.info(f"Found {len(results)} search results")
            return results[:max_results]

        except Exception as e:
            logger.error(f"Search failed: {str(e)}", exc_info=True)
            return []

def get_search_tool_definition() -> Dict:
    return {
        "name": "web_search",
        "description": "Search the web for current AI news and information. Use this tool to find the most recent AI-related news, breakthroughs, product launches, and developments from 2025. This is essential for getting up-to-date information beyond the model's training data.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query to find relevant AI news. Examples: 'AI news 2025', 'OpenAI GPT updates', 'machine learning breakthroughs'"
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of search results to return (default: 10)",
                    "default": 10
                }
            },
            "required": ["query"]
        }
    }
