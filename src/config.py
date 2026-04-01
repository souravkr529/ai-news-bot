import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from dotenv import load_dotenv

from .logger import setup_logger

logger = setup_logger(__name__)

MODEL_PREFIXES = {
    "claude": ("claude",),
    "openai": ("gpt-", "o1", "o3", "o4"),
    "deepseek": ("deepseek",),
    "gemini": ("gemini",),
    "grok": ("grok",),
}

LANGUAGE_NAMES = {
    "zh": "Chinese",
    "es": "Spanish",
    "fr": "French",
    "ja": "Japanese",
    "de": "German",
    "ko": "Korean",
    "pt": "Portuguese",
    "ru": "Russian",
    "ar": "Arabic",
    "hi": "Hindi",
    "it": "Italian",
    "nl": "Dutch",
}

class Config:

    def __init__(self, config_path: Optional[str] = None):
        project_env_path = Path(__file__).resolve().parent.parent / ".env"
        if project_env_path.exists():
            load_dotenv(dotenv_path=project_env_path, override=True)
        else:
            load_dotenv(override=True)
        self.config_path = self._find_config_file(config_path)
        self.config_data = self._load_yaml_config()
        logger.info(f"Configuration loaded from {self.config_path}")

    def _find_config_file(self, config_path: Optional[str] = None) -> Path:
        if config_path:
            path = Path(config_path)
            if path.exists():
                return path
            raise FileNotFoundError(f"Config file not found: {config_path}")

        search_paths = [
            Path("config.yaml"),
            Path("config.yml"),
            Path(__file__).parent.parent / "config.yaml",
            Path(__file__).parent.parent / "config.yml",
        ]

        for path in search_paths:
            if path.exists():
                return path

        raise FileNotFoundError(
            "Config file not found. Searched: " + ", ".join(str(p) for p in search_paths)
        )

    def _load_yaml_config(self) -> Dict[str, Any]:
        try:
            with open(self.config_path, "r", encoding="utf-8") as handle:
                config = yaml.safe_load(handle)
                return config or {}
        except Exception as exc:
            logger.error(f"Failed to load config file: {str(exc)}")
            return {}

    @property
    def news_topics(self) -> List[str]:
        return self.config_data.get("news", {}).get(
            "topics",
            [
                "India + global AI product launches, models, agents, infrastructure, and meaningful ecosystem developments",
                "India + global EdTech news with priority on higher education, skilling, universities, classroom AI, assessment tools, tutoring products, and institution-platform partnerships",
                "India + global technology tools, developer tools, SaaS launches, platform updates, and significant platform developments",
                "Top research developments from major universities, research institutes, and academic labs such as Stanford, MIT, and IITs when the AI or technology impact is strong",
            ],
        )

    @property
    def news_max_age_hours(self) -> int:
        env_value = os.getenv("NEWS_MAX_AGE_HOURS", "").strip()
        if env_value:
            return int(env_value)
        return int(self.config_data.get("news", {}).get("max_age_hours", 24))

    @property
    def news_repeat_block_hours(self) -> int:
        env_value = os.getenv("NEWS_REPEAT_BLOCK_HOURS", "").strip()
        if env_value:
            return int(env_value)
        return int(self.config_data.get("news", {}).get("repeat_block_hours", 336))

    @property
    def newsletter_min_items(self) -> int:
        env_value = os.getenv("NEWSLETTER_MIN_ITEMS", "").strip()
        if env_value:
            return int(env_value)
        return int(self.config_data.get("news", {}).get("min_selected_items", 8))

    @property
    def newsletter_max_items(self) -> int:
        env_value = os.getenv("NEWSLETTER_MAX_ITEMS", "").strip()
        if env_value:
            return int(env_value)
        return int(self.config_data.get("news", {}).get("max_selected_items", 12))

    @property
    def newsletter_title(self) -> str:
        env_title = os.getenv("NEWSLETTER_TITLE", "").strip()
        if env_title:
            return env_title
        return self.config_data.get("news", {}).get("newsletter_title", "ARK Infosolutions Pvt Ltd Newsletter")

    @property
    def file_output_dir(self) -> str:
        return os.getenv("FILE_OUTPUT_DIR", "output").strip() or "output"

    @property
    def stage1_prompt_template(self) -> str:
        default_template = """{formatted_news}

## YOUR TASK - STAGE 1: NEWS SELECTION

You are a senior AI industry analyst. Analyze the {total_items} news items above and select 8-12 of the highest-quality items.

### SELECTION CRITERIA:
- Groundbreaking research or technical breakthroughs
- Important research institute or university lab developments with clear AI or technology impact
- Major product launches or significant updates
- Important policy changes or regulations
- Only selective funding rounds or M&A when they are tied to important AI products, infrastructure, or strategic initiatives
- Balanced coverage across categories (LLM, Agents, Research, Products, etc.)
- Include both international and domestic news when available
- Prefer primary sources over secondary reporting

### OUTPUT FORMAT:
Return ONLY a JSON array of selected news IDs. No explanations, no markdown, just the JSON array.

Example format:
["INT-1", "INT-5", "DOM-2", "INT-12", ...]

CRITICAL: Select only 8-12 items, keep them unique, and prefer fewer strong stories over weak filler."""

        return self.config_data.get("news", {}).get("stage1_prompt_template", default_template)

    @property
    def stage2_prompt_template(self) -> str:
        default_template = """You are a senior AI industry analyst. Create a comprehensive, in-depth news digest for the {count} pre-selected news items below.

{selected_news}

Start directly with the newsletter heading. Do not add any lead-in sentence, acknowledgement, or meta commentary before the content.

## OUTPUT STRUCTURE:

Organize news items into relevant categories (use only categories that have news):
1. **Large Language Models & Foundation Models**
2. **AI Agents & Autonomous Systems**
3. **Research & Academic Breakthroughs**
4. **Product Launches & Updates**
5. **AI Infrastructure & Hardware**
6. **Business & Ecosystem Signals**
7. **Policy & Regulation**

## CONTENT REQUIREMENTS:

For each news item:
- **Clear Headline**: Informative title
- **Analytical Summary (4-6 sentences)**: What happened, technical details, why it matters, implications
- **Source Attribution**: [Source Name](URL)

## WRITING STYLE:
- Professional, analytical tone
- Include specific metrics and data
- Technical accuracy
- Context and analysis

## QUALITY REQUIREMENTS:
- Summarize ALL {count} items (no skipping)
- Each summary exactly 4-6 sentences
- Include specific numbers and data
- Balanced coverage across categories
- All sources as clickable markdown links

## AVOID:
- Generic statements
- Wrong summary length
- Missing links
- Skipping items"""

        return self.config_data.get("news", {}).get("stage2_prompt_template", default_template)

    @property
    def log_level(self) -> str:
        return self.config_data.get("logging", {}).get("level", "INFO")

    @property
    def log_format(self) -> str:
        return self.config_data.get("logging", {}).get(
            "format",
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        )

    @property
    def notification_methods(self) -> List[str]:
        methods_str = os.getenv("NOTIFICATION_METHODS", "")
        if not methods_str:
            return []
        return [item.strip().lower() for item in methods_str.split(",")]

    @property
    def ai_response_language(self) -> str:
        return os.getenv("AI_RESPONSE_LANGUAGE", "en").strip().lower()

    @property
    def ai_response_languages(self) -> List[str]:
        languages_str = os.getenv("AI_RESPONSE_LANGUAGE", "en").strip().lower()
        languages = [item.strip() for item in languages_str.split(",") if item.strip()]
        valid_languages = []
        for lang in languages:
            if lang == "en" or lang in LANGUAGE_NAMES:
                valid_languages.append(lang)
            else:
                logger.warning(f"Unsupported language code '{lang}', skipping")
        return valid_languages if valid_languages else ["en"]

    @property
    def enable_web_search(self) -> bool:
        env_value = os.getenv("ENABLE_WEB_SEARCH", "").strip().lower()
        if env_value:
            return env_value in ("true", "1", "yes", "on")
        config_value = self.config_data.get("news", {}).get("enable_web_search")
        if config_value is not None:
            return bool(config_value)
        return False

    @property
    def max_items_per_source(self) -> int:
        env_value = os.getenv("NEWS_MAX_ITEMS_PER_SOURCE", "").strip()
        if env_value:
            return int(env_value)
        return int(self.config_data.get("news", {}).get("max_items_per_source", 20))

    @property
    def llm_provider(self) -> str:
        env_provider = os.getenv("LLM_PROVIDER", "").strip().lower()
        if env_provider:
            return env_provider
        return self.config_data.get("llm", {}).get("provider", "claude").lower()

    @property
    def llm_model(self) -> Optional[str]:
        provider = self.llm_provider
        env_model = os.getenv("LLM_MODEL", "").strip()
        if env_model:
            if self._model_matches_provider(env_model, provider):
                return env_model
            logger.warning(
                "Ignoring LLM_MODEL '%s' because it does not match provider '%s'",
                env_model,
                provider,
            )

        config_model = self.config_data.get("llm", {}).get("model")
        if config_model:
            config_model = str(config_model).strip()
            if self._model_matches_provider(config_model, provider):
                return config_model
            logger.warning(
                "Ignoring config model '%s' because it does not match provider '%s'",
                config_model,
                provider,
            )
        return None

    @property
    def llm_fallback_provider(self) -> Optional[str]:
        env_provider = os.getenv("LLM_FALLBACK_PROVIDER", "").strip().lower()
        if env_provider:
            if env_provider == self.llm_provider:
                logger.warning(
                    "Ignoring LLM_FALLBACK_PROVIDER '%s' because it matches the primary provider",
                    env_provider,
                )
                return None
            return env_provider

        if self.llm_provider == "claude" and os.getenv("OPENAI_API_KEY", "").strip():
            return "openai"
        return None

    @property
    def llm_fallback_model(self) -> Optional[str]:
        fallback_provider = self.llm_fallback_provider
        if not fallback_provider:
            return None

        env_model = os.getenv("LLM_FALLBACK_MODEL", "").strip()
        if env_model:
            if self._model_matches_provider(env_model, fallback_provider):
                return env_model
            logger.warning(
                "Ignoring LLM_FALLBACK_MODEL '%s' because it does not match fallback provider '%s'",
                env_model,
                fallback_provider,
            )

        shared_env_model = os.getenv("LLM_MODEL", "").strip()
        if shared_env_model and self._model_matches_provider(shared_env_model, fallback_provider):
            return shared_env_model

        config_model = self.config_data.get("llm", {}).get("fallback_model")
        if config_model:
            config_model = str(config_model).strip()
            if self._model_matches_provider(config_model, fallback_provider):
                return config_model
            logger.warning(
                "Ignoring config fallback model '%s' because it does not match fallback provider '%s'",
                config_model,
                fallback_provider,
            )
        return None

    @property
    def llm_api_key(self) -> Optional[str]:
        provider = self.llm_provider
        if provider == "deepseek":
            return os.getenv("DEEPSEEK_API_KEY")
        if provider == "claude":
            return os.getenv("ANTHROPIC_API_KEY")
        if provider == "gemini":
            return os.getenv("GOOGLE_API_KEY")
        if provider == "grok":
            return os.getenv("XAI_API_KEY")
        if provider == "openai":
            return os.getenv("OPENAI_API_KEY")
        return None

    @property
    def llm_fallback_api_key(self) -> Optional[str]:
        provider = self.llm_fallback_provider
        if provider == "deepseek":
            return os.getenv("DEEPSEEK_API_KEY")
        if provider == "claude":
            return os.getenv("ANTHROPIC_API_KEY")
        if provider == "gemini":
            return os.getenv("GOOGLE_API_KEY")
        if provider == "grok":
            return os.getenv("XAI_API_KEY")
        if provider == "openai":
            return os.getenv("OPENAI_API_KEY")
        return None

    def get(self, key: str, default: Any = None) -> Any:
        keys = key.split(".")
        value: Any = self.config_data

        for part in keys:
            if not isinstance(value, dict):
                return default
            value = value.get(part)
            if value is None:
                return default

        return value

    def _model_matches_provider(self, model: str, provider: str) -> bool:
        prefixes = MODEL_PREFIXES.get(provider, ())
        normalized = str(model).strip().lower()
        if not normalized or not prefixes:
            return True
        return any(normalized.startswith(prefix) for prefix in prefixes)
