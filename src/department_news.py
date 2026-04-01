import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import LANGUAGE_NAMES
from .llm_providers import get_llm_provider
from .logger import setup_logger
from .news.fetcher import NewsFetcher
from .news.story_history import StoryHistoryStore, dedupe_story_items, stories_match
from .news.web_search import WebSearchTool, get_search_tool_definition

logger = setup_logger(__name__)

DEPARTMENT_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "hr": {
        "label": "HR",
        "title": "AI News on HR",
        "recipient_env": "EMAIL_HR_TO",
        "domains": [
            "hr", "human resources", "talent", "recruiting", "hiring",
            "workforce", "people analytics", "employee experience", "l&d",
            "learning and development", "talent acquisition", "onboarding",
        ],
        "global_query": "https://news.google.com/rss/search?q=%28HR+OR+%22human+resources%22+OR+talent+OR+recruiting+OR+%22people+analytics%22+OR+%22employee+experience%22%29+%28AI+OR+GenAI+OR+LLM+OR+automation+OR+agentic%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
        "india_query": "https://news.google.com/rss/search?q=%28HR+OR+%22human+resources%22+OR+talent+OR+hiring+OR+recruiting+OR+workforce%29+%28AI+OR+GenAI+OR+automation+OR+agentic%29+India+when%3A2d&hl=en-IN&gl=IN&ceid=IN%3Aen",
        "research_query": "https://news.google.com/rss/search?q=%28Gartner+OR+McKinsey+OR+Deloitte+OR+Forrester+OR+BCG+OR+SHRM%29+%28HR+OR+workforce+OR+talent%29+%28AI+OR+automation+OR+GenAI%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
    },
    "finance": {
        "label": "Finance",
        "title": "AI News on Finance",
        "recipient_env": "EMAIL_FINANCE_TO",
        "domains": [
            "finance", "financial", "cfo", "accounting", "treasury", "audit",
            "risk", "payments", "banking", "finops", "fp&a", "reconciliation",
        ],
        "global_query": "https://news.google.com/rss/search?q=%28finance+OR+financial+OR+CFO+OR+accounting+OR+treasury+OR+audit+OR+risk+OR+payments+OR+banking%29+%28AI+OR+GenAI+OR+LLM+OR+automation+OR+agentic%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
        "india_query": "https://news.google.com/rss/search?q=%28finance+OR+financial+OR+CFO+OR+accounting+OR+treasury+OR+audit+OR+payments+OR+banking+OR+FinOps%29+%28AI+OR+GenAI+OR+automation+OR+agentic%29+India+when%3A2d&hl=en-IN&gl=IN&ceid=IN%3Aen",
        "research_query": "https://news.google.com/rss/search?q=%28Gartner+OR+McKinsey+OR+Deloitte+OR+Forrester+OR+IDC+OR+BCG%29+%28finance+OR+CFO+OR+accounting+OR+risk+OR+treasury%29+%28AI+OR+automation+OR+GenAI%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
    },
    "sales": {
        "label": "Sales",
        "title": "AI News on Sales",
        "recipient_env": "EMAIL_SALES_TO",
        "domains": [
            "sales", "revenue", "crm", "revops", "sales enablement",
            "prospecting", "customer success", "go to market", "gtm",
            "pipeline", "lead generation", "deal desk",
        ],
        "global_query": "https://news.google.com/rss/search?q=%28sales+OR+revenue+OR+CRM+OR+RevOps+OR+%22sales+enablement%22+OR+prospecting+OR+%22go+to+market%22+OR+%22customer+success%22%29+%28AI+OR+GenAI+OR+LLM+OR+automation+OR+agentic%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
        "india_query": "https://news.google.com/rss/search?q=%28sales+OR+revenue+OR+CRM+OR+RevOps+OR+%22sales+enablement%22+OR+prospecting+OR+%22go+to+market%22%29+%28AI+OR+GenAI+OR+automation+OR+agentic%29+India+when%3A2d&hl=en-IN&gl=IN&ceid=IN%3Aen",
        "research_query": "https://news.google.com/rss/search?q=%28Gartner+OR+McKinsey+OR+Deloitte+OR+Forrester+OR+IDC+OR+BCG%29+%28sales+OR+revenue+OR+CRM+OR+RevOps+OR+GTM%29+%28AI+OR+automation+OR+GenAI%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
    },
}

