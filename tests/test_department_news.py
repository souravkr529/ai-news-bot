import unittest
from pathlib import Path
import sys
import types
from unittest.mock import call, patch

sys.modules.setdefault("yaml", types.SimpleNamespace(safe_load=lambda *_args, **_kwargs: {}))
sys.modules.setdefault("dotenv", types.SimpleNamespace(load_dotenv=lambda *_args, **_kwargs: None))
sys.modules.setdefault("anthropic", types.SimpleNamespace(Anthropic=object))
sys.modules.setdefault("openai", types.SimpleNamespace(OpenAI=object))
sys.modules.setdefault("requests", types.SimpleNamespace(get=lambda *_args, **_kwargs: None))
google_module = sys.modules.setdefault("google", types.ModuleType("google"))
generativeai_module = types.SimpleNamespace(configure=lambda *_args, **_kwargs: None)
setattr(google_module, "generativeai", generativeai_module)
sys.modules.setdefault("google.generativeai", generativeai_module)

from src.department_news import DepartmentNewsFetcher, DepartmentNewsGenerator
from src.llm_providers.openai_provider import OpenAIProvider
import department_news_bot

class DepartmentNewsTests(unittest.TestCase):
    def test_department_recipient_env_is_parsed_as_comma_list(self):
        generator = DepartmentNewsGenerator.__new__(DepartmentNewsGenerator)

        with patch.dict(
            "os.environ",
            {"EMAIL_HR_TO": "hrlead@example.com, hrmanager@example.com"},
            clear=False,
        ):
            recipients = generator.get_department_recipients("hr")

        self.assertEqual(recipients, ["hrlead@example.com", "hrmanager@example.com"])

    def test_apply_heading_replaces_existing_title_and_section(self):
        generator = DepartmentNewsGenerator.__new__(DepartmentNewsGenerator)
        generator.newsletter_title = "ARK Infosolutions Pvt Ltd Newsletter"

        output = generator._apply_heading(
            "# Old Newsletter\n\n## Old Section\n\nBody content",
            "finance",
        )

        self.assertTrue(output.startswith("# ARK Infosolutions Pvt Ltd Newsletter"))
        self.assertIn("## AI News on Finance", output)
        self.assertNotIn("# Old Newsletter", output)
        self.assertNotIn("## Old Section", output)

    def test_strip_model_preamble_removes_leading_chatty_text(self):
        generator = DepartmentNewsGenerator.__new__(DepartmentNewsGenerator)

        cleaned = generator._strip_model_preamble(
            "Let me work with the provided articles and filter them based on the criteria:\n\n"
            "## Sales - India\n\n"
            "Body content"
        )

        self.assertTrue(cleaned.startswith("## Sales - India"))
        self.assertNotIn("Let me work with the provided articles", cleaned)

    def test_department_fetcher_requires_ai_and_department_keywords(self):
        fetcher = DepartmentNewsFetcher()

        relevant_score = fetcher._calculate_relevance_score(
            {
                "title": "AI recruiting platform launches new talent screening workflow",
                "description": "The HR team uses generative AI to automate hiring operations.",
                "source": "HR Tech",
            },
            department="hr",
            is_domestic=True,
        )
        irrelevant_score = fetcher._calculate_relevance_score(
            {
                "title": "AI chip startup raises funding",
                "description": "New accelerator targets model training workloads.",
                "source": "TechCrunch",
            },
            department="hr",
            is_domestic=False,
        )

        self.assertGreaterEqual(relevant_score, 9)
        self.assertEqual(irrelevant_score, 0)

    def test_history_store_is_isolated_per_department(self):
        generator = DepartmentNewsGenerator.__new__(DepartmentNewsGenerator)
        generator.output_dir = Path("output")
        generator.repeat_window_hours = 336

        with patch("src.department_news.StoryHistoryStore") as mock_store:
            generator._history_store("hr")
            generator._history_store("finance")

        hr_call = mock_store.call_args_list[0]
        finance_call = mock_store.call_args_list[1]

        self.assertIn(str(Path("output") / "department_news" / "hr"), hr_call.kwargs["output_dir"])
        self.assertIn(str(Path("output") / "department_news" / "finance"), finance_call.kwargs["output_dir"])
        self.assertNotEqual(hr_call.kwargs["output_dir"], finance_call.kwargs["output_dir"])

    def test_department_bot_uses_configured_max_items_per_source_for_all_departments(self):
        fake_config = types.SimpleNamespace(
            llm_provider="claude",
            llm_api_key="test-key",
            llm_model=None,
            enable_web_search=False,
            file_output_dir="output",
            news_max_age_hours=24,
            news_repeat_block_hours=336,
            newsletter_title="ARK Infosolutions Pvt Ltd Newsletter",
            ai_response_languages=["en"],
            log_level="INFO",
            log_format="%(message)s",
            max_items_per_source=20,
        )

        with patch("department_news_bot.Config", return_value=fake_config), \
             patch("department_news_bot.setup_logger"), \
             patch("department_news_bot.RunStatusTracker") as tracker_cls, \
             patch("department_news_bot.DepartmentNewsGenerator") as generator_cls, \
             patch("department_news_bot.EmailNotifier") as notifier_cls, \
             patch.dict("os.environ", {"DEPARTMENT_NEWS_ENABLED": "hr,finance,sales"}, clear=False):
            tracker_cls.return_value.start.return_value = {"started_at": "2026-03-27T00:00:00+00:00"}
            generator = generator_cls.return_value
            generator.get_department_recipients.return_value = ["team@example.com"]
            generator.generate_department_digest.return_value = "# Digest"
            generator.last_selected_count = 0
            generator.last_repeat_filtered_count = 0
            generator.last_stale_filtered_count = 0
            generator.last_history_entry_count = 0
            notifier_cls.return_value.send.return_value = True

            exit_code = department_news_bot.main()

        self.assertEqual(exit_code, 0)
        expected_calls = [
            call(department="hr", language="en", max_items_per_source=20),
            call(department="finance", language="en", max_items_per_source=20),
            call(department="sales", language="en", max_items_per_source=20),
        ]
        self.assertEqual(generator.generate_department_digest.call_args_list, expected_calls)

    def test_openai_provider_normalizes_anthropic_style_tools(self):
        provider = OpenAIProvider.__new__(OpenAIProvider)

        normalized = provider._normalize_tools(
            [
                {
                    "name": "web_search",
                    "description": "Search current AI news",
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string"},
                            "max_results": {"type": "integer"},
                        },
                        "required": ["query"],
                    },
                }
            ]
        )

        self.assertEqual(
            normalized,
            [
                {
                    "type": "function",
                    "function": {
                        "name": "web_search",
                        "description": "Search current AI news",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "query": {"type": "string"},
                                "max_results": {"type": "integer"},
                            },
                            "required": ["query"],
                        },
                    },
                }
            ],
        )

if __name__ == "__main__":
    unittest.main()
