import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, urlunparse

from ..logger import setup_logger

logger = setup_logger(__name__)

GENERIC_TITLE_WORDS = {
    "a", "all", "an", "and", "another", "as", "at", "best", "big", "called", "call",
    "company", "comprehensive", "day", "does", "for", "from", "future", "global",
    "guide", "has", "how", "in", "india", "indian", "into", "its", "latest", "market",
    "more", "new", "news", "of", "on", "one", "or", "out", "over", "report", "says",
    "sector", "signals", "story", "that", "the", "their", "this", "to", "toward", "turn",
    "turns", "up",
    "what", "with", "your",
}

EVENT_TYPE_KEYWORDS = {
    "acquisition": {
        "acquire", "acquires", "acquired", "acquiring", "acquisition", "buy", "buys",
        "bought", "merger", "merge", "merges", "merged", "deal", "takeover",
    },
    "funding": {
        "raise", "raises", "raised", "raising", "funding", "series", "valuation",
        "backed", "investment", "invests", "invested",
    },
    "partnership": {
        "partner", "partners", "partnership", "teams", "agreement", "collaboration",
        "alliance", "joint",
    },
    "policy": {
        "policy", "framework", "regulation", "regulations", "regulatory", "bill",
        "law", "governance", "summit", "declaration", "government", "administration",
        "rules",
    },
    "security_incident": {
        "breach", "security", "incident", "hack", "hacked", "vulnerability",
        "exposes", "expose", "leak",
    },
    "research_initiative": {
        "researcher", "research", "initiative", "moonshot", "north", "star", "build",
        "building", "pivots", "pivot", "focus",
    },
    "model_release": {
        "model", "llm", "gpt", "claude", "gemini", "llama", "release", "releases",
        "released", "benchmark", "weights",
    },
    "product_launch": {
        "launch", "launches", "launched", "unveils", "unveiled", "introduces",
        "introduced", "debut", "debuts", "rollout", "ships", "enables", "adds",
        "expands", "revives", "returns",
    },
}

EVENT_BOUNDARY_WORDS = {
    token
    for keywords in EVENT_TYPE_KEYWORDS.values()
    for token in keywords
}

EVENT_STOPWORDS = EVENT_BOUNDARY_WORDS | {
    "ai", "artificial", "intelligence", "platform", "platforms", "tool", "tools",
    "system", "systems", "company", "companies", "tech", "technology", "startup",
    "startups", "global", "india", "indian",
}

SECTION_KEYWORDS = {
    "EdTech": {
        "edtech", "education", "school", "college", "university", "student",
        "teacher", "learning", "skilling", "upskilling", "course", "courses",
        "classroom", "exam", "tutoring", "unacademy", "upgrad", "physicswallah",
        "physics", "wallah", "vedantu", "cbse", "counsellor", "counsellors",
    },
    "AI": {
        "ai", "artificial", "intelligence", "model", "models", "llm", "agent",
        "agents", "researcher", "genai", "openai", "anthropic", "claude", "gemini",
        "copilot", "gpt", "automation",
    },
}

def normalize_story_text(text: str) -> str:

    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", text.lower())).strip()

def canonicalize_story_url(url: str) -> str:

    if not url:
        return ""
    parsed = urlparse(url.strip())
    return urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path.rstrip("/"),
        "",
        "",
        "",
    ))

def _unique_in_order(tokens: List[str]) -> List[str]:
    seen = set()
    ordered: List[str] = []
    for token in tokens:
        if token in seen:
            continue
        seen.add(token)
        ordered.append(token)
    return ordered

def _normalized_tokens(text: str) -> List[str]:
    return normalize_story_text(text).split()

def _detect_event_type(title: str, description: str = "") -> str:
    text = f"{title} {description}".lower()
    for event_type, keywords in EVENT_TYPE_KEYWORDS.items():
        if any(re.search(rf"\b{re.escape(keyword)}\b", text) for keyword in keywords):
            return event_type
    return "market_update"

def _extract_entity_tokens(title: str) -> List[str]:
    tokens = _normalized_tokens(title)
    if not tokens:
        return []

    boundary_index = next(
        (index for index, token in enumerate(tokens) if token in EVENT_BOUNDARY_WORDS),
        len(tokens),
    )
    prefix_tokens = tokens[:boundary_index]
    entity_tokens = [
        token for token in prefix_tokens
        if len(token) > 2
        and not token.isdigit()
        and token not in GENERIC_TITLE_WORDS
        and token not in EVENT_STOPWORDS
    ]

    if entity_tokens:
        return _unique_in_order(entity_tokens[:3])

    fallback_tokens = [
        token for token in tokens
        if len(token) > 2
        and not token.isdigit()
        and token not in GENERIC_TITLE_WORDS
        and token not in EVENT_STOPWORDS
    ]
    return _unique_in_order(fallback_tokens[:3])