class DepartmentNewsFetcher:
    def __init__(self):
        self.feed_fetcher = NewsFetcher()
        self.ai_keywords = [
            "ai", "artificial intelligence", "genai", "generative ai", "llm",
            "agent", "agentic", "automation", "copilot", "machine learning",
        ]
        self.impact_keywords = [
            "launch", "launched", "release", "released", "announced", "unveiled",
            "raises", "raised", "funding", "partnership", "deployment", "rollout",
            "adoption", "pilot", "strategy", "report", "survey", "benchmark",
            "integration", "expansion", "productivity",
        ]

    def _calculate_relevance_score(self, item: Dict[str, str], department: str, is_domestic: bool) -> int:
        profile = DEPARTMENT_DEFINITIONS[department]
        source = item.get("source", "").lower()
        text = " ".join([item.get("title", ""), item.get("description", ""), source]).lower()

        has_ai = any(keyword in text for keyword in self.ai_keywords)
        has_department = any(keyword in text for keyword in profile["domains"])
        has_impact = any(keyword in text for keyword in self.impact_keywords)
        has_strategy = any(keyword in text for keyword in ["gartner", "mckinsey", "deloitte", "forrester", "bcg", "idc", "research", "survey", "report"])

        if not has_ai or not has_department:
            return 0

        score = 4 + 5
        if has_impact:
            score += 3
        if has_strategy:
            score += 2
        if is_domestic:
            score += 2
        return score

    def _filter_and_rank_news(
        self,
        items: List[Dict[str, str]],
        department: str,
        max_age_hours: int,
        is_domestic: bool,
    ) -> List[Dict[str, str]]:
        now_utc = datetime.now(timezone.utc)
        filtered: List[Dict[str, Any]] = []
        for item in items:
            freshness = self.feed_fetcher.verify_item_freshness(item, max_age_hours=max_age_hours, now=now_utc)
            if not freshness:
                continue
            score = self._calculate_relevance_score(item, department=department, is_domestic=is_domestic)
            if score < 9:
                continue
            enriched = dict(item)
            enriched["published_iso"] = str(freshness["published_iso"])
            enriched["age_hours"] = float(freshness["age_hours"])
            enriched["freshness_verified"] = True
            enriched["_published_iso"] = freshness["published_iso"]
            enriched["_score"] = score
            filtered.append(enriched)

        filtered.sort(key=lambda item: (item["_score"], item["_published_iso"]), reverse=True)
        deduped = dedupe_story_items(filtered)
        for item in deduped:
            item.pop("_published_iso", None)
            item.pop("_score", None)
        return deduped

    def fetch_recent_news(self, department: str, max_items_per_source: int = 20, max_age_hours: int = 24) -> Dict[str, List[Dict[str, str]]]:
        profile = DEPARTMENT_DEFINITIONS[department]
        items_global = []
        items_india = []

        logger.info(
            "Fetching department news (department=%s, max_items_per_source=%s, max_age_hours=%s)",
            department,
            max_items_per_source,
            max_age_hours,
        )

        for source_name, feed_url in {
            f"{profile['label']} Global": profile["global_query"],
            f"{profile['label']} Research": profile["research_query"],
        }.items():
            for item in self.feed_fetcher.fetch_rss_feed(feed_url, max_items_per_source):
                item["source"] = source_name
                items_global.append(item)

        for item in self.feed_fetcher.fetch_rss_feed(profile["india_query"], max_items_per_source):
            item["source"] = f"{profile['label']} India"
            items_india.append(item)

        return {
            "international": self._filter_and_rank_news(items_global, department, max_age_hours, False),
            "domestic": self._filter_and_rank_news(items_india, department, max_age_hours, True),
        }

