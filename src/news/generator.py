from datetime import datetime, timezone
from typing import List, Optional, Dict, Tuple
import html
import json
import re
from ..logger import setup_logger
from ..config import LANGUAGE_NAMES
from .web_search import WebSearchTool, get_search_tool_definition
from .fetcher import NewsFetcher
from .story_history import StoryHistoryStore, stories_match
from ..llm_providers import get_llm_provider

logger = setup_logger(__name__)

class NewsGenerator:

    def __init__(
        self,
        provider_name: str = "claude",
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        fallback_provider_name: Optional[str] = None,
        fallback_api_key: Optional[str] = None,
        fallback_model: Optional[str] = None,
        enable_web_search: bool = False,
        focus_topics: Optional[List[str]] = None,
        max_age_hours: int = 24,
        newsletter_title: str = "ARK Infosolutions Pvt Ltd Newsletter",
        output_dir: str = "output",
        repeat_window_hours: int = 336,
        min_selected_items: int = 8,
        max_selected_items: int = 12,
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
        self.focus_topics = focus_topics or []
        self.max_age_hours = max_age_hours
        self.newsletter_title = newsletter_title
        self.repeat_window_hours = repeat_window_hours
        self.min_selected_items = min_selected_items
        self.max_selected_items = max_selected_items
        self.search_tool = WebSearchTool() if enable_web_search else None
        self.news_fetcher = NewsFetcher()
        self.story_history = StoryHistoryStore(
            output_dir=output_dir,
            repeat_window_hours=repeat_window_hours,
        )
        self.last_selected_items: List[Dict] = []
        self.last_selected_count = 0
        self.last_repeat_filtered_count = 0
        self.last_stale_filtered_count = 0
        self.last_history_entry_count = self.story_history.active_entry_count()
        logger.info(
            f"NewsGenerator initialized with {self.provider.provider_name} "
            f"(model: {self.provider.model}, web_search: {enable_web_search})"
        )

    def _handle_tool_call(self, tool_name: str, tool_input: Dict, *_args) -> str:

        if tool_name != "web_search" or not self.search_tool:
            logger.warning(f"Unsupported tool call: {tool_name}")
            return "Tool unavailable."

        query = tool_input.get("query", "").strip()
        max_results = int(tool_input.get("max_results", 10))
        if not query:
            return "Missing search query."

        results = self.search_tool.search_news(query=query, max_results=max_results)
        if not results:
            return "No web search results found."

        formatted_results = []
        for index, item in enumerate(results, start=1):
            formatted_results.append(
                f"{index}. {item.get('title', 'Untitled')}\n"
                f"Snippet: {item.get('snippet', '')}\n"
                f"URL: {item.get('url', '')}"
            )

        return "\n\n".join(formatted_results)

    def _format_news_with_ids(self, news_data: Dict) -> tuple:
        formatted = "# Recent AI News Items for Selection\n\n"
        news_items = {}
        item_id = 1

        if news_data['international']:
            formatted += "## International News\n\n"
            for item in news_data['international']:
                news_id = f"INT-{item_id}"
                stored_item = dict(item)
                stored_item["_market_scope"] = "global"
                news_items[news_id] = stored_item

                formatted += f"### [{news_id}] {stored_item['title']}\n"
                formatted += f"**Source:** {stored_item['source']}\n"
                if stored_item['description']:
                    formatted += f"**Description:** {stored_item['description'][:400]}...\n"
                if stored_item['published']:
                    formatted += f"**Published:** {stored_item['published']}\n"
                if stored_item.get('freshness_verified'):
                    formatted += f"**AgeHours:** {stored_item.get('age_hours', 0)}\n"
                formatted += "\n"
                item_id += 1

        if news_data['domestic']:
            formatted += "## Domestic News\n\n"
            item_id = 1
            for item in news_data['domestic']:
                news_id = f"DOM-{item_id}"
                stored_item = dict(item)
                stored_item["_market_scope"] = "india"
                news_items[news_id] = stored_item

                formatted += f"### [{news_id}] {stored_item['title']}\n"
                formatted += f"**Source:** {stored_item['source']}\n"
                if stored_item['description']:
                    formatted += f"**Description:** {stored_item['description'][:400]}...\n"
                if stored_item['published']:
                    formatted += f"**Published:** {stored_item['published']}\n"
                if stored_item.get('freshness_verified'):
                    formatted += f"**AgeHours:** {stored_item.get('age_hours', 0)}\n"
                formatted += "\n"
                item_id += 1

        return formatted, news_items

    def _focus_instructions(self) -> str:

        topics = "\n".join(f"- {topic}" for topic in self.focus_topics) if self.focus_topics else "- AI, EdTech, and technology"
        return (
            "## REQUIRED FOCUS\n"
            "Only include stories that are clearly relevant to these areas:\n"
            f"{topics}\n\n"
            "## HARD RULES\n"
            f"- Reject items older than {self.max_age_hours} hours\n"
            f"- Only use stories whose verified source timestamp is within the last {self.max_age_hours} hours\n"
            "- Reject duplicate coverage of the same underlying event\n"
            "- Cover both India and global stories\n\n"
            "## CTO RELEVANCE TEST\n"
            "Before including any story, ask: Would a CTO, tech lead, or AI practitioner care about this?\n"
            "- YES: New model from OpenAI/Anthropic/Google/Meta, new developer tool, AI infrastructure update, AI agent framework, significant research breakthrough\n"
            "- YES: India AI policy that affects tech companies, major AI deployment, IIT/IISc AI research with practical applications\n"
            "- YES: EdTech product using AI in a novel way, AI-powered assessment or tutoring tool launch\n"
            "- NO: University admission announcements, course listings, campus admin news\n"
            "- NO: School infrastructure upgrades, pre-primary unit approvals, out-of-school-kids stories\n"
            "- NO: Generic surveys (X% of people think AI will...), opinion pieces, commentary\n"
            "- NO: Random EdTech startup PR with no clear product differentiation\n"
            "- NO: Funding/M&A unless the product itself is significant\n"
            "- NO: CAG audit reports, governance reviews of random universities\n"
            "- NO: Conference announcements, award ceremonies, leadership interviews without substance\n"
        )

    def _is_edtech_story(self, item: Dict) -> bool:

        title_description_text = " ".join(
            [
                item.get("title", ""),
                item.get("description", ""),
            ]
        ).lower()
        core_edtech_keywords = [
            "edtech", "education technology", "learning platform", "classroom ai",
            "ai classroom", "student learning", "teacher app", "teaching-learning",
            "skilling", "upskilling", "tutoring", "assessment", "curriculum",
            "learning app", "digital learning", "adaptive learning", "courseware",
            "credential", "micro-credential", "learner", "campus ai", "ai-first campus",
            "gemini classroom", "chatgpt in classrooms", "career guidance app",
            "ai teachers", "ai teacher", "school app", "assessment suite",
            "education platform", "learning product",
            "byju", "upgrad", "unacademy", "physics wallah", "vedantu",
            "coursera", "udemy", "duolingo", "pearson", "instructure",
        ]
        ai_keywords = [
            " ai ", "artificial intelligence", "genai", "chatgpt", "gemini",
            "copilot", "llm", "agent", "agentic", "automation",
        ]
        education_context_keywords = [
            "student", "teacher", "school", "college", "university", "campus",
            "higher education", "exam", "classroom", "learning", "education",
        ]

        has_core_edtech = any(keyword in title_description_text for keyword in core_edtech_keywords)
        has_ai = any(keyword in title_description_text for keyword in ai_keywords)
        has_education_context = any(keyword in title_description_text for keyword in education_context_keywords)
        return has_core_edtech or (has_ai and has_education_context)

    def _edtech_priority_score(self, item: Dict) -> tuple:

        text = " ".join(
            [
                item.get("title", ""),
                item.get("description", ""),
                item.get("source", ""),
            ]
        ).lower()
        source = item.get("source", "").lower()
        market_scope = item.get("_market_scope", "global")
        published_iso = item.get("published_iso", "")

        score = 0
        text_has_strong_edtech_signal = self._is_edtech_story(item)
        if not text_has_strong_edtech_signal:
            return (-999, published_iso)
        if market_scope == "india":
            score += 4
        if "eteducation edtech" in source:
            score += 6
        elif "google news et education ai" in source or "google news et education campus" in source:
            score += 8
        elif "eteducation emerging technologies" in source:
            score += 3
        elif "eteducation" in source or "education times" in source:
            score += 4
        if "google news india edtech" in source or "google news india higher education" in source:
            score += 4
        if "google news global edtech" in source or "google news global higher education ai" in source:
            score += 3
        if any(keyword in text for keyword in ["ai", "genai", "llm", "artificial intelligence"]):
            score += 3
        if any(keyword in text for keyword in ["funding", "launch", "partnership", "curriculum", "assessment", "skilling", "upskilling", "university"]):
            score += 3
        return (score, published_iso)

    def _select_edtech_focus_items(self, news_items: Dict[str, Dict], limit: int = 6) -> List[Dict]:

        edtech_items = [dict(item) for item in news_items.values() if self._is_edtech_story(item)]
        edtech_items.sort(key=self._edtech_priority_score, reverse=True)
        return edtech_items[:limit]

    def _select_edtech_focus_ids(self, news_items: Dict[str, Dict], market_scope: str, limit: int = 1) -> List[str]:

        ranked: List[tuple] = []
        for news_id, item in news_items.items():
            if str(item.get("_market_scope", "global")).lower() != market_scope:
                continue
            if not self._is_edtech_story(item):
                continue
            score, published_iso = self._edtech_priority_score(item)
            if score < 8:
                continue
            ranked.append((score, published_iso, news_id))

        ranked.sort(reverse=True)
        return [news_id for _, _, news_id in ranked[:limit]]

    def _select_et_education_fallback_ids(self, news_items: Dict[str, Dict], market_scope: str = "india", limit: int = 1) -> List[str]:

        ranked: List[tuple] = []
        for news_id, item in news_items.items():
            if str(item.get("_market_scope", "global")).lower() != market_scope:
                continue

            source = str(item.get("source", "")).lower()
            if not (
                "eteducation" in source
                or "google news et education" in source
                or "education times" in source
            ):
                continue

            source_score = 0
            if "eteducation edtech" in source:
                source_score = 4
            elif "google news et education ai" in source or "google news et education campus" in source:
                source_score = 3
            elif "eteducation emerging technologies" in source:
                source_score = 2
            else:
                source_score = 1

            ranked.append((source_score, item.get("published_iso", ""), news_id))

        ranked.sort(reverse=True)
        return [news_id for _, _, news_id in ranked[:limit]]

    def _ai_focus_priority_score(self, item: Dict, market_scope: str) -> tuple:

        item_scope = str(item.get("_market_scope", "global")).lower()
        if item_scope != market_scope:
            return (-999, item.get("published_iso", ""))

        text = " ".join(
            [
                item.get("title", ""),
                item.get("description", ""),
                item.get("source", ""),
            ]
        ).lower()
        source = item.get("source", "").lower()
        published_iso = item.get("published_iso", "")

        core_ai_keywords = [
            "openai", "anthropic", "claude", "gemini", "deepmind", "meta ai",
            "microsoft ai", "copilot", "llm", "foundation model", "model",
            "agent", "agentic", "tool", "tools", "assistant", "platform",
            "api", "sdk", "chip", "gpu", "inference", "training", "robotaxi",
            "autonomous", "robotics", "weather station", "annam.ai", "iit",
            "iisc", "iiit", "university", "research", "lab",
        ]
        development_keywords = [
            "launch", "launched", "release", "released", "rollout", "rolled out",
            "unveiled", "introduced", "debut", "available", "expanded", "expands",
            "deploy", "deployed", "deployment", "pilot", "initiative", "program",
            "centre of excellence", "school of artificial intelligence", "benchmark",
            "voice", "multimodal", "real-time", "tool", "assistant", "agent",
            "platform", "api", "sdk", "model", "chip", "gpu", "weather station",
        ]
        policy_noise_keywords = [
            "white house", "czar", "steps down", "resigns", "ban", "bans",
            "guideline", "guidelines", "policy", "regulation", "mou",
            "memorandum of understanding", "agreement cancelled", "agreement canceled",
        ]
        funding_noise_keywords = [
            "funding", "raises", "raised", "series ", "valuation", "all-stock",
            "share-swap", "stock rises", "term sheet", "acquisition", "merger",
        ]
        weak_source_keywords = [
            "msn", "indexbox", "whalesbook", "india new england news",
            "marketscreener", "market screener",
        ]
        strong_source_keywords = [
            "openai blog", "google ai blog", "deepmind blog", "microsoft ai blog",
            "techcrunch ai", "the verge ai", "wired ai", "mit technology review",
            "ars technica ai", "venturebeat ai", "robotics business review",
            "autonomous vehicle news", "google news india ai", "google news india tech",
            "google news india ai research institutes",
        ]

        has_core_ai = any(keyword in text for keyword in core_ai_keywords)
        has_development = any(keyword in text for keyword in development_keywords)
        has_policy_noise = any(keyword in text for keyword in policy_noise_keywords)
        has_funding_noise = any(keyword in text for keyword in funding_noise_keywords)
        has_weak_source = any(keyword in source for keyword in weak_source_keywords)
        has_strong_source = any(keyword in source for keyword in strong_source_keywords)

        if not has_core_ai or not has_development:
            return (-999, published_iso)

        score = 0
        if has_core_ai:
            score += 5
        if has_development:
            score += 6
        if has_strong_source:
            score += 3
        if market_scope == "india":
            score += 2
        if has_policy_noise:
            score -= 6
        if has_funding_noise:
            score -= 7
        if has_weak_source:
            score -= 5

        return (score, published_iso)

    def _select_ai_focus_ids(self, news_items: Dict[str, Dict], market_scope: str, limit: int = 2) -> List[str]:

        ranked: List[tuple] = []
        for news_id, item in news_items.items():
            score, published_iso = self._ai_focus_priority_score(item, market_scope)
            if score < 8:
                continue
            ranked.append((score, published_iso, news_id))

        ranked.sort(reverse=True)
        return [news_id for _, _, news_id in ranked[:limit]]

    def _merge_priority_ids(self, priority_ids: List[str], selected_ids: List[str], max_selected: int) -> List[str]:

        merged: List[str] = []
        seen = set()
        for news_id in priority_ids + selected_ids:
            if news_id in seen:
                continue
            seen.add(news_id)
            merged.append(news_id)
        return merged[:max_selected]

    def _format_ai_focus_context(self, news_items: Dict[str, Dict], india_ids: List[str], global_ids: List[str]) -> str:

        sections = []
        if india_ids:
            block = ["## Dedicated AI - India Desk Candidates"]
            for news_id in india_ids:
                item = news_items[news_id]
                block.append(
                    f"- [{news_id}] {item.get('title', '')} | Source: {item.get('source', '')} | "
                    f"PublishedISO: {item.get('published_iso', '')}"
                )
            sections.append("\n".join(block))

        if global_ids:
            block = ["## Dedicated AI - Global Desk Candidates"]
            for news_id in global_ids:
                item = news_items[news_id]
                block.append(
                    f"- [{news_id}] {item.get('title', '')} | Source: {item.get('source', '')} | "
                    f"PublishedISO: {item.get('published_iso', '')}"
                )
            sections.append("\n".join(block))

        return "\n\n".join(sections)

    def _format_edtech_focus_context(self, news_items: Dict[str, Dict], india_ids: List[str], global_ids: List[str]) -> str:

        sections = []
        if india_ids:
            block = ["## Dedicated EdTech - India Desk Candidates"]
            for news_id in india_ids:
                item = news_items[news_id]
                block.append(
                    f"- [{news_id}] {item.get('title', '')} | Source: {item.get('source', '')} | "
                    f"PublishedISO: {item.get('published_iso', '')}"
                )
            sections.append("\n".join(block))

        if global_ids:
            block = ["## Dedicated EdTech - Global Desk Candidates"]
            for news_id in global_ids:
                item = news_items[news_id]
                block.append(
                    f"- [{news_id}] {item.get('title', '')} | Source: {item.get('source', '')} | "
                    f"PublishedISO: {item.get('published_iso', '')}"
                )
            sections.append("\n".join(block))

        return "\n\n".join(sections)

    def _generate_edtech_analyst_brief(
        self,
        news_items: Dict[str, Dict],
        language: str = "en",
    ) -> str:

        edtech_items = self._select_edtech_focus_items(news_items)
        if len(edtech_items) < 2:
            logger.info("Skipping EdTech analyst desk because fewer than 2 strong EdTech items were found")
            return ""

        formatted_items = []
        for index, item in enumerate(edtech_items, start=1):
            formatted_items.append(
                f"{index}. {item.get('title', '')}\n"
                f"Source: {item.get('source', '')}\n"
                f"Market: {item.get('_market_scope', 'global')}\n"
                f"Published: {item.get('published', '')}\n"
                f"AgeHours: {item.get('age_hours', '')}\n"
                f"Description: {item.get('description', '')[:300]}"
            )

        prompt = (
            "You are the dedicated EdTech Analyst Desk for this newsletter.\n"
            "Analyze the EdTech-relevant stories below and write three short internal guidance bullets for the main newsletter writer.\n\n"
            "Rules:\n"
            "- Focus on what matters for EdTech operators, universities, school systems, skilling platforms, and learning products\n"
            "- Prefer India implications when they are material, but keep global context when it matters\n"
            "- Ground every bullet in the supplied stories only\n"
            "- Keep each bullet to one sentence\n"
            "- Do not include intro text, outro text, source links, or markdown other than simple bullets\n"
            "- Do not write a heading\n\n"
            "EdTech stories:\n\n"
            + "\n\n".join(formatted_items)
        )

        if language and language.lower() != "en":
            language_name = LANGUAGE_NAMES.get(language.lower(), language.upper())
            prompt += f"\n\nIMPORTANT: Write the section entirely in {language_name}."

        try:
            logger.info("Stage 1.5: Generating dedicated EdTech analyst brief...")
            brief = self.provider.generate(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=600,
            ).strip()
            return brief.strip()
        except Exception as exc:
            logger.warning("EdTech analyst brief generation failed: %s", exc)
            return ""

    def _dedupe_selected_ids(self, selected_ids: List[str], news_items: Dict[str, Dict]) -> List[str]:

        deduped_ids: List[str] = []
        seen_items: List[Dict] = []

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
        news_items: Dict[str, Dict],
    ) -> List[str]:

        filtered_ids: List[str] = []
        for news_id in selected_ids:
            item = news_items.get(news_id)
            if not item:
                continue
            remaining = self.story_history.filter_recent([item])
            if remaining:
                filtered_ids.append(news_id)
        return filtered_ids

    def _filter_selected_ids_by_freshness(
        self,
        selected_ids: List[str],
        news_items: Dict[str, Dict],
        now: Optional[datetime] = None,
    ) -> Tuple[List[str], int]:

        filtered_ids: List[str] = []
        removed_count = 0
        now_utc = now or datetime.now(timezone.utc)

        for news_id in selected_ids:
            item = news_items.get(news_id)
            if not item:
                continue

            freshness = self.news_fetcher.verify_item_freshness(
                item,
                max_age_hours=self.max_age_hours,
                now=now_utc,
            )
            if not freshness:
                removed_count += 1
                logger.info("Skipping stale story after selection: %s", item.get("title", ""))
                continue

            item["published_iso"] = str(freshness["published_iso"])
            item["age_hours"] = float(freshness["age_hours"])
            item["freshness_verified"] = True
            filtered_ids.append(news_id)

        return filtered_ids, removed_count

    def _apply_newsletter_title(self, response_text: str) -> str:

        title_line = f"# {self.newsletter_title}"
        if re.search(r"^\s*#\s+.+$", response_text, flags=re.MULTILINE):
            return re.sub(
                r"^\s*#\s+.+$",
                title_line,
                response_text,
                count=1,
                flags=re.MULTILINE,
            )
        return f"{title_line}\n\n{response_text.lstrip()}"

    def _preferred_source_label(self, item: Dict) -> str:

        source = str(item.get("source", ""))
        normalized = source.lower()
        if (
            "eteducation" in normalized
            or "google news et education" in normalized
            or "education times" in normalized
        ):
            return "Economic Times Education"
        if normalized.startswith("google news"):
            publisher = self._publisher_from_title(item.get("title", ""))
            if publisher:
                return publisher
        return source

    def _publisher_from_title(self, title: str) -> str:

        match = re.search(r"\s+-\s+([^-]+)$", str(title).strip())
        if not match:
            return ""

        publisher = html.unescape(match.group(1)).strip()
        if publisher.lower() == "indiatimes":
            return "Economic Times Education"
        return publisher

    def _is_et_education_source(self, item: Dict) -> bool:

        source = str(item.get("source", "")).lower()
        return (
            "eteducation" in source
            or "google news et education" in source
            or "education times" in source
        )

    def _normalize_text_key(self, value: str) -> str:

        return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()

    def _normalized_token_set(self, value: str) -> set:

        normalized = self._normalize_text_key(value)
        return {token for token in normalized.split() if token}

    def _match_generated_block_to_item(
        self,
        heading: str,
        block_text: str,
        candidate_items: List[Dict],
        used_indexes: set,
    ) -> Optional[int]:

        generated_item = {
            "title": heading,
            "description": block_text,
        }
        heading_tokens = self._normalized_token_set(heading)
        best_index: Optional[int] = None
        best_score = 0

        for index, item in enumerate(candidate_items):
            if index in used_indexes:
                continue

            item_title_tokens = self._normalized_token_set(item.get("title", ""))
            overlap = len(heading_tokens & item_title_tokens)
            if stories_match(generated_item, item):
                overlap += 100

            if overlap > best_score:
                best_score = overlap
                best_index = index

        if best_score >= 2:
            return best_index
        return None

    def _normalize_source_value(self, source_value: str) -> str:

        cleaned = str(source_value).strip()
        markdown_match = re.search(r"\[([^\]]+)\]\([^)]+\)", cleaned)
        if markdown_match:
            cleaned = markdown_match.group(1).strip()
        cleaned = html.unescape(cleaned.strip(" -:"))
        normalized = cleaned.lower()
        if not cleaned or normalized == "source":
            return ""
        if (
            normalized == "indiatimes"
            or normalized == "education.economictimes.indiatimes.com"
            or normalized == "et education"
            or "economic times education" in normalized
            or "education times" in normalized
            or "eteducation" in normalized
        ):
            return "Economic Times Education"
        return cleaned

    def _score_existing_source_value(self, source_value: str) -> tuple:

        normalized = self._normalize_source_value(source_value)
        lowered = normalized.lower()
        score = 0
        if not normalized:
            return (-999, 0, 0)
        if lowered == "economic times education":
            score += 10
        if lowered.startswith("google news"):
            score -= 6
        else:
            score += 4
        if "[" in str(source_value) and "](" in str(source_value):
            score += 2
        return (score, len(normalized), len(str(source_value)))

    def _select_best_existing_source_value(self, source_values: List[str]) -> str:

        if not source_values:
            return ""
        return max(source_values, key=self._score_existing_source_value)

    def _render_source_line(self, item: Optional[Dict], source_value: str = "") -> str:

        if item:
            source_label = self._preferred_source_label(item)
            link = str(item.get("link", "")).strip()
            if link:
                return f"Source: [{source_label}]({link})"
            return f"Source: {source_label}"

        source_value = str(source_value).strip()
        markdown_match = re.search(r"\[([^\]]+)\]\(([^)]+)\)", source_value)
        if markdown_match:
            normalized_source = self._normalize_source_value(markdown_match.group(1))
            link = markdown_match.group(2).strip()
            if normalized_source and link:
                return f"Source: [{normalized_source}]({link})"
        normalized_source = self._normalize_source_value(source_value)
        return f"Source: {normalized_source}" if normalized_source else ""

    def _extract_markdown_link(self, value: str) -> str:

        match = re.search(r"\[[^\]]+\]\(([^)]+)\)", str(value).strip())
        return match.group(1).strip() if match else ""

    def _ensure_clickable_story_headings(self, response_text: str, candidate_items: List[Dict]) -> str:

        block_pattern = re.compile(r"(?ms)(^###\s+.+?$)(.*?)(?=^\s*###\s+|^\s*##\s+|\Z)")
        source_line_pattern = re.compile(r"(?m)^\s*Source:\s*(.*)$")
        used_indexes: set = set()
        updated_parts: List[str] = []
        cursor = 0

        for match in block_pattern.finditer(response_text):
            updated_parts.append(response_text[cursor:match.start()])
            heading_line = match.group(1)
            block_body = match.group(2)
            raw_heading = re.sub(r"^\s*###\s+", "", heading_line).strip()

            existing_heading_match = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", raw_heading)
            if existing_heading_match:
                updated_parts.append(f"{heading_line}{block_body}")
                cursor = match.end()
                continue

            matched_index = self._match_generated_block_to_item(
                raw_heading,
                block_body,
                candidate_items,
                used_indexes,
            )
            matched_item = candidate_items[matched_index] if matched_index is not None else None
            if matched_index is not None:
                used_indexes.add(matched_index)

            heading_link = ""
            if matched_item:
                heading_link = str(matched_item.get("link", "")).strip()

            if not heading_link:
                source_match = source_line_pattern.search(block_body)
                if source_match:
                    heading_link = self._extract_markdown_link(source_match.group(1))

            if heading_link:
                heading_line = f"### [{raw_heading}]({heading_link})"

            updated_parts.append(f"{heading_line}{block_body}")
            cursor = match.end()

        updated_parts.append(response_text[cursor:])
        return "".join(updated_parts)

    def _dedupe_source_runs(self, response_text: str) -> str:

        lines = response_text.splitlines()
        cleaned_lines: List[str] = []
        index = 0

        while index < len(lines):
            stripped = lines[index].strip()
            if not stripped.lower().startswith("source"):
                cleaned_lines.append(lines[index])
                index += 1
                continue

            source_values: List[str] = []
            next_index = index
            while next_index < len(lines):
                current = lines[next_index].strip()
                if current.lower().startswith("source"):
                    source_values.append(
                        re.sub(r"^\s*Source(?:\s*:)?\s*", "", current, flags=re.IGNORECASE).strip()
                    )
                    next_index += 1
                    continue

                if not current:
                    lookahead = next_index + 1
                    while lookahead < len(lines) and not lines[lookahead].strip():
                        lookahead += 1
                    if lookahead < len(lines) and lines[lookahead].strip().lower().startswith("source"):
                        next_index = lookahead
                        continue

                break

            best_source_value = self._select_best_existing_source_value(source_values)
            if best_source_value:
                cleaned_lines.append(self._render_source_line(None, best_source_value))
            index = next_index

        return re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned_lines)).strip()

    def _ensure_explicit_source_lines(self, response_text: str, candidate_items: List[Dict]) -> str:

        block_pattern = re.compile(r"(?ms)(^###\s+.+?$)(.*?)(?=^\s*###\s+|\s*##\s+|\Z)")
        source_line_pattern = re.compile(r"(?m)^\s*Source(?:\s*:)?\s*(.*)$")
        # Also match standalone markdown links like [Source](url) or [Name](url)
        standalone_link_pattern = re.compile(r"(?m)^\s*\[([^\]]{1,60})\]\([^)]+\)\s*$")
        used_indexes: set = set()
        updated_parts: List[str] = []
        cursor = 0

        for match in block_pattern.finditer(response_text):
            updated_parts.append(response_text[cursor:match.start()])
            heading_line = match.group(1)
            block_body = match.group(2)
            heading = re.sub(r"^\s*###\s+", "", heading_line).strip()

            matched_index = self._match_generated_block_to_item(
                heading,
                block_body,
                candidate_items,
                used_indexes,
            )
            matched_item = candidate_items[matched_index] if matched_index is not None else None
            if matched_index is not None:
                used_indexes.add(matched_index)

            existing_source_matches = list(source_line_pattern.finditer(block_body))
            source_line = ""
            if matched_item:
                source_line = self._render_source_line(matched_item)
            elif existing_source_matches:
                source_line = self._render_source_line(
                    None,
                    source_value=self._select_best_existing_source_value(
                        [match.group(1) for match in existing_source_matches]
                    ),
                )

            if existing_source_matches:
                block_body = source_line_pattern.sub("", block_body)
                block_body = re.sub(r"\n{3,}", "\n\n", block_body).rstrip()

            # Remove standalone markdown links like [Source](url) from body
            # Claude often writes these as source attribution
            block_body = standalone_link_pattern.sub("", block_body)
            block_body = re.sub(r"\n{3,}", "\n\n", block_body).rstrip()

            # Remove bare source-name lines that duplicate the Source: line.
            # Claude sometimes outputs shortened source names as standalone
            # lines (e.g. "Hacker News" when source is "Hacker News AI"),
            # so we use substring matching rather than exact matching.
            if source_line:
                source_label_in_line = re.sub(
                    r"^Source:\s*", "", source_line, flags=re.IGNORECASE
                ).strip()
                # Extract plain text label (strip markdown link syntax)
                plain_label_match = re.match(r"\[([^\]]+)\]", source_label_in_line)
                plain_label = (
                    plain_label_match.group(1) if plain_label_match else source_label_in_line
                ).lower()
                # Also gather the original item source for matching
                item_source = (
                    matched_item.get("source", "") if matched_item else ""
                ).lower()
                known_labels = {s for s in [plain_label, item_source] if s}

                def _is_bare_source(line_text: str) -> bool:
                    stripped = line_text.strip()
                    if not stripped or stripped.startswith("#") or stripped.startswith("*"):
                        return False
                    lowered = stripped.lower()
                    # Catch bare "source" or "source:" without a name
                    if lowered in ("source", "source:"):
                        return True
                    # Skip lines that look like actual content (sentences)
                    if len(stripped.split()) > 6:
                        return False
                    for label in known_labels:
                        if lowered == label or label.startswith(lowered) or lowered.startswith(label):
                            return True
                        if lowered.replace(" ", "") == label.replace(" ", ""):
                            return True
                    return False

                body_lines = block_body.splitlines()
                body_lines = [line for line in body_lines if not _is_bare_source(line)]
                block_body = "\n".join(body_lines)
                block_body = re.sub(r"\n{3,}", "\n\n", block_body).rstrip()

                if block_body.strip():
                    block_body = f"{block_body.rstrip()}\n\n{source_line}\n"
                else:
                    block_body = f"\n\n{source_line}\n"

            updated_parts.append(f"{heading_line}{block_body}")
            cursor = match.end()

        updated_parts.append(response_text[cursor:])
        return self._dedupe_source_runs("".join(updated_parts))

    def _select_forced_et_education_item(self, news_items: Dict[str, Dict], response_text: str) -> Optional[Dict]:

        normalized_response = self._normalize_text_key(response_text)
        ranked_candidates: List[tuple] = []

        for item in news_items.values():
            if str(item.get("_market_scope", "global")).lower() != "india":
                continue
            if not self._is_et_education_source(item):
                continue

            normalized_title = self._normalize_text_key(item.get("title", ""))
            if normalized_title and normalized_title in normalized_response:
                continue

            source = str(item.get("source", "")).lower()
            score = 0
            if "eteducation edtech" in source:
                score += 6
            elif "eteducation emerging technologies" in source:
                score += 5
            elif "eteducation industry" in source:
                score += 4
            elif "google news et education ai" in source:
                score += 3
            elif "google news et education campus" in source:
                score += 2
            else:
                score += 1

            if self._is_edtech_story(item):
                score += 3

            ranked_candidates.append((score, item.get("published_iso", ""), item))

        if not ranked_candidates:
            return None

        ranked_candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return ranked_candidates[0][2]

    def _build_forced_et_education_block(self, item: Dict) -> str:

        title = str(item.get("title", "")).strip() or "ET Education update"
        description = re.sub(r"\s+", " ", str(item.get("description", "")).strip())
        source_label = self._preferred_source_label(item)
        link = str(item.get("link", "")).strip()

        sentences: List[str] = [
            f"{title} has been included to keep India EdTech coverage anchored to ET Education's live education reporting."
        ]
        if description:
            first_sentence = description.rstrip(".")
            sentences.append(f"{first_sentence}.")
        sentences.append(
            "The development reflects how AI, skilling, campus technology, or institutional change is entering India's education ecosystem through concrete on-ground activity."
        )
        sentences.append(
            "This matters because universities, schools, and learning platforms are where AI adoption becomes visible for students, teachers, and education operators."
        )

        source_line = (
            f"Source: [{source_label}]({link})"
            if link
            else f"Source: {source_label}"
        )
        return (
            f"### {title}\n\n"
            f"{' '.join(sentences)}\n\n"
            f"{source_line}"
        )

    def _ensure_et_education_in_edtech_india(
        self,
        response_text: str,
        news_items: Dict[str, Dict],
    ) -> Tuple[str, Optional[Dict]]:

        section_match = re.search(
            r"(?ms)^##\s+EdTech - India\s*$\n?(.*?)(?=^\s*##\s+|\Z)",
            response_text,
        )
        if section_match and (
            "economic times education" in section_match.group(1).lower()
            or "education.economictimes.indiatimes.com" in section_match.group(1).lower()
        ):
            return response_text, None

        candidate = self._select_forced_et_education_item(news_items, response_text)
        if not candidate:
            return response_text, None

        forced_block = self._build_forced_et_education_block(candidate)

        if section_match:
            section_body = section_match.group(1).rstrip()
            replacement = "## EdTech - India\n\n"
            if section_body:
                replacement += f"{section_body}\n\n{forced_block}\n"
            else:
                replacement += f"{forced_block}\n"
            updated = (
                response_text[:section_match.start()]
                + replacement
                + response_text[section_match.end():]
            )
            return updated, candidate

        insertion_match = re.search(
            r"(?m)^##\s+(EdTech - Global|Technology, Tools & Platforms - India|Technology, Tools & Platforms - Global|Research Institutes & Universities)\s*$",
            response_text,
        )
        forced_section = f"## EdTech - India\n\n{forced_block}\n\n"
        if insertion_match:
            updated = (
                response_text[:insertion_match.start()]
                + forced_section
                + response_text[insertion_match.start():]
            )
            return updated, candidate

        updated = f"{response_text.rstrip()}\n\n{forced_section}"
        return updated, candidate

    def _cleanup_newsletter_output(self, response_text: str) -> str:

        cleaned = response_text
        cleaned = re.sub(
            r"^\s*(I(?:'|’)ll|Here(?:'|’)s|Here is|Below is|Certainly|Sure)[^\n]*\n+",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\bEnd of Digest\b", "End of Newsletter", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(
            r"^\s*Generated by \[AI News Bot\]\(.*?\).*$",
            "",
            cleaned,
            flags=re.MULTILINE,
        )
        cleaned = re.sub(
            r"^\s*This email was automatically generated by AI News Bot\s*$",
            "",
            cleaned,
            flags=re.MULTILINE,
        )
        first_heading = re.search(r"^\s*#\s+.+$", cleaned, flags=re.MULTILINE)
        if first_heading and first_heading.start() > 0:
            cleaned = cleaned[first_heading.start():]
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        return cleaned

    def record_selected_history(self, language: str = "en") -> int:

        if not self.last_selected_items:
            return 0
        recorded = self.story_history.record_sent_items(self.last_selected_items, language=language)
        self.last_history_entry_count = self.story_history.active_entry_count()
        return recorded

    def generate_news_digest_from_sources(
        self,
        max_tokens: int = 8000,
        language: str = "en",
        max_items_per_source: int = 20,
        stage1_template: Optional[str] = None,
        stage2_template: Optional[str] = None
    ) -> str:
        try:
            self.last_selected_items = []
            self.last_selected_count = 0
            self.last_repeat_filtered_count = 0
            self.last_stale_filtered_count = 0
            self.last_history_entry_count = self.story_history.active_entry_count()

            logger.info(
                "Starting source digest generation (language=%s, max_items_per_source=%s, max_age_hours=%s)",
                language,
                max_items_per_source,
                self.max_age_hours,
            )
            logger.info("Fetching real-time AI news from sources...")
            news_data = self.news_fetcher.fetch_recent_news(
                language=language,
                max_items_per_source=max_items_per_source,
                topics=self.focus_topics,
                max_age_hours=self.max_age_hours,
            )

            news_data["international"] = self.story_history.filter_recent(news_data["international"])
            international_filtered = self.story_history.last_filter_count
            news_data["domestic"] = self.story_history.filter_recent(news_data["domestic"])
            domestic_filtered = self.story_history.last_filter_count
            self.last_repeat_filtered_count = international_filtered + domestic_filtered
            logger.info(
                "Covered-story filtering removed %s international and %s domestic items",
                international_filtered,
                domestic_filtered,
            )

            if not news_data['international'] and not news_data['domestic']:
                error_msg = "No news items fetched from RSS sources. Please check your network connection or RSS feed availability."
                logger.error(error_msg)
                raise Exception(error_msg)

            formatted_news, news_items = self._format_news_with_ids(news_data)
            total_items = len(news_items)
            logger.info(f"Starting two-stage prompt chaining with {total_items} news items")

            logger.info(f"Stage 1: Analyzing and selecting high-quality news items...")

            if stage1_template is None:
                from ..config import Config
                config = Config()
                stage1_template = config.stage1_prompt_template

            selection_prompt = stage1_template.format(
                formatted_news=formatted_news,
                total_items=total_items
            )
            selection_prompt += (
                f"\n\n## STRICT OUTPUT RULES\n"
                f"- Select between {min(self.min_selected_items, total_items)} and {min(self.max_selected_items, total_items)} stories only\n"
                "- Prefer stronger unique stories over filling slots\n"
                "- Do not select duplicate or near-duplicate coverage of the same event\n"
                "- If the pool supports it, leave room for at least two strong AI-core development stories for India and two for Global\n"
                "- If the pool contains credible EdTech stories, keep explicit EdTech representation in the final selection, including India and Global when available, with at least two and preferably three to four EdTech items when the pool supports it\n"
                "- Do not use generic business trend pieces, funding rounds, or policy chatter as substitutes for real AI launches, tools, deployments, models, or institution initiatives\n"
                "- Keep funding, valuation, merger, or stock-move stories to zero by default; include one only when the underlying AI product or infrastructure significance is exceptional\n"
                "- Return only the JSON array of IDs\n"
            )
            selection_prompt += f"\n\n{self._focus_instructions()}"

            messages = [{"role": "user", "content": selection_prompt}]
            selection_response = self.provider.generate(
                messages=messages,
                max_tokens=4000
            )

            max_selected = min(self.max_selected_items, total_items)
            json_match = re.search(r'\[[\s\S]*?\]', selection_response)
            if not json_match:
                logger.warning("Could not parse JSON from selection response, using fallback")
                selected_ids = list(news_items.keys())[:max_selected]
            else:
                try:
                    selected_ids = json.loads(json_match.group(0))

                    selected_ids = [id for id in selected_ids if id in news_items]

                    if len(selected_ids) > max_selected:
                        logger.warning(f"{len(selected_ids)} items selected, trimming to {max_selected}")
                        selected_ids = selected_ids[:max_selected]

                except json.JSONDecodeError:
                    logger.warning("JSON parse error, using fallback selection")
                    selected_ids = list(news_items.keys())[:max_selected]

            selected_ids = self._dedupe_selected_ids(selected_ids, news_items)
            selected_ids = self._filter_selected_ids_against_history(selected_ids, news_items)
            selected_ids, stale_removed = self._filter_selected_ids_by_freshness(selected_ids, news_items)
            self.last_stale_filtered_count = stale_removed
            ai_india_ids = self._select_ai_focus_ids(news_items, market_scope="india", limit=2)
            ai_global_ids = self._select_ai_focus_ids(news_items, market_scope="global", limit=2)
            if ai_india_ids or ai_global_ids:
                logger.info(
                    "Dedicated AI desks selected %s India and %s Global anchor stories",
                    len(ai_india_ids),
                    len(ai_global_ids),
                )
            edtech_india_ids = self._select_edtech_focus_ids(news_items, market_scope="india", limit=2)
            edtech_global_ids = self._select_edtech_focus_ids(news_items, market_scope="global", limit=2)
            et_education_fallback_ids = self._select_et_education_fallback_ids(news_items, market_scope="india", limit=1)
            if edtech_india_ids or edtech_global_ids:
                logger.info(
                    "Dedicated EdTech desks selected %s India and %s Global anchor stories",
                    len(edtech_india_ids),
                    len(edtech_global_ids),
                )
            if et_education_fallback_ids:
                logger.info(
                    "Dedicated ET Education fallback selected %s India candidate(s)",
                    len(et_education_fallback_ids),
                )
            selected_ids = self._merge_priority_ids(
                ai_india_ids + ai_global_ids + edtech_india_ids + edtech_global_ids + et_education_fallback_ids,
                selected_ids,
                max_selected,
            )
            selected_ids = self._dedupe_selected_ids(selected_ids, news_items)[:max_selected]
            if not selected_ids and news_items:
                logger.warning("Selection returned no usable items, using ranked fallback pool")
                fallback_ids, fallback_stale_removed = self._filter_selected_ids_by_freshness(
                    list(news_items.keys())[:max_selected],
                    news_items,
                )
                self.last_stale_filtered_count += fallback_stale_removed
                selected_ids = self._dedupe_selected_ids(fallback_ids, news_items)
            logger.info(f"Stage 1 completed: Selected {len(selected_ids)} news items")
            logger.debug(f"Selected IDs: {selected_ids}")

            self.last_selected_items = [news_items[news_id] for news_id in selected_ids]
            self.last_selected_count = len(self.last_selected_items)
            self.last_history_entry_count = self.story_history.active_entry_count()

            logger.info(f"Stage 2: Creating detailed summaries for selected items...")

            formatted_selected = "# Selected High-Quality AI News Items\n\n"
            for news_id in selected_ids:
                item = news_items[news_id]
                source_label = self._preferred_source_label(item)
                formatted_selected += f"### [{news_id}] {item['title']}\n"
                formatted_selected += f"**Source:** {source_label}\n"
                if item['description']:
                    formatted_selected += f"**Content:** {item['description']}\n"
                formatted_selected += f"**Link:** {item['link']}\n"
                if item['published']:
                    formatted_selected += f"**Published:** {item['published']}\n"
                if item.get('freshness_verified'):
                    formatted_selected += f"**AgeHours:** {item.get('age_hours', 0)}\n"
                    formatted_selected += f"**PublishedISO:** {item.get('published_iso', '')}\n"
                formatted_selected += "\n"

            if stage2_template is None:
                from ..config import Config
                config = Config()
                stage2_template = config.stage2_prompt_template

            ai_focus_context = self._format_ai_focus_context(news_items, ai_india_ids, ai_global_ids)
            edtech_focus_context = self._format_edtech_focus_context(news_items, edtech_india_ids, edtech_global_ids)
            summarization_prompt = stage2_template.format(
                count=len(selected_ids),
                selected_news=formatted_selected
            )
            summarization_prompt += (
                f"\n\n## RESPONSE START RULE\n"
                f"Start the response immediately with exactly this first line:\n"
                f"# {self.newsletter_title}\n"
                "Do not add any introductory sentence, acknowledgement, or meta commentary before the title.\n"
                "Do not repeat the email subject line anywhere in the body.\n"
                "\n\n## REQUIRED NEWSLETTER STRUCTURE\n"
                "Use only the sections that actually have stories:\n"
                "1. AI - India\n"
                "2. AI - Global\n"
                "3. EdTech - India\n"
                "4. EdTech - Global\n"
                "5. Research, R&D & Emerging Tech\n\n"
                "Section 5 is specifically for Research and Development (R&D) reports, new emerging technologies in AI, new AI tools, and developments from major research institutions (IITs, IIMs, Stanford, MIT, Gartner, etc.).\n"
                "Do not create any other sections beyond these 5.\n"
                "Do not repeat the same story in multiple sections. If two items describe the same event, keep only the stronger one.\n"
                "Treat the dedicated AI desk candidates as the primary anchors for AI - India and AI - Global when they are available.\n"
                "Treat the dedicated EdTech desk candidates as the primary anchors for EdTech - India and EdTech - Global when they are available.\n"
                "COMPULSORY: If any story from education.economictimes.indiatimes.com (ET Education) is available, at least one MUST appear in EdTech - India.\n"
                "Use the provided Source field exactly as given in the selected item block. Do not infer, shorten, or replace the source from the title text.\n"
                "If the Source field says education.economictimes.indiatimes.com, keep that exact source attribution in the final newsletter.\n"
                "AI - India and AI - Global should focus strictly on what is newly happening in AI itself: algorithms, agentic AI, core infrastructure, open-source models, and developer updates.\n"
                "ABSOLUTE BAN ON FUNDING NEWS: DO NOT include any stories about companies raising funds, securing investments, achieving valuations, launching IPOs, M&A (mergers/acquisitions), or financials limit. We ONLY want technical, tool, and R&D updates.\n"
                "EdTech sections should only include stories where AI or technology is the core angle, not generic education admin news.\n"
                "Do not include generic university admission announcements, school infrastructure news, or random surveys.\n"
                f"Omit any item whose Published/AgeHours metadata indicates it is older than {self.max_age_hours} hours."
            )
            if ai_focus_context:
                summarization_prompt += f"\n\n## DEDICATED AI SECTION DESKS\n{ai_focus_context}"
            if edtech_focus_context:
                summarization_prompt += f"\n\n## DEDICATED EDTECH SECTION DESKS\n{edtech_focus_context}"
            summarization_prompt += f"\n\n{self._focus_instructions()}"

            if language and language.lower() != "en":
                language_name = LANGUAGE_NAMES.get(language.lower(), language.upper())
                summarization_prompt += f"\n\nIMPORTANT: Please respond entirely in {language_name}."

            if self.enable_web_search and self.search_tool:
                summarization_prompt += (
                    "\n\nYou may use the web_search tool to verify or enrich the latest facts "
                    "when recent context would improve accuracy."
                )

            messages = [{"role": "user", "content": summarization_prompt}]
            if self.enable_web_search and self.search_tool:
                response_text = self.provider.generate_with_tools(
                    messages=messages,
                    tools=[get_search_tool_definition()],
                    max_tokens=max_tokens,
                    tool_handler=self._handle_tool_call
                )
            else:
                response_text = self.provider.generate(
                    messages=messages,
                    max_tokens=max_tokens
                )

            response_text = self._apply_newsletter_title(response_text)
            response_text = self._cleanup_newsletter_output(response_text)
            response_text = self._ensure_explicit_source_lines(
                response_text,
                [news_items[news_id] for news_id in selected_ids],
            )
            response_text, forced_et_item = self._ensure_et_education_in_edtech_india(
                response_text,
                news_items,
            )
            response_text = self._ensure_explicit_source_lines(
                response_text,
                self.last_selected_items + ([forced_et_item] if forced_et_item else []),
            )
            response_text = self._ensure_clickable_story_headings(
                response_text,
                self.last_selected_items + ([forced_et_item] if forced_et_item else []),
            )
            if forced_et_item and not any(
                self._normalize_text_key(existing.get("title", "")) == self._normalize_text_key(forced_et_item.get("title", ""))
                for existing in self.last_selected_items
            ):
                self.last_selected_items.append(forced_et_item)
                self.last_selected_count = len(self.last_selected_items)

            logger.info("Stage 2 completed: News digest generated successfully")
            logger.info(
                f"Two-stage prompt chaining completed: {total_items} items -> "
                f"{len(selected_ids)} selected -> full digest"
            )
            logger.debug(f"Response length: {len(response_text)} characters")

            return response_text

        except Exception as e:
            logger.error(f"Failed to generate news digest from sources: {str(e)}", exc_info=True)
            raise