def _extract_subject_tokens(title: str, description: str, entity_tokens: List[str]) -> List[str]:
    text = f"{title} {description}".strip()
    tokens = _normalized_tokens(text)
    subject_tokens = [
        token for token in tokens
        if len(token) > 2
        and not token.isdigit()
        and token not in GENERIC_TITLE_WORDS
        and token not in EVENT_STOPWORDS
        and token not in entity_tokens
    ]
    if subject_tokens:
        return _unique_in_order(subject_tokens[:8])

    fallback_tokens = [
        token for token in _normalized_tokens(title)
        if len(token) > 2
        and not token.isdigit()
        and token not in GENERIC_TITLE_WORDS
        and token not in entity_tokens
    ]
    return _unique_in_order(fallback_tokens[:8])

def _story_family_tokens(signature: Dict[str, Any]) -> List[str]:
    tokens = signature.get("entity_tokens", []) + signature.get("subject_tokens", [])
    return _unique_in_order([token for token in tokens if token])

def _token_overlap(tokens_a: List[str], tokens_b: List[str]) -> float:

    unique_a = set(tokens_a)
    unique_b = set(tokens_b)
    if not unique_a or not unique_b:
        return 0.0
    return len(unique_a & unique_b) / min(len(unique_a), len(unique_b))

def build_story_signature(item: Dict[str, Any]) -> Dict[str, Any]:

    title = item.get("title", "")
    description = item.get("description", "")
    link = item.get("link", "")
    title_key = normalize_story_text(title)
    canonical_url = canonicalize_story_url(link)
    event_type = _detect_event_type(title, description)
    entity_tokens = _extract_entity_tokens(title)
    subject_tokens = _extract_subject_tokens(title, description, entity_tokens)
    entity_key = " ".join(entity_tokens)
    family_tokens = _unique_in_order(entity_tokens + subject_tokens[:5])
    family_key = "|".join(part for part in [entity_key, event_type, " ".join(family_tokens)] if part)
    fingerprint_basis = canonical_url or family_key or title_key
    fingerprint = hashlib.sha1(fingerprint_basis.encode("utf-8")).hexdigest()

    return {
        "fingerprint": fingerprint,
        "title_key": title_key,
        "canonical_url": canonical_url,
        "entity_key": entity_key,
        "entity_tokens": entity_tokens,
        "event_type": event_type,
        "subject_tokens": subject_tokens,
        "family_key": family_key,
    }

def _derive_section(item: Dict[str, Any]) -> str:
    scope = "India" if str(item.get("_market_scope", "")).lower() == "india" else "Global"
    text_tokens = set(_normalized_tokens(f"{item.get('title', '')} {item.get('description', '')}"))
    for section_name, keywords in SECTION_KEYWORDS.items():
        if text_tokens & keywords:
            return f"{section_name} - {scope}"
    return f"Technology, Tools & Market Disruption - {scope}"

def stories_match(first: Dict[str, Any], second: Dict[str, Any]) -> bool:

    first_sig = build_story_signature(first)
    second_sig = build_story_signature(second)

    if first_sig["canonical_url"] and first_sig["canonical_url"] == second_sig["canonical_url"]:
        return True
    if first_sig["title_key"] and first_sig["title_key"] == second_sig["title_key"]:
        return True
    if first_sig["family_key"] and first_sig["family_key"] == second_sig["family_key"]:
        return True

    title_similarity = 0.0
    if first_sig["title_key"] and second_sig["title_key"]:
        title_similarity = SequenceMatcher(
            None,
            first_sig["title_key"],
            second_sig["title_key"],
        ).ratio()

    family_tokens_first = _story_family_tokens(first_sig)
    family_tokens_second = _story_family_tokens(second_sig)
    overlap = _token_overlap(family_tokens_first, family_tokens_second)
    shared_tokens = len(set(family_tokens_first) & set(family_tokens_second))

    if title_similarity >= 0.86:
        return True

    same_entity = bool(first_sig["entity_key"] and first_sig["entity_key"] == second_sig["entity_key"])
    same_event_type = first_sig["event_type"] == second_sig["event_type"]

    if same_entity and same_event_type and overlap >= 0.6 and shared_tokens >= 2:
        return True
    if same_event_type and overlap >= 0.75 and shared_tokens >= 3:
        return True
    if title_similarity >= 0.72 and same_event_type and overlap >= 0.5 and shared_tokens >= 2:
        return True

    return False

def dedupe_story_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:

    deduped: List[Dict[str, Any]] = []
    for item in items:
        if any(stories_match(item, existing) for existing in deduped):
            continue
        deduped.append(item)
    return deduped

