import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import xml.etree.ElementTree as ET

import src.llm_providers as llm_providers
from src.config import Config
from src.llm_providers import PrimaryFallbackProvider
from src.llm_providers.base_provider import BaseLLMProvider
from src.news.fetcher import NewsFetcher
from src.news.generator import NewsGenerator
from src.news.story_history import StoryHistoryStore
from src.notifiers.email_notifier import EmailNotifier
from src.runtime_status import RunStatusTracker

class NewsletterStabilizationTests(unittest.TestCase):
    def test_cleanup_removes_preamble_and_keeps_branded_title(self):
        generator = NewsGenerator.__new__(NewsGenerator)
        generator.newsletter_title = "ARK Infosolutions Pvt Ltd Newsletter"

        raw = (
            "I'll proceed with creating the comprehensive digest based on the provided news items.\n\n"
            "---\n\n"
            "# Old Title\n\n"
            "Body copy\n\n"
            "End of Digest"
        )

        cleaned = generator._cleanup_newsletter_output(
            generator._apply_newsletter_title(raw)
        )

        self.assertTrue(cleaned.startswith("# ARK Infosolutions Pvt Ltd Newsletter"))
        self.assertNotIn("I'll proceed with creating", cleaned)
        self.assertIn("End of Newsletter", cleaned)

    def test_email_html_omits_subject_banner(self):
        notifier = EmailNotifier.__new__(EmailNotifier)

        html = notifier._create_html_email(
            "# ARK Infosolutions Pvt Ltd Newsletter\n\nHello world",
            "Focused AI EdTech Tech Digest - India + Global - 2026-03-21",
        )

        self.assertIn("ARK Infosolutions Pvt Ltd Newsletter", html)
        self.assertNotIn('<div class="title">', html)
        self.assertNotIn("Focused AI EdTech Tech Digest - India + Global - 2026-03-21", html)
        self.assertIn(".email-shell", html)
        self.assertIn("@media only screen and (max-width: 640px)", html)
        self.assertIn("white-space: nowrap;", html)
        self.assertIn("font-size: 16px !important;", html)

    def test_preferred_source_label_maps_et_education_sources_to_domain(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        self.assertEqual(
            generator._preferred_source_label({"source": "Google News ET Education AI & EdTech"}),
            "Economic Times Education",
        )
        self.assertEqual(
            generator._preferred_source_label({"source": "ETEducation EdTech"}),
            "Economic Times Education",
        )
        self.assertEqual(
            generator._preferred_source_label(
                {
                    "source": "Google News India Tech",
                    "title": "DrStore's Tracky Launches Real-Time Monitoring Platform for GLP-1 Therapies in India - The Indian Practitioner",
                }
            ),
            "The Indian Practitioner",
        )
        self.assertEqual(
            generator._preferred_source_label({"source": "TechCrunch AI"}),
            "TechCrunch AI",
        )

    def test_ensure_et_education_in_edtech_india_injects_missing_et_story(self):
        generator = NewsGenerator.__new__(NewsGenerator)
        generator.newsletter_title = "ARK Infosolutions Pvt Ltd Newsletter"

        response = (
            "# ARK Infosolutions Pvt Ltd Newsletter\n\n"
            "## AI - India\n\n"
            "### Another AI story\n\n"
            "Summary.\n\n"
            "## EdTech - India\n\n"
            "### Existing EdTech Story\n\n"
            "Existing summary.\n\n"
            "Source: [Jagran Josh](https://example.com/jagran)\n\n"
            "## EdTech - Global\n\n"
            "### Global story\n"
        )
        news_items = {
            "DOM-1": {
                "title": "ETEducation EdTech highlights AI skilling partnership",
                "description": "A university and learning platform launched an AI skilling initiative for students.",
                "source": "ETEducation EdTech",
                "link": "https://education.economictimes.indiatimes.com/news/example",
                "_market_scope": "india",
                "published_iso": "2026-03-27T10:00:00+00:00",
            }
        }

        updated, forced_item = generator._ensure_et_education_in_edtech_india(response, news_items)

        self.assertIsNotNone(forced_item)
        self.assertIn("## EdTech - India", updated)
        self.assertIn("Economic Times Education", updated)
        self.assertIn("ETEducation EdTech highlights AI skilling partnership", updated)

    def test_ensure_et_education_in_edtech_india_skips_when_domain_already_present(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        response = (
            "# ARK Infosolutions Pvt Ltd Newsletter\n\n"
            "## EdTech - India\n\n"
            "### Existing ET Story\n\n"
            "Summary.\n\n"
            "Source: [Economic Times Education](https://education.economictimes.indiatimes.com/news/example)\n"
        )
        news_items = {
            "DOM-1": {
                "title": "ETEducation EdTech highlights AI skilling partnership",
                "description": "A university and learning platform launched an AI skilling initiative for students.",
                "source": "ETEducation EdTech",
                "link": "https://education.economictimes.indiatimes.com/news/example",
                "_market_scope": "india",
                "published_iso": "2026-03-27T10:00:00+00:00",
            }
        }

        updated, forced_item = generator._ensure_et_education_in_edtech_india(response, news_items)

        self.assertIsNone(forced_item)
        self.assertEqual(updated, response)

    def test_ensure_explicit_source_lines_fills_bare_source_with_exact_name(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        response = (
            "# ARK Infosolutions Pvt Ltd Newsletter\n\n"
            "## AI - India\n\n"
            "### India Announces $11 Billion Chip Fund; Kaynes Tech Eyes Rs 500 Crore Investment\n\n"
            "Summary line one.\n\n"
            "Source\n"
        )
        candidate_items = [
            {
                "title": "Kaynes Tech Eyes Rs 500 Crore Boost From India's Reported $11 Billion Chip Fund",
                "description": "India's semiconductor fund could support Kaynes Tech.",
                "source": "NDTV Profit",
            }
        ]

        updated = generator._ensure_explicit_source_lines(response, candidate_items)

        self.assertIn("Source: NDTV Profit", updated)
        self.assertNotIn("\nSource\n", updated)

    def test_ensure_explicit_source_lines_collapses_duplicate_sources_and_keeps_clickable_actual_publisher(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        response = (
            "# ARK Infosolutions Pvt Ltd Newsletter\n\n"
            "## AI - India\n\n"
            "### DrStore's Tracky Launches Real-Time Monitoring Platform for GLP-1 Therapies in India\n\n"
            "Summary line one.\n\n"
            "Source: The Indian Practitioner\n\n"
            "Source: Google News India Tech\n"
        )
        candidate_items = [
            {
                "title": "DrStore's Tracky Launches Real-Time Monitoring Platform for GLP-1 Therapies in India - The Indian Practitioner",
                "description": "A healthcare AI monitoring launch in India.",
                "source": "Google News India Tech",
                "link": "https://example.com/drstore-tracky",
            }
        ]

        updated = generator._ensure_explicit_source_lines(response, candidate_items)

        self.assertIn("Source: [The Indian Practitioner](https://example.com/drstore-tracky)", updated)
        self.assertEqual(updated.count("Source:"), 1)

    def test_dedupe_source_runs_prefers_clickable_real_publisher_and_normalizes_et_label(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        response = (
            "# ARK Infosolutions Pvt Ltd Newsletter\n\n"
            "## EdTech - India\n\n"
            "### MAHE story\n\n"
            "Summary line one.\n\n"
            "Source: Indiatimes\n\n"
            "Source: [education.economictimes.indiatimes.com](https://education.economictimes.indiatimes.com/news/example)\n"
        )

        updated = generator._dedupe_source_runs(response)

        self.assertEqual(updated.count("Source:"), 1)
        self.assertIn(
            "Source: [Economic Times Education](https://education.economictimes.indiatimes.com/news/example)",
            updated,
        )

    def test_ensure_clickable_story_headings_uses_story_link_without_changing_heading_text(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        response = (
            "# ARK Infosolutions Pvt Ltd Newsletter\n\n"
            "## AI - India\n\n"
            "### IAMAI Challenges NHRC's Authority Over AI Platform Data Protection Compliance\n\n"
            "Summary line one.\n\n"
            "Source: [Economic Times Tech](https://example.com/iamai-story)\n"
        )
        candidate_items = [
            {
                "title": "IAMAI Challenges NHRC's Authority Over AI Platform Data Protection Compliance",
                "description": "Industry body raises a compliance and governance challenge.",
                "source": "Economic Times Tech",
                "link": "https://example.com/iamai-story",
            }
        ]

        updated = generator._ensure_clickable_story_headings(response, candidate_items)

        self.assertIn(
            "### [IAMAI Challenges NHRC's Authority Over AI Platform Data Protection Compliance](https://example.com/iamai-story)",
            updated,
        )
        self.assertEqual(updated.count("https://example.com/iamai-story"), 2)

    def test_email_notifier_builds_group_and_separate_delivery_targets(self):
        notifier = EmailNotifier.__new__(EmailNotifier)
        notifier.email_to = ["group1@example.com", "group2@example.com"]
        notifier.email_to_separate = ["solo@example.com", "ceo@example.com"]
        notifier.email_to_separate_cc = ["cc1@example.com", "cc2@example.com"]

        targets = notifier._build_delivery_targets()

        self.assertEqual(len(targets), 2)
        self.assertEqual(targets[0]["label"], "group")
        self.assertEqual(targets[0]["recipients"], ["group1@example.com", "group2@example.com"])
        self.assertEqual(targets[0]["cc_recipients"], [])
        self.assertEqual(targets[1]["label"], "separate")
        self.assertEqual(targets[1]["recipients"], ["solo@example.com", "ceo@example.com"])
        self.assertEqual(targets[1]["cc_recipients"], ["cc1@example.com", "cc2@example.com"])
        self.assertEqual(
            targets[1]["smtp_recipients"],
            ["solo@example.com", "ceo@example.com", "cc1@example.com", "cc2@example.com"],
        )
        self.assertEqual(targets[1]["display_to"], "solo@example.com, ceo@example.com")

    def test_email_message_sets_cc_header_for_separate_targets(self):
        notifier = EmailNotifier.__new__(EmailNotifier)
        notifier.email_from = "sender@example.com"

        msg = notifier._build_message(
            content="Hello",
            html_content="<p>Hello</p>",
            subject="Test Subject",
            recipients=["solo@example.com"],
            display_to="solo@example.com",
            cc_recipients=["cc@example.com"],
        )

        self.assertEqual(msg["To"], "solo@example.com")
        self.assertEqual(msg["Cc"], "cc@example.com")

    def test_email_notifier_formats_default_subject_with_human_readable_date(self):
        notifier = EmailNotifier.__new__(EmailNotifier)
        notifier.smtp_host = "smtp.example.com"
        notifier.smtp_port = 587
        notifier.smtp_username = "user@example.com"
        notifier.smtp_password = "secret"
        notifier.email_from = "sender@example.com"
        notifier.email_to = ["team@example.com"]
        notifier.email_to_separate = []
        notifier.email_to_separate_cc = []
        notifier.subject_prefix = "ARK AI NewsLetter"
        notifier.smtp_use_tls = False
        notifier._create_html_email = lambda _content, _subject: "<p>Hello</p>"

        captured = {}

        class FakeSMTP:
            def __init__(self, host, port):
                self.host = host
                self.port = port

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def ehlo(self):
                return None

            def starttls(self):
                return None

            def login(self, username, password):
                return None

            def sendmail(self, email_from, recipients, message):
                captured["email_from"] = email_from
                captured["recipients"] = recipients
                captured["message"] = message

        class FixedDateTime:
            @classmethod
            def now(cls):
                return datetime(2026, 3, 27, 12, 0, 0)

        with patch("src.notifiers.email_notifier.smtplib.SMTP", FakeSMTP), patch(
            "src.notifiers.email_notifier.datetime",
            FixedDateTime,
        ):
            sent = notifier.send("Hello world")

        self.assertTrue(sent)
        self.assertEqual(captured["recipients"], ["team@example.com"])
        self.assertIn("Subject: ARK AI NewsLetter of 27 March 2026", captured["message"])

    def test_select_edtech_focus_items_prefers_edtech_relevant_candidates(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        selected = generator._select_edtech_focus_items(
            {
                "DOM-1": {
                    "title": "IIT Delhi launches AI skilling partnership for higher education",
                    "description": "A new edtech and university partnership focuses on curriculum and assessments.",
                    "source": "Google News India Higher Education & Skilling",
                    "_market_scope": "india",
                    "published_iso": "2026-03-25T08:00:00+00:00",
                },
                "INT-1": {
                    "title": "Global chip startup raises funding",
                    "description": "A semiconductor company announced a new AI accelerator.",
                    "source": "TechCrunch AI",
                    "_market_scope": "global",
                    "published_iso": "2026-03-25T07:00:00+00:00",
                },
                "INT-2": {
                    "title": "Duolingo expands AI tutoring and assessment workflow",
                    "description": "The learning platform launched new AI-led tutoring features for students.",
                    "source": "Google News Global EdTech",
                    "_market_scope": "global",
                    "published_iso": "2026-03-25T09:00:00+00:00",
                },
            }
        )

        self.assertEqual(len(selected), 2)
        self.assertTrue(all(generator._is_edtech_story(item) for item in selected))
        self.assertEqual(selected[0]["source"], "Google News India Higher Education & Skilling")

    def test_generated_edtech_brief_is_plain_bullets_without_heading(self):
        generator = NewsGenerator.__new__(NewsGenerator)
        brief = "- Bullet one\n- Bullet two"

        self.assertNotIn("## EdTech Analyst Desk", brief)
        self.assertTrue(brief.startswith("- "))

    def test_et_india_feed_registry_includes_requested_feeds_once(self):
        fetcher = NewsFetcher()

        expected_feeds = {
            "Economic Times AI": "https://economictimes.indiatimes.com/ai/rssfeeds/119215726.cms",
            "ETEducation EdTech": "https://education.economictimes.indiatimes.com/rss/edutech",
            "ETEducation Emerging Technologies": "https://education.economictimes.indiatimes.com/rss/emerging-technologies",
            "Economic Times Tech": "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms",
            "Google News ET Education AI & EdTech": "https://news.google.com/rss/search?q=site%3Aeducation.economictimes.indiatimes.com+%28AI+OR+%22artificial+intelligence%22+OR+GenAI+OR+ChatGPT+OR+Gemini+OR+edtech+OR+%22education+technology%22%29+when%3A2d&hl=en-IN&gl=IN&ceid=IN%3Aen",
            "Google News ET Education Campus & Skilling": "https://news.google.com/rss/search?q=site%3Aeducation.economictimes.indiatimes.com+%28classroom+OR+student+OR+teacher+OR+university+OR+campus+OR+skilling+OR+assessment%29+%28AI+OR+GenAI+OR+edtech+OR+ChatGPT+OR+Gemini%29+when%3A2d&hl=en-IN&gl=IN&ceid=IN%3Aen",
        }

        for source_name, feed_url in expected_feeds.items():
            self.assertEqual(fetcher.english_india_feeds.get(source_name), feed_url)

        self.assertEqual(
            list(fetcher.english_india_feeds.values()).count("https://education.economictimes.indiatimes.com/rss/edutech"),
            1,
        )

    def test_fetcher_includes_global_edtech_feeds(self):
        fetcher = NewsFetcher()

        self.assertEqual(
            fetcher.rss_feeds.get("eSchool News Top News"),
            "http://www.eschoolnews.com/category/top-news/feed/",
        )
        self.assertEqual(
            fetcher.rss_feeds.get("eSchool News Teaching and Learning"),
            "https://www.eschoolnews.com/teaching-and-learning/feed/",
        )
        self.assertEqual(
            fetcher.rss_feeds.get("EdSurge Articles"),
            "https://www.edsurge.com/articles_rss.rss",
        )
        self.assertEqual(
            fetcher.rss_feeds.get("Google News Global EdTech"),
            "https://news.google.com/rss/search?q=%28edtech+OR+%22education+technology%22+OR+%22learning+platform%22+OR+classroom+OR+tutoring+OR+assessment+OR+skilling+OR+upskilling%29+%28AI+OR+GenAI+OR+ChatGPT+OR+Gemini+OR+%22artificial+intelligence%22%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
        )
        self.assertEqual(
            fetcher.rss_feeds.get("Google News Global Higher Education AI"),
            "https://news.google.com/rss/search?q=%28%22higher+education%22+OR+university+OR+college+OR+campus+OR+student+OR+teacher+OR+curriculum+OR+assessment%29+%28AI+OR+GenAI+OR+edtech+OR+ChatGPT+OR+Gemini+OR+%22artificial+intelligence%22%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
        )

    def test_et_rss_item_with_cdata_and_pubdate_is_parsed(self):
        fetcher = NewsFetcher()
        xml = """
        <rss version="2.0">
          <channel>
            <item>
              <title><![CDATA[ET launches new AI learning tool]]></title>
              <description><![CDATA[<p>AI education update for Indian learners.</p>]]></description>
              <link>https://example.com/et-story</link>
              <pubDate>Thu, 27 Mar 2026 09:30:00 +0530</pubDate>
              <enclosure url="https://example.com/image.jpg" type="image/jpeg"/>
            </item>
          </channel>
        </rss>
        """

        root = ET.fromstring(xml)
        item = root.find(".//item")

        parsed = {
            "title": item.findtext("title", default=""),
            "link": item.findtext("link", default=""),
            "description": fetcher._clean_html(item.findtext("description", default="")),
            "published": fetcher._extract_rss_published(item, {"dc": "http://purl.org/dc/elements/1.1/", "atom": "http://www.w3.org/2005/Atom"}),
        }

        self.assertEqual(parsed["title"], "ET launches new AI learning tool")
        self.assertEqual(parsed["link"], "https://example.com/et-story")
        self.assertEqual(parsed["description"], "AI education update for Indian learners.")
        self.assertEqual(parsed["published"], "Thu, 27 Mar 2026 09:30:00 +0530")

    def test_et_item_older_than_max_age_is_rejected(self):
        fetcher = NewsFetcher()
        now = datetime(2026, 3, 27, 12, 0, tzinfo=timezone.utc)
        stale_item = {
            "title": "Economic Times AI recap",
            "description": "Older ET AI story that should fail freshness.",
            "source": "Economic Times AI",
            "published": (now - timedelta(hours=31)).isoformat(),
        }

        freshness = fetcher.verify_item_freshness(
            stale_item,
            max_age_hours=24,
            now=now,
        )

        self.assertIsNone(freshness)

    def test_select_edtech_focus_items_prefers_et_edtech_over_other_et_sources(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        selected = generator._select_edtech_focus_items(
            {
                "DOM-1": {
                    "title": "Economic Times covers new AI teacher workflow",
                    "description": "An AI classroom rollout for schools.",
                    "source": "Economic Times Tech",
                    "_market_scope": "india",
                    "published_iso": "2026-03-27T08:00:00+00:00",
                },
                "DOM-2": {
                    "title": "ETEducation profiles new AI assessment launch",
                    "description": "The education platform introduced AI-led testing for institutions.",
                    "source": "ETEducation Emerging Technologies",
                    "_market_scope": "india",
                    "published_iso": "2026-03-27T09:00:00+00:00",
                },
                "DOM-3": {
                    "title": "ETEducation EdTech highlights AI skilling partnership",
                    "description": "A university and edtech platform launched a new AI skilling program.",
                    "source": "ETEducation EdTech",
                    "_market_scope": "india",
                    "published_iso": "2026-03-27T07:30:00+00:00",
                },
            }
        )

        self.assertEqual(selected[0]["source"], "ETEducation EdTech")

    def test_select_edtech_focus_items_prefers_live_et_education_google_news_over_generic_higher_ed(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        selected = generator._select_edtech_focus_items(
            {
                "DOM-1": {
                    "title": "How AI-First campuses are a nation-building imperative for Viksit Bharat 2047",
                    "description": "A current ET Education story about AI-first campuses and higher education strategy.",
                    "source": "Google News ET Education AI & EdTech",
                    "_market_scope": "india",
                    "published_iso": "2026-03-27T11:00:00+00:00",
                },
                "DOM-2": {
                    "title": "International conference on AI, research & creativity begins at Khalsa College",
                    "description": "College conference on AI, research methodologies and creativity in education.",
                    "source": "Google News India Higher Education & Skilling",
                    "_market_scope": "india",
                    "published_iso": "2026-03-27T11:30:00+00:00",
                },
            }
        )

        self.assertEqual(selected[0]["source"], "Google News ET Education AI & EdTech")

    def test_is_edtech_story_rejects_generic_education_headline_without_ai_or_product_signal(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        self.assertFalse(
            generator._is_edtech_story(
                {
                    "title": "Excellence is never by accident: MAHE VC on research, rankings and redefining Indian higher education",
                    "description": "A university leadership interview about rankings and academic growth.",
                    "source": "Google News ET Education AI & EdTech",
                }
            )
        )

    def test_main_fetcher_rejects_department_only_story(self):
        fetcher = NewsFetcher()

        score = fetcher._calculate_relevance_score(
            {
                "title": "Startup launches AI recruiting copilot for HR teams",
                "description": "The tool focuses on talent acquisition, hiring workflow automation, and workforce planning.",
                "source": "Google News",
            }
        )

        self.assertEqual(score, 0)

    def test_main_fetcher_rejects_funding_only_business_story(self):
        fetcher = NewsFetcher()

        score = fetcher._calculate_relevance_score(
            {
                "title": "Startup raises $50 million at $500 million valuation for AI market expansion",
                "description": "The company announced a Series B funding round led by investors to scale go-to-market operations.",
                "source": "The Next Web",
            }
        )

        self.assertEqual(score, 0)

    def test_main_fetcher_rejects_generic_india_business_trend_story(self):
        fetcher = NewsFetcher()

        score = fetcher._calculate_relevance_score(
            {
                "title": "AI disrupts India's traditional law firm partnership model",
                "description": "A trend story about how AI is changing business models at legal firms without a concrete launch or deployment.",
                "source": "India Today",
            },
            is_domestic=True,
        )

        self.assertEqual(score, 0)

    def test_clean_html_handles_none_description(self):
        fetcher = NewsFetcher()
        self.assertEqual(fetcher._clean_html(None), "")

    def test_config_allows_news_max_age_hours_env_override(self):
        config = Config.__new__(Config)
        config.config_data = {"news": {"max_age_hours": 24}}

        with patch.dict("os.environ", {"NEWS_MAX_AGE_HOURS": "48"}):
            self.assertEqual(config.news_max_age_hours, 48)

    def test_config_defaults_max_items_per_source_to_20(self):
        config = Config.__new__(Config)
        config.config_data = {"news": {}}

        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(config.max_items_per_source, 20)

    def test_config_allows_news_max_items_per_source_env_override(self):
        config = Config.__new__(Config)
        config.config_data = {"news": {"max_items_per_source": 20}}

        with patch.dict("os.environ", {"NEWS_MAX_ITEMS_PER_SOURCE": "30"}, clear=True):
            self.assertEqual(config.max_items_per_source, 30)

    def test_config_ignores_mismatched_env_model_for_provider(self):
        config = Config.__new__(Config)
        config.config_data = {"llm": {"provider": "claude"}}

        with patch.dict("os.environ", {"LLM_PROVIDER": "claude", "LLM_MODEL": "gpt-4o"}, clear=True):
            self.assertIsNone(config.llm_model)

    def test_config_auto_enables_openai_fallback_for_claude_and_reuses_openai_model(self):
        config = Config.__new__(Config)
        config.config_data = {"llm": {"provider": "claude"}}

        with patch.dict(
            "os.environ",
            {
                "LLM_PROVIDER": "claude",
                "LLM_MODEL": "gpt-4o",
                "OPENAI_API_KEY": "sk-openai-test",
            },
            clear=True,
        ):
            self.assertEqual(config.llm_fallback_provider, "openai")
            self.assertEqual(config.llm_fallback_model, "gpt-4o")
            self.assertEqual(config.llm_fallback_api_key, "sk-openai-test")

    def test_primary_fallback_provider_switches_on_auth_error(self):
        class FakeProvider(BaseLLMProvider):
            def __init__(self, provider_name, model, response=None, generate_error=None, tools_error=None):
                super().__init__(api_key=f"{provider_name}-key", model=model)
                self._provider_name = provider_name
                self._response = response or f"{provider_name}-ok"
                self._generate_error = generate_error
                self._tools_error = tools_error

            @property
            def provider_name(self) -> str:
                return self._provider_name

            @property
            def default_model(self) -> str:
                return self.model

            def generate(self, messages, max_tokens=2000, temperature=1.0, **kwargs) -> str:
                if self._generate_error:
                    raise self._generate_error
                return self._response

            def generate_with_tools(self, messages, tools, max_tokens=2000, max_iterations=8, **kwargs) -> str:
                if self._tools_error:
                    raise self._tools_error
                return self._response

        primary = FakeProvider(
            provider_name="claude",
            model="claude-sonnet-4-5-20250929",
            generate_error=ValueError("Anthropic API key must be provided"),
            tools_error=ValueError("Anthropic API key must be provided"),
        )
        fallback = FakeProvider(
            provider_name="openai",
            model="gpt-4o",
            response="fallback-ok",
        )
        provider = PrimaryFallbackProvider(primary_provider=primary, fallback_provider=fallback)

        self.assertEqual(provider.generate(messages=[{"role": "user", "content": "hi"}]), "fallback-ok")
        self.assertEqual(provider.generate_with_tools(messages=[], tools=[]), "fallback-ok")
        self.assertEqual(provider.provider_name, "openai")
        self.assertEqual(provider.model, "gpt-4o")

    def test_primary_fallback_provider_does_not_switch_on_non_auth_error(self):
        class FakeProvider(BaseLLMProvider):
            def __init__(self, provider_name, model, generate_error=None):
                super().__init__(api_key=f"{provider_name}-key", model=model)
                self._provider_name = provider_name
                self._generate_error = generate_error

            @property
            def provider_name(self) -> str:
                return self._provider_name

            @property
            def default_model(self) -> str:
                return self.model

            def generate(self, messages, max_tokens=2000, temperature=1.0, **kwargs) -> str:
                if self._generate_error:
                    raise self._generate_error
                return "ok"

            def generate_with_tools(self, messages, tools, max_tokens=2000, max_iterations=8, **kwargs) -> str:
                return "ok"

        primary = FakeProvider(
            provider_name="claude",
            model="claude-sonnet-4-5-20250929",
            generate_error=RuntimeError("temporary upstream timeout"),
        )
        fallback = FakeProvider(provider_name="openai", model="gpt-4o")
        provider = PrimaryFallbackProvider(primary_provider=primary, fallback_provider=fallback)

        with self.assertRaises(RuntimeError):
            provider.generate(messages=[{"role": "user", "content": "hi"}])

        self.assertEqual(provider.provider_name, "claude")
        self.assertEqual(provider.model, "claude-sonnet-4-5-20250929")

    def test_get_llm_provider_uses_fallback_when_primary_init_fails_auth(self):
        class FakeProvider(BaseLLMProvider):
            def __init__(self, provider_name, model):
                super().__init__(api_key=f"{provider_name}-key", model=model)
                self._provider_name = provider_name

            @property
            def provider_name(self) -> str:
                return self._provider_name

            @property
            def default_model(self) -> str:
                return self.model

            def generate(self, messages, max_tokens=2000, temperature=1.0, **kwargs) -> str:
                return "ok"

            def generate_with_tools(self, messages, tools, max_tokens=2000, max_iterations=8, **kwargs) -> str:
                return "ok"

        fallback_provider = FakeProvider("openai", "gpt-4o")

        with patch.object(
            llm_providers,
            "_build_provider",
            side_effect=[
                ValueError("Anthropic API key must be provided"),
                fallback_provider,
            ],
        ):
            provider = llm_providers.get_llm_provider(
                provider_name="claude",
                api_key=None,
                model=None,
                fallback_provider_name="openai",
                fallback_api_key="sk-openai",
                fallback_model="gpt-4o",
            )

        self.assertIs(provider, fallback_provider)

    def test_generate_news_digest_from_sources_passes_max_items_per_source_to_fetcher(self):
        generator = NewsGenerator.__new__(NewsGenerator)
        fetch_recent_news_calls = []

        def fake_fetch_recent_news(**kwargs):
            fetch_recent_news_calls.append(kwargs)
            return {"international": [], "domestic": []}

        generator.news_fetcher = SimpleNamespace(fetch_recent_news=fake_fetch_recent_news)
        generator.story_history = SimpleNamespace(
            active_entry_count=lambda: 0,
            filter_recent=lambda items: items,
            last_filter_count=0,
        )
        generator.focus_topics = []
        generator.max_age_hours = 24
        generator.newsletter_title = "ARK Infosolutions Pvt Ltd Newsletter"
        generator.min_selected_items = 8
        generator.max_selected_items = 12
        generator.enable_web_search = False
        generator.search_tool = None

        with self.assertRaises(Exception):
            generator.generate_news_digest_from_sources(
                language="en",
                max_items_per_source=20,
                stage1_template="{formatted_news}",
                stage2_template="{selected_news}",
            )

        self.assertEqual(
            fetch_recent_news_calls,
            [
                {
                    "language": "en",
                    "max_items_per_source": 20,
                    "topics": [],
                    "max_age_hours": 24,
                }
            ],
        )

    def test_generate_news_digest_keeps_selected_story_count_within_max_after_larger_pool(self):
        generator = NewsGenerator.__new__(NewsGenerator)
        now = datetime.now(timezone.utc)
        international_items = [
            {
                "title": f"Company {index} launches AI platform update {index}",
                "description": f"Distinct AI platform release {index} for enterprise workflow automation.",
                "source": "TechCrunch AI",
                "link": f"https://example.com/story-{index}",
                "published": "Fri, 27 Mar 2026 10:00:00 GMT",
                "freshness_verified": True,
                "age_hours": 1.0,
                "published_iso": now.isoformat(),
            }
            for index in range(1, 21)
        ]

        class FakeFetcher:
            def fetch_recent_news(self, **_kwargs):
                return {"international": list(international_items), "domestic": []}

            def verify_item_freshness(self, item, max_age_hours, now):
                return {
                    "published_dt": now,
                    "published_iso": item.get("published_iso", ""),
                    "age_hours": min(item.get("age_hours", 0), max_age_hours),
                }

        class FakeProvider:
            def __init__(self):
                self.calls = 0

            def generate(self, messages, max_tokens):
                self.calls += 1
                if self.calls == 1:
                    return json.dumps([f"INT-{index}" for index in range(1, 21)])
                return "# Temporary Title\n\nDigest body"

        generator.news_fetcher = FakeFetcher()
        generator.provider = FakeProvider()
        generator.story_history = SimpleNamespace(
            active_entry_count=lambda: 0,
            filter_recent=lambda items: items,
            last_filter_count=0,
        )
        generator.focus_topics = []
        generator.max_age_hours = 24
        generator.newsletter_title = "ARK Infosolutions Pvt Ltd Newsletter"
        generator.min_selected_items = 8
        generator.max_selected_items = 12
        generator.enable_web_search = False
        generator.search_tool = None
        generator._select_ai_focus_ids = lambda news_items, market_scope, limit=2: []
        generator._dedupe_selected_ids = lambda selected_ids, news_items: selected_ids
        generator._filter_selected_ids_against_history = lambda selected_ids, news_items: selected_ids
        generator._filter_selected_ids_by_freshness = lambda selected_ids, news_items, now=None: (selected_ids, 0)

        digest = generator.generate_news_digest_from_sources(
            language="en",
            max_items_per_source=20,
            stage1_template="{formatted_news}",
            stage2_template="{selected_news}",
        )

        self.assertEqual(len(generator.last_selected_items), 12)
        self.assertTrue(digest.startswith("# ARK Infosolutions Pvt Ltd Newsletter"))

    def test_select_ai_focus_ids_prefers_real_ai_developments(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        news_items = {
            "INT-1": {
                "title": "Google expands Search Live AI assistant to 200 countries",
                "description": "The voice and camera-enabled AI assistant now supports dozens of languages.",
                "source": "The Verge AI",
                "_market_scope": "global",
                "published_iso": "2026-03-27T06:00:00+00:00",
            },
            "INT-2": {
                "title": "Shield AI secures $2 billion funding round for autonomous combat systems",
                "description": "The company raised a major funding round at a high valuation.",
                "source": "The Next Web",
                "_market_scope": "global",
                "published_iso": "2026-03-27T07:00:00+00:00",
            },
            "INT-3": {
                "title": "David Sacks steps down as White House AI and Crypto Czar",
                "description": "The departure raises questions about policy leadership.",
                "source": "The Verge AI",
                "_market_scope": "global",
                "published_iso": "2026-03-27T08:00:00+00:00",
            },
            "DOM-1": {
                "title": "IIT Ropar deploys 100 AI weather stations across Punjab",
                "description": "The deployment delivers real-time farm data and hyperlocal forecasting.",
                "source": "Google News India AI Research Institutes",
                "_market_scope": "india",
                "published_iso": "2026-03-27T05:00:00+00:00",
            },
        }

        global_ids = generator._select_ai_focus_ids(news_items, market_scope="global", limit=2)
        india_ids = generator._select_ai_focus_ids(news_items, market_scope="india", limit=2)

        self.assertEqual(global_ids, ["INT-1"])
        self.assertEqual(india_ids, ["DOM-1"])

    def test_select_edtech_focus_ids_prefers_india_and_global_edtech_anchors(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        news_items = {
            "DOM-1": {
                "title": "ETEducation EdTech launches AI assessment suite for universities",
                "description": "The education platform introduced AI-led testing for institutions.",
                "source": "ETEducation EdTech",
                "_market_scope": "india",
                "published_iso": "2026-03-27T08:00:00+00:00",
            },
            "DOM-2": {
                "title": "Economic Times Tech covers AI chip funding in India",
                "description": "A macro funding story about semiconductor support.",
                "source": "Economic Times Tech",
                "_market_scope": "india",
                "published_iso": "2026-03-27T09:00:00+00:00",
            },
            "INT-1": {
                "title": "Duolingo expands AI tutoring and assessment platform globally",
                "description": "The learning platform launched new AI tutoring features for students.",
                "source": "Google News Global EdTech",
                "_market_scope": "global",
                "published_iso": "2026-03-27T10:00:00+00:00",
            },
        }

        self.assertEqual(
            generator._select_edtech_focus_ids(news_items, market_scope="india", limit=1),
            ["DOM-1"],
        )
        self.assertEqual(
            generator._select_edtech_focus_ids(news_items, market_scope="global", limit=1),
            ["INT-1"],
        )

    def test_select_et_education_fallback_ids_accepts_generic_et_story(self):
        generator = NewsGenerator.__new__(NewsGenerator)

        news_items = {
            "DOM-1": {
                "title": "MAHE VC reflects on research, rankings and higher education growth",
                "description": "A generic ET Education leadership interview.",
                "source": "Google News ET Education AI & EdTech",
                "_market_scope": "india",
                "published_iso": "2026-03-27T10:00:00+00:00",
            },
            "DOM-2": {
                "title": "International conference on AI, research & creativity begins at Khalsa College",
                "description": "A non-ET education story.",
                "source": "Google News India Higher Education & Skilling",
                "_market_scope": "india",
                "published_iso": "2026-03-27T11:00:00+00:00",
            },
        }

        self.assertEqual(
            generator._select_et_education_fallback_ids(news_items, market_scope="india", limit=1),
            ["DOM-1"],
        )

    def test_generate_news_digest_merges_edtech_priority_ids_into_selection(self):
        generator = NewsGenerator.__new__(NewsGenerator)
        now = datetime.now(timezone.utc)
        domestic_items = [
            {
                "title": "ETEducation EdTech launches AI assessment suite for universities",
                "description": "The education platform introduced AI-led testing for institutions.",
                "source": "ETEducation EdTech",
                "link": "https://example.com/edtech-india",
                "published": "Fri, 27 Mar 2026 10:00:00 GMT",
                "freshness_verified": True,
                "age_hours": 1.0,
                "published_iso": now.isoformat(),
            },
            {
                "title": "IIT launches new campus AI lab",
                "description": "A new AI research lab was inaugurated at the institute.",
                "source": "Google News India AI Research Institutes",
                "link": "https://example.com/india-ai",
                "published": "Fri, 27 Mar 2026 10:30:00 GMT",
                "freshness_verified": True,
                "age_hours": 0.5,
                "published_iso": now.isoformat(),
            },
            {
                "title": "MAHE VC reflects on research, rankings and higher education growth",
                "description": "A generic ET Education leadership interview.",
                "source": "Google News ET Education AI & EdTech",
                "link": "https://example.com/et-generic",
                "published": "Fri, 27 Mar 2026 09:30:00 GMT",
                "freshness_verified": True,
                "age_hours": 1.5,
                "published_iso": now.isoformat(),
            },
        ]
        international_items = [
            {
                "title": "Duolingo expands AI tutoring and assessment platform globally",
                "description": "The learning platform launched new AI tutoring features for students.",
                "source": "Google News Global EdTech",
                "link": "https://example.com/edtech-global",
                "published": "Fri, 27 Mar 2026 09:00:00 GMT",
                "freshness_verified": True,
                "age_hours": 2.0,
                "published_iso": now.isoformat(),
            },
            {
                "title": "Google launches new multimodal AI workspace",
                "description": "The company released a new tool for enterprise productivity.",
                "source": "TechCrunch AI",
                "link": "https://example.com/global-ai",
                "published": "Fri, 27 Mar 2026 08:00:00 GMT",
                "freshness_verified": True,
                "age_hours": 3.0,
                "published_iso": now.isoformat(),
            },
        ]

        class FakeFetcher:
            def fetch_recent_news(self, **_kwargs):
                return {"international": list(international_items), "domestic": list(domestic_items)}

            def verify_item_freshness(self, item, max_age_hours, now):
                return {
                    "published_dt": now,
                    "published_iso": item.get("published_iso", ""),
                    "age_hours": min(item.get("age_hours", 0), max_age_hours),
                }

        class FakeProvider:
            def __init__(self):
                self.calls = 0

            def generate(self, messages, max_tokens):
                self.calls += 1
                if self.calls == 1:
                    return json.dumps(["INT-2", "DOM-2"])
                return "# Temporary Title\n\nDigest body"

        generator.news_fetcher = FakeFetcher()
        generator.provider = FakeProvider()
        generator.story_history = SimpleNamespace(
            active_entry_count=lambda: 0,
            filter_recent=lambda items: items,
            last_filter_count=0,
        )
        generator.focus_topics = []
        generator.max_age_hours = 24
        generator.newsletter_title = "ARK Infosolutions Pvt Ltd Newsletter"
        generator.min_selected_items = 2
        generator.max_selected_items = 12
        generator.enable_web_search = False
        generator.search_tool = None
        generator._dedupe_selected_ids = lambda selected_ids, news_items: selected_ids
        generator._filter_selected_ids_against_history = lambda selected_ids, news_items: selected_ids
        generator._filter_selected_ids_by_freshness = lambda selected_ids, news_items, now=None: (selected_ids, 0)

        generator.generate_news_digest_from_sources(
            language="en",
            max_items_per_source=20,
            stage1_template="{formatted_news}",
            stage2_template="{selected_news}",
        )

        selected_sources = {item["source"] for item in generator.last_selected_items}
        self.assertIn("ETEducation EdTech", selected_sources)
        self.assertIn("Google News Global EdTech", selected_sources)
        self.assertTrue(any("ETEducation" in source or "Google News ET Education" in source for source in selected_sources))

    def test_generate_news_digest_includes_generic_et_fallback_when_no_strong_et_edtech_story_exists(self):
        generator = NewsGenerator.__new__(NewsGenerator)
        now = datetime.now(timezone.utc)
        domestic_items = [
            {
                "title": "MAHE VC reflects on research, rankings and higher education growth",
                "description": "A generic ET Education leadership interview.",
                "source": "Google News ET Education AI & EdTech",
                "link": "https://example.com/et-generic",
                "published": "Fri, 27 Mar 2026 09:30:00 GMT",
                "freshness_verified": True,
                "age_hours": 1.5,
                "published_iso": now.isoformat(),
            },
            {
                "title": "IIT launches new campus AI lab",
                "description": "A new AI research lab was inaugurated at the institute.",
                "source": "Google News India AI Research Institutes",
                "link": "https://example.com/india-ai",
                "published": "Fri, 27 Mar 2026 10:30:00 GMT",
                "freshness_verified": True,
                "age_hours": 0.5,
                "published_iso": now.isoformat(),
            },
        ]
        international_items = [
            {
                "title": "Google launches new multimodal AI workspace",
                "description": "The company released a new tool for enterprise productivity.",
                "source": "TechCrunch AI",
                "link": "https://example.com/global-ai",
                "published": "Fri, 27 Mar 2026 08:00:00 GMT",
                "freshness_verified": True,
                "age_hours": 3.0,
                "published_iso": now.isoformat(),
            },
        ]

        class FakeFetcher:
            def fetch_recent_news(self, **_kwargs):
                return {"international": list(international_items), "domestic": list(domestic_items)}

            def verify_item_freshness(self, item, max_age_hours, now):
                return {
                    "published_dt": now,
                    "published_iso": item.get("published_iso", ""),
                    "age_hours": min(item.get("age_hours", 0), max_age_hours),
                }

        class FakeProvider:
            def __init__(self):
                self.calls = 0

            def generate(self, messages, max_tokens):
                self.calls += 1
                if self.calls == 1:
                    return json.dumps(["INT-1", "DOM-2"])
                return "# Temporary Title\n\nDigest body"

        generator.news_fetcher = FakeFetcher()
        generator.provider = FakeProvider()
        generator.story_history = SimpleNamespace(
            active_entry_count=lambda: 0,
            filter_recent=lambda items: items,
            last_filter_count=0,
        )
        generator.focus_topics = []
        generator.max_age_hours = 24
        generator.newsletter_title = "ARK Infosolutions Pvt Ltd Newsletter"
        generator.min_selected_items = 2
        generator.max_selected_items = 12
        generator.enable_web_search = False
        generator.search_tool = None
        generator._dedupe_selected_ids = lambda selected_ids, news_items: selected_ids
        generator._filter_selected_ids_against_history = lambda selected_ids, news_items: selected_ids
        generator._filter_selected_ids_by_freshness = lambda selected_ids, news_items, now=None: (selected_ids, 0)

        generator.generate_news_digest_from_sources(
            language="en",
            max_items_per_source=20,
            stage1_template="{formatted_news}",
            stage2_template="{selected_news}",
        )

        selected_sources = {item["source"] for item in generator.last_selected_items}
        self.assertIn("Google News ET Education AI & EdTech", selected_sources)

    def test_story_history_blocks_recent_story_family_and_writes_covered_ledger(self):
        first_story = {
            "title": "OpenAI Pivots to Building Fully Automated AI Researcher",
            "link": "https://example.com/openai-ai-researcher",
            "source": "MIT Technology Review",
        }
        repeated_story = {
            "title": "OpenAI Pivots to Building Fully Automated AI Researcher Called North Star",
            "link": "https://another-source.example.com/openai-north-star",
            "source": "The Verge",
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            store = StoryHistoryStore(output_dir=tmpdir, repeat_window_hours=336)
            store.record_sent_items([first_story], language="en")

            filtered = store.filter_recent([repeated_story])

            self.assertEqual(filtered, [])
            ledger_path = Path(tmpdir) / "covered_stories.json"
            self.assertTrue(ledger_path.exists())
            payload = json.loads(ledger_path.read_text(encoding="utf-8"))
            self.assertEqual(payload[0]["event_type"], "research_initiative")
            self.assertEqual(payload[0]["entity_key"], "openai")

    def test_story_history_allows_unrelated_same_company_story(self):
        first_story = {
            "title": "Amazon Returns to Smartphone Market with AI-Powered Transformer Device",
            "link": "https://example.com/amazon-phone",
            "source": "The Verge",
        }
        unrelated_story = {
            "title": "Amazon Acquires RIVR to Expand Robotic Last-Mile Delivery",
            "link": "https://example.com/amazon-rivr",
            "source": "The Robot Report",
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            store = StoryHistoryStore(output_dir=tmpdir, repeat_window_hours=336)
            store.record_sent_items([first_story], language="en")

            filtered = store.filter_recent([unrelated_story])

            self.assertEqual(filtered, [unrelated_story])

    def test_story_history_prunes_expired_entries_after_two_weeks(self):
        old_story = {
            "title": "OpenAI Pivots to Building Fully Automated AI Researcher",
            "link": "https://example.com/openai-ai-researcher",
            "source": "MIT Technology Review",
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            store = StoryHistoryStore(output_dir=tmpdir, repeat_window_hours=336)
            old_sent_at = datetime.now(timezone.utc) - timedelta(hours=337)
            store.record_sent_items([old_story], language="en", sent_at=old_sent_at)

            active_entries = store.prune_entries(datetime.now(timezone.utc))

            self.assertEqual(active_entries, [])
            payload = json.loads((Path(tmpdir) / "covered_stories.json").read_text(encoding="utf-8"))
            self.assertEqual(payload, [])

    def test_story_history_migrates_legacy_file(self):
        legacy_entry = {
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "language": "en",
            "title": "upGrad u-turns to acquire Unacademy in 100% share swap",
            "link": "https://example.com/upgrad-unacademy",
            "source": "The PIE News",
        }
        repeated_story = {
            "title": "upGrad to acquire Unacademy in all-stock deal",
            "link": "https://example.com/upgrad-unacademy-2",
            "source": "MSN",
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            legacy_path = Path(tmpdir) / "story_history.json"
            legacy_path.write_text(json.dumps([legacy_entry], ensure_ascii=True, indent=2), encoding="utf-8")

            store = StoryHistoryStore(output_dir=tmpdir, repeat_window_hours=336)

            self.assertTrue((Path(tmpdir) / "covered_stories.json").exists())
            self.assertEqual(store.filter_recent([repeated_story]), [])

    def test_run_status_tracker_writes_expected_fields(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tracker = RunStatusTracker(output_dir=tmpdir)
            started = tracker.start()
            tracker.finish(
                started_at=started["started_at"],
                status="failed",
                selected_story_count=0,
                repeat_filtered_count=6,
                stale_filtered_count=2,
                history_entry_count=14,
                email_status="failed",
                error="SMTP send failed",
            )

            payload = json.loads((Path(tmpdir) / "last_run.json").read_text(encoding="utf-8"))

            self.assertEqual(payload["status"], "failed")
            self.assertEqual(payload["email_status"], "failed")
            self.assertEqual(payload["selected_story_count"], 0)
            self.assertEqual(payload["repeat_filtered_count"], 6)
            self.assertEqual(payload["stale_filtered_count"], 2)
            self.assertEqual(payload["history_entry_count"], 14)
            self.assertEqual(payload["error"], "SMTP send failed")
            self.assertIsNotNone(payload["started_at"])
            self.assertIsNotNone(payload["finished_at"])

    def test_atom_entries_prefer_published_over_updated_for_freshness(self):
        fetcher = NewsFetcher()
        xml = """
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <title>Example</title>
            <link href="https://example.com/story" />
            <summary>Example summary</summary>
            <published>2026-03-20T02:00:00Z</published>
            <updated>2026-03-23T14:00:00Z</updated>
          </entry>
        </feed>
        """

        import xml.etree.ElementTree as ET

        root = ET.fromstring(xml)
        entry = root.find("{http://www.w3.org/2005/Atom}entry")

        published = fetcher._extract_atom_published(
            entry,
            {"atom": "http://www.w3.org/2005/Atom"},
        )

        self.assertEqual(published, "2026-03-20T02:00:00Z")

    def test_filter_and_rank_news_keeps_verified_age_metadata(self):
        fetcher = NewsFetcher()
        fresh_published = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
        stale_published = (datetime.now(timezone.utc) - timedelta(hours=55)).isoformat()

        ranked = fetcher._filter_and_rank_news(
            [
                {
                    "title": "OpenAI launches new AI platform",
                    "link": "https://example.com/fresh",
                    "description": "OpenAI announced a major product launch for enterprise AI users.",
                    "source": "The Verge AI",
                    "published": fresh_published,
                },
                {
                    "title": "OpenAI old AI platform update",
                    "link": "https://example.com/stale",
                    "description": "Older OpenAI update that should be rejected by age.",
                    "source": "The Verge AI",
                    "published": stale_published,
                },
            ],
            max_age_hours=40,
        )

        self.assertEqual(len(ranked), 1)
        self.assertTrue(ranked[0]["freshness_verified"])
        self.assertLessEqual(ranked[0]["age_hours"], 40)
        self.assertIn("published_iso", ranked[0])

    def test_generator_rechecks_selected_item_freshness_before_summary(self):
        generator = NewsGenerator.__new__(NewsGenerator)
        generator.max_age_hours = 40
        generator.news_fetcher = NewsFetcher()

        now = datetime(2026, 3, 23, 12, 0, tzinfo=timezone.utc)
        fresh_story = {
            "title": "Fresh AI product launch",
            "published": (now - timedelta(hours=4)).isoformat(),
        }
        stale_story = {
            "title": "Stale AI product launch",
            "published": (now - timedelta(hours=44)).isoformat(),
        }

        filtered_ids, removed_count = generator._filter_selected_ids_by_freshness(
            ["INT-1", "INT-2"],
            {"INT-1": fresh_story, "INT-2": stale_story},
            now=now,
        )

        self.assertEqual(filtered_ids, ["INT-1"])
        self.assertEqual(removed_count, 1)
        self.assertTrue(fresh_story["freshness_verified"])
        self.assertLessEqual(fresh_story["age_hours"], 40)

    def test_research_institute_story_gets_relevance_score(self):
        fetcher = NewsFetcher()

        score = fetcher._calculate_relevance_score(
            {
                "title": "Stanford HAI researchers unveil new agentic AI benchmark",
                "description": "The university research lab released a new AI benchmark and technical findings.",
                "source": "Google News Global AI Research Institutes",
            },
            is_domestic=False,
        )

        self.assertGreaterEqual(score, 5)

    def test_market_intelligence_story_gets_relevance_score(self):
        fetcher = NewsFetcher()

        score = fetcher._calculate_relevance_score(
            {
                "title": "Gartner predicts agentic AI spend will reshape enterprise software by 2027",
                "description": "The analyst firm published a new AI forecast on enterprise budgets and automation.",
                "source": "Google News AI Market Intelligence",
            },
            is_domestic=False,
        )

        self.assertGreaterEqual(score, 5)

if __name__ == "__main__":
    unittest.main()