class DepartmentNewsGenerator:
    def __init__(
        self,
        provider_name: str,
        api_key: Optional[str],
        model: Optional[str],
        enable_web_search: bool,
        fallback_provider_name: Optional[str] = None,
        fallback_api_key: Optional[str] = None,
        fallback_model: Optional[str] = None,
        output_dir: str = "output",
        max_age_hours: int = 24,
        repeat_window_hours: int = 336,
        min_selected_items: int = 6,
        max_selected_items: int = 10,
        newsletter_title: str = "ARK Infosolutions Pvt Ltd Newsletter",
    ):
        self.provider = get_llm_provider(
            provider_name=provider_name,
            api_key=api_key,
            model=model,
            fallback_provider_name=fallback_provider_name,
            fallback_api_key=fallback_api_key,
            fallback_model=fallback_model,
        )
        self.enable_web_search = enable_web_search
        self.search_tool = WebSearchTool() if enable_web_search else None
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.fetcher = DepartmentNewsFetcher()
        self.max_age_hours = max_age_hours
        self.repeat_window_hours = repeat_window_hours
        self.min_selected_items = min_selected_items
        self.max_selected_items = max_selected_items
        self.newsletter_title = newsletter_title
        self.last_selected_items: List[Dict[str, Any]] = []
        self.last_selected_count = 0
        self.last_repeat_filtered_count = 0
        self.last_stale_filtered_count = 0
        self.last_history_entry_count = 0

    def _history_store(self, department: str) -> StoryHistoryStore:
        return StoryHistoryStore(
            output_dir=str(self.output_dir / "department_news" / department),
            repeat_window_hours=self.repeat_window_hours,
        )

    def _parse_recipients(self, value: str) -> List[str]:
        if not value:
            return []
        normalized = value.replace(";", ",")
        return [item.strip() for item in normalized.split(",") if item.strip()]

    def get_department_recipients(self, department: str) -> List[str]:
        return self._parse_recipients(os.getenv(DEPARTMENT_DEFINITIONS[department]["recipient_env"], ""))

    def _handle_tool_call(self, tool_name: str, tool_input: Dict[str, Any], *_args) -> str:
        if tool_name != "web_search" or not self.search_tool:
            return "Tool unavailable."
        query = tool_input.get("query", "").strip()
        max_results = int(tool_input.get("max_results", 5))
        if not query:
            return "Missing search query."
        results = self.search_tool.search_news(query=query, max_results=max_results)
        if not results:
            return "No web search results found."
        return "\n\n".join(
            f"{index}. {item.get('title', 'Untitled')}\nSnippet: {item.get('snippet', '')}\nURL: {item.get('url', '')}"
            for index, item in enumerate(results, start=1)
        )

    def _focus_instructions(self, department: str) -> str:
        profile = DEPARTMENT_DEFINITIONS[department]
        focus_text = ", ".join(profile["domains"][:8])
        return (
            "## REQUIRED FOCUS\n"
            f"Only include stories directly relevant to {profile['label']} leaders and teams, such as: {focus_text}.\n\n"
            "## HARD RULES\n"
            f"- Reject items older than {self.max_age_hours} hours\n"
            "- Do not include generic AI news unless the department-specific business impact is obvious\n"
            "- Prefer deployments, tools, partnerships, benchmarks, analyst reports, and institution-backed insights\n"
            "- Include both India and global coverage when available\n"
            "- Avoid broad tech news with no clear department relevance\n"
        )

    def _format_news_with_ids(self, news_data: Dict[str, List[Dict[str, str]]]) -> Tuple[str, Dict[str, Dict[str, Any]]]:
        formatted = "# Department AI News Items for Selection\n\n"
        news_items: Dict[str, Dict[str, Any]] = {}

        for index, item in enumerate(news_data["international"], start=1):
            news_id = f"INT-{index}"
            stored_item = dict(item)
            stored_item["_market_scope"] = "global"
            news_items[news_id] = stored_item
            formatted += f"### [{news_id}] {stored_item['title']}\n"
            formatted += f"**Source:** {stored_item['source']}\n"
            if stored_item.get("description"):
                formatted += f"**Description:** {stored_item['description'][:400]}...\n"
            if stored_item.get("published"):
                formatted += f"**Published:** {stored_item.get('published', '')}\n"
            if stored_item.get("freshness_verified"):
                formatted += f"**AgeHours:** {stored_item.get('age_hours', 0)}\n"
            formatted += "\n"

        for index, item in enumerate(news_data["domestic"], start=1):
            news_id = f"DOM-{index}"
            stored_item = dict(item)
            stored_item["_market_scope"] = "india"
            news_items[news_id] = stored_item
            formatted += f"### [{news_id}] {stored_item['title']}\n"
            formatted += f"**Source:** {stored_item['source']}\n"
            if stored_item.get("description"):
                formatted += f"**Description:** {stored_item['description'][:400]}...\n"
            if stored_item.get("published"):
                formatted += f"**Published:** {stored_item.get('published', '')}\n"
            if stored_item.get("freshness_verified"):
                formatted += f"**AgeHours:** {stored_item.get('age_hours', 0)}\n"
            formatted += "\n"

        return formatted, news_items

    def _dedupe_selected_ids(self, selected_ids: List[str], news_items: Dict[str, Dict[str, Any]]) -> List[str]:
        deduped_ids: List[str] = []
        seen_items: List[Dict[str, Any]] = []
        for news_id in selected_ids:
            item = news_items.get(news_id)
            if not item:
                continue
            if any(stories_match(item, seen_item) for seen_item in seen_items):
                continue
            deduped_ids.append(news_id)
            seen_items.append(item)
        return deduped_ids

    def _filter_selected_ids_against_history(
        self,
        selected_ids: List[str],
        news_items: Dict[str, Dict[str, Any]],
        story_history: StoryHistoryStore,
    ) -> List[str]:
        filtered_ids: List[str] = []
        for news_id in selected_ids:
            item = news_items.get(news_id)
            if item and story_history.filter_recent([item]):
                filtered_ids.append(news_id)
        return filtered_ids

    def _filter_selected_ids_by_freshness(self, selected_ids: List[str], news_items: Dict[str, Dict[str, Any]]) -> Tuple[List[str], int]:
        filtered_ids: List[str] = []
        removed_count = 0
        now_utc = datetime.now(timezone.utc)
        for news_id in selected_ids:
            item = news_items.get(news_id)
            if not item:
                continue
            freshness = self.fetcher.feed_fetcher.verify_item_freshness(item, max_age_hours=self.max_age_hours, now=now_utc)
            if not freshness:
                removed_count += 1
                continue
            item["published_iso"] = str(freshness["published_iso"])
            item["age_hours"] = float(freshness["age_hours"])
            item["freshness_verified"] = True
            filtered_ids.append(news_id)
        return filtered_ids, removed_count

    def _cleanup_output(self, response_text: str) -> str:
        cleaned = re.sub(r"^\s*(I(?:'|’)ll|Here(?:'|’)s|Here is|Below is|Certainly|Sure)[^\n]*\n+", "", response_text, flags=re.IGNORECASE)
        return re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    def _apply_heading(self, response_text: str, department: str) -> str:
        title = f"# {self.newsletter_title}\n\n## {DEPARTMENT_DEFINITIONS[department]['title']}"
        cleaned = re.sub(r"^\s*#\s+.+$", "", response_text, count=1, flags=re.MULTILINE).lstrip()
        cleaned = re.sub(r"^\s*##\s+.+$", "", cleaned, count=1, flags=re.MULTILINE).lstrip()
        return f"{title}\n\n{cleaned}".strip()

    def _strip_model_preamble(self, response_text: str) -> str:
        cleaned = re.sub(
            r"^\s*(I(?:'|')?ll|Here(?:'|')?s|Here is|Below is|Certainly|Sure|Let me|I will|I'll work)[^\n]*\n+",
            "",
            response_text,
            flags=re.IGNORECASE,
        )
        first_heading = re.search(r"^\s*(#{1,3}\s+.+)$", cleaned, flags=re.MULTILINE)
        if first_heading and first_heading.start() > 0:
            cleaned = cleaned[first_heading.start():]
        return re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    def _write_digest_files(self, department: str, content: str, language: str) -> None:
        department_dir = self.output_dir / "department_news" / department
        department_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        (department_dir / f"{department}-ai-news-{language}-{timestamp}.md").write_text(content, encoding="utf-8")
        (department_dir / f"latest-{department}-{language}.md").write_text(content, encoding="utf-8")

    def generate_department_digest(self, department: str, language: str = "en", max_items_per_source: int = 20, max_tokens: int = 6000) -> str:
        story_history = self._history_store(department)
        self.last_history_entry_count = story_history.active_entry_count()
        self.last_selected_items = []
        self.last_selected_count = 0
        self.last_repeat_filtered_count = 0
        self.last_stale_filtered_count = 0

        logger.info(
            "Generating department digest (department=%s, language=%s, max_items_per_source=%s, max_age_hours=%s)",
            department,
            language,
            max_items_per_source,
            self.max_age_hours,
        )
        news_data = self.fetcher.fetch_recent_news(department=department, max_items_per_source=max_items_per_source, max_age_hours=self.max_age_hours)
        news_data["international"] = story_history.filter_recent(news_data["international"])
        international_filtered = story_history.last_filter_count
        news_data["domestic"] = story_history.filter_recent(news_data["domestic"])
        domestic_filtered = story_history.last_filter_count
        self.last_repeat_filtered_count = international_filtered + domestic_filtered

        if not news_data["international"] and not news_data["domestic"]:
            raise Exception(f"No usable {department.upper()} news items found.")

        formatted_news, news_items = self._format_news_with_ids(news_data)
        total_items = len(news_items)
        min_selected = min(self.min_selected_items, total_items)
        max_selected = min(self.max_selected_items, total_items)
        label = DEPARTMENT_DEFINITIONS[department]["label"]

        selection_prompt = (
            f"{formatted_news}\n\nYou are a senior {label} transformation analyst.\n"
            f"Select {min_selected}-{max_selected} strongest items that are directly relevant to {label} teams.\n"
            "Return ONLY a JSON array of IDs.\n"
            f"{self._focus_instructions(department)}"
        )
        selection_response = self.provider.generate(messages=[{"role": "user", "content": selection_prompt}], max_tokens=2500)
        json_match = re.search(r"\[[\s\S]*?\]", selection_response)
        if not json_match:
            selected_ids = list(news_items.keys())[:max_selected]
        else:
            try:
                selected_ids = [item_id for item_id in json.loads(json_match.group(0)) if item_id in news_items]
            except Exception:
                selected_ids = list(news_items.keys())[:max_selected]

        selected_ids = self._dedupe_selected_ids(selected_ids, news_items)
        selected_ids = self._filter_selected_ids_against_history(selected_ids, news_items, story_history)
        selected_ids, stale_removed = self._filter_selected_ids_by_freshness(selected_ids, news_items)
        self.last_stale_filtered_count = stale_removed
        selected_ids = self._dedupe_selected_ids(selected_ids, news_items)[:max_selected]
        if not selected_ids:
            raise Exception(f"No valid {department.upper()} stories remained after filtering.")

        self.last_selected_items = [news_items[item_id] for item_id in selected_ids]
        self.last_selected_count = len(self.last_selected_items)

        formatted_selected = "# Selected Department AI News Items\n\n"
        for news_id in selected_ids:
            item = news_items[news_id]
            formatted_selected += (
                f"### [{news_id}] {item['title']}\n"
                f"**Source:** {item['source']}\n"
                f"**Market:** {item.get('_market_scope', 'global')}\n"
                f"**Description:** {item.get('description', '')[:400]}\n"
                f"**Link:** {item['link']}\n"
                f"**Published:** {item.get('published', '')}\n\n"
            )

        summary_prompt = (
            f"You are a senior {label} strategy analyst creating a department-specific AI newsletter.\n\n"
            f"{formatted_selected}\n"
            f"Start the response with exactly:\n# {self.newsletter_title}\n\n## {DEPARTMENT_DEFINITIONS[department]['title']}\n\n"
            f"Use only these sections when they have stories:\n1. {label} - India\n2. {label} - Global\n3. {label} Research, Strategy & Market Intelligence\n\n"
            "For each story provide an informative headline, a 4-6 sentence summary, and Source: [Source Name](URL).\n"
            f"{self._focus_instructions(department)}"
        )

        if language and language.lower() != "en":
            language_name = LANGUAGE_NAMES.get(language.lower(), language.upper())
            summary_prompt += f"\n\nIMPORTANT: Write the newsletter entirely in {language_name}."

        if self.enable_web_search and self.search_tool:
            summary_prompt += "\n\nYou may use the web_search tool if needed."
            response_text = self.provider.generate_with_tools(
                messages=[{"role": "user", "content": summary_prompt}],
                tools=[get_search_tool_definition()],
                max_tokens=max_tokens,
                tool_handler=self._handle_tool_call,
            )
        else:
            response_text = self.provider.generate(messages=[{"role": "user", "content": summary_prompt}], max_tokens=max_tokens)

        response_text = self._apply_heading(
            self._strip_model_preamble(self._cleanup_output(response_text)),
            department,
        )
        self._write_digest_files(department, response_text, language)
        return response_text

    def record_selected_history(self, department: str, language: str = "en") -> int:
        if not self.last_selected_items:
            return 0
        store = self._history_store(department)
        recorded = store.record_sent_items(self.last_selected_items, language=language)
        self.last_history_entry_count = store.active_entry_count()
        return recorded