class StoryHistoryStore:

    def __init__(
        self,
        output_dir: Optional[str] = None,
        history_filename: str = "covered_stories.json",
        repeat_window_hours: int = 336,
        legacy_filename: str = "story_history.json",
    ):
        self.output_dir = Path(output_dir or os.getenv("FILE_OUTPUT_DIR", "output"))
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.history_path = self.output_dir / history_filename
        self.legacy_history_path = self.output_dir / legacy_filename
        self.repeat_window_hours = repeat_window_hours
        self.last_filter_count = 0
        self._ensure_migrated()

    def _read_json_entries(self, path: Path) -> List[Dict[str, Any]]:
        if not path.exists():
            return []

        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return raw
        except Exception as exc:
            logger.warning(f"Failed to read covered story ledger from {path}: {exc}")
        return []

    def _write_entries(self, entries: List[Dict[str, Any]]) -> None:
        self.history_path.write_text(
            json.dumps(entries, ensure_ascii=True, indent=2),
            encoding="utf-8",
        )

    def _parse_datetime(self, value: str) -> Optional[datetime]:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _entry_expiration(self, entry: Dict[str, Any]) -> Optional[datetime]:
        expires_at = self._parse_datetime(entry.get("expires_at", ""))
        if expires_at:
            return expires_at
        sent_at = self._parse_datetime(entry.get("sent_at", ""))
        if not sent_at:
            return None
        return sent_at + timedelta(hours=self.repeat_window_hours)

    def _entry_from_item(
        self,
        item: Dict[str, Any],
        language: str,
        sent_at: datetime,
    ) -> Dict[str, Any]:
        signature = build_story_signature(item)
        return {
            "sent_at": sent_at.isoformat(),
            "expires_at": (sent_at + timedelta(hours=self.repeat_window_hours)).isoformat(),
            "language": language,
            "section": item.get("section") or _derive_section(item),
            "title": item.get("title", ""),
            "source": item.get("source", ""),
            "link": item.get("link", ""),
            "canonical_url": signature["canonical_url"],
            "normalized_title": signature["title_key"],
            "entity_key": signature["entity_key"],
            "event_type": signature["event_type"],
            "family_key": signature["family_key"],
            "fingerprint": signature["fingerprint"],
            "entity_tokens": signature["entity_tokens"],
            "subject_tokens": signature["subject_tokens"],
        }

    def _ensure_migrated(self) -> None:
        if self.history_path.exists() or not self.legacy_history_path.exists():
            return

        legacy_entries = self._read_json_entries(self.legacy_history_path)
        if not legacy_entries:
            return

        migrated_entries: List[Dict[str, Any]] = []
        now = datetime.now(timezone.utc)
        for legacy_entry in legacy_entries:
            sent_at = self._parse_datetime(legacy_entry.get("sent_at", "")) or now
            item = {
                "title": legacy_entry.get("title", ""),
                "description": legacy_entry.get("description", ""),
                "link": legacy_entry.get("link", ""),
                "source": legacy_entry.get("source", ""),
                "section": legacy_entry.get("section", ""),
            }
            migrated_entries.append(
                self._entry_from_item(
                    item,
                    language=legacy_entry.get("language", "en"),
                    sent_at=sent_at,
                )
            )

        migrated_entries = self._dedupe_entries(migrated_entries)
        self._write_entries(migrated_entries)
        logger.info(
            "Migrated %s legacy covered-story entries into %s",
            len(migrated_entries),
            self.history_path.name,
        )

    def _dedupe_entries(self, entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        deduped: List[Dict[str, Any]] = []
        for entry in sorted(entries, key=lambda item: item.get("sent_at", "")):
            if any(stories_match(entry, existing) for existing in deduped):
                continue
            deduped.append(entry)
        return deduped

    def prune_entries(self, now: Optional[datetime] = None) -> List[Dict[str, Any]]:

        now = now or datetime.now(timezone.utc)
        entries = self._read_json_entries(self.history_path)
        kept: List[Dict[str, Any]] = []
        for entry in entries:
            expires_at = self._entry_expiration(entry)
            if expires_at and expires_at >= now:
                kept.append(entry)
        kept = self._dedupe_entries(kept)
        if kept != entries:
            self._write_entries(kept)
        return kept

    def recent_entries(self, now: Optional[datetime] = None) -> List[Dict[str, Any]]:

        return self.prune_entries(now)

    def active_entry_count(self, now: Optional[datetime] = None) -> int:

        return len(self.prune_entries(now))

    def filter_recent(self, items: List[Dict[str, Any]], now: Optional[datetime] = None) -> List[Dict[str, Any]]:

        recent_entries = self.recent_entries(now)
        filtered: List[Dict[str, Any]] = []
        skipped = 0
        for item in items:
            if any(stories_match(item, entry) for entry in recent_entries):
                logger.info("Skipping recently covered story: %s", item.get("title", ""))
                skipped += 1
                continue
            filtered.append(item)
        self.last_filter_count = skipped
        return filtered

    def record_sent_items(
        self,
        items: List[Dict[str, Any]],
        language: str = "en",
        sent_at: Optional[datetime] = None,
    ) -> int:

        sent_at = sent_at or datetime.now(timezone.utc)
        entries = self.prune_entries(sent_at)
        added = 0

        for item in dedupe_story_items(items):
            if any(stories_match(item, existing) for existing in entries):
                continue
            entries.append(self._entry_from_item(item, language=language, sent_at=sent_at))
            added += 1

        entries = self._dedupe_entries(entries)
        self._write_entries(entries)
        return added
