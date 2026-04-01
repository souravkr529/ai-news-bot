import os
import sys
from datetime import datetime
from src.config import Config
from src.logger import setup_logger
from src.news import NewsGenerator
from src.runtime_status import RunStatusTracker
from src.notifiers import (
    EmailNotifier,
    WebhookNotifier,
    SlackNotifier,
    TelegramNotifier,
    DiscordNotifier,
    FileNotifier
)

def _env_enabled(name: str, default: bool = False) -> bool:

    value = os.getenv(name)
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")

def main():

    logger = setup_logger("ai_news_bot")
    run_tracker = None
    run_started_at = None
    selected_story_count = 0
    repeat_filtered_count = 0
    stale_filtered_count = 0
    history_entry_count = 0
    email_status = "not_enabled"
    status_error = None
    languages = []
    notification_methods = []
    department_news_status = "disabled"

    try:

        config = Config()

        logger = setup_logger(
            "ai_news_bot",
            level=config.log_level,
            log_format=config.log_format
        )

        languages = config.ai_response_languages
        run_tracker = RunStatusTracker(config.file_output_dir)
        run_started_at = run_tracker.start()["started_at"]

        logger.info("=" * 60)
        logger.info("AI News Bot Starting")
        logger.info(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info(f"LLM Provider: {config.llm_provider}")
        if config.llm_model:
            logger.info(f"LLM Model: {config.llm_model}")
        if config.llm_fallback_provider:
            logger.info(f"LLM Fallback Provider: {config.llm_fallback_provider}")
        if config.llm_fallback_model:
            logger.info(f"LLM Fallback Model: {config.llm_fallback_model}")
        logger.info(f"Languages: {', '.join(languages)}")
        logger.info(f"Web Search: {config.enable_web_search}")
        logger.info(f"RSS Max Items/Source: {config.max_items_per_source}")
        logger.info("=" * 60)

        logger.info("Initializing news generator...")
        news_gen = NewsGenerator(
            provider_name=config.llm_provider,
            api_key=config.llm_api_key,
            model=config.llm_model,
            fallback_provider_name=config.llm_fallback_provider,
            fallback_api_key=config.llm_fallback_api_key,
            fallback_model=config.llm_fallback_model,
            enable_web_search=config.enable_web_search,
            focus_topics=config.news_topics,
            max_age_hours=config.news_max_age_hours,
            newsletter_title=config.newsletter_title,
            output_dir=config.file_output_dir,
            repeat_window_hours=config.news_repeat_block_hours,
            min_selected_items=config.newsletter_min_items,
            max_selected_items=config.newsletter_max_items,
        )

        notification_methods = config.notification_methods
        if "email" in notification_methods:
            email_status = "pending"
        logger.info(f"Enabled notification methods: {notification_methods}")

        overall_results = {"sent": [], "failed": []}

        for language in languages:
            logger.info("=" * 60)
            logger.info(f"Processing language: {language.upper()}")
            logger.info("=" * 60)

            try:

                logger.info(f"Generating AI news digest in {language.upper()} from real-time sources...")
                news_digest = news_gen.generate_news_digest_from_sources(
                    language=language,
                    max_items_per_source=config.max_items_per_source,
                    stage1_template=config.stage1_prompt_template,
                    stage2_template=config.stage2_prompt_template
                )

                logger.info(f"News digest generated for {language.upper()} ({len(news_digest)} characters)")
                selected_story_count += news_gen.last_selected_count
                repeat_filtered_count += news_gen.last_repeat_filtered_count
                stale_filtered_count += news_gen.last_stale_filtered_count
                history_entry_count = news_gen.last_history_entry_count
                if news_gen.last_stale_filtered_count:
                    logger.info(
                        "Freshness verification removed %s stale stories for %s",
                        news_gen.last_stale_filtered_count,
                        language.upper(),
                    )
                logger.info("-" * 60)
                logger.info(f"News Digest Preview ({language.upper()}):")
                logger.info("-" * 60)

                preview = news_digest[:500] + "..." if len(news_digest) > 500 else news_digest
                logger.info(preview)
                logger.info("-" * 60)

                lang_results = {"sent": [], "failed": []}

                if "email" in notification_methods:
                    logger.info(f"Sending email notification for {language.upper()}...")
                    email_notifier = EmailNotifier()
                    if email_notifier.send(news_digest, language=language):
                        lang_results["sent"].append("email")
                        email_status = "sent"
                        logger.info(f"Email notification sent successfully for {language.upper()}")
                    else:
                        lang_results["failed"].append("email")
                        if email_status != "sent":
                            email_status = "failed"
                        logger.warning(f"Email notification failed for {language.upper()}")

                if "webhook" in notification_methods:
                    logger.info(f"Sending webhook notification for {language.upper()}...")
                    webhook_notifier = WebhookNotifier()
                    if webhook_notifier.send(news_digest, language=language):
                        lang_results["sent"].append("webhook")
                        logger.info(f"Webhook notification sent successfully for {language.upper()}")
                    else:
                        lang_results["failed"].append("webhook")
                        logger.warning(f"Webhook notification failed for {language.upper()}")

                if "slack" in notification_methods:
                    logger.info(f"Sending Slack notification for {language.upper()}...")
                    slack_notifier = SlackNotifier()
                    if slack_notifier.send(news_digest, language=language):
                        lang_results["sent"].append("slack")
                        logger.info(f"Slack notification sent successfully for {language.upper()}")
                    else:
                        lang_results["failed"].append("slack")
                        logger.warning(f"Slack notification failed for {language.upper()}")

                if "telegram" in notification_methods:
                    logger.info(f"Sending Telegram notification for {language.upper()}...")
                    telegram_notifier = TelegramNotifier()
                    if telegram_notifier.send(news_digest, language=language):
                        lang_results["sent"].append("telegram")
                        logger.info(f"Telegram notification sent successfully for {language.upper()}")
                    else:
                        lang_results["failed"].append("telegram")
                        logger.warning(f"Telegram notification failed for {language.upper()}")

                if "discord" in notification_methods:
                    logger.info(f"Sending Discord notification for {language.upper()}...")
                    discord_notifier = DiscordNotifier()
                    if discord_notifier.send(news_digest, language=language):
                        lang_results["sent"].append("discord")
                        logger.info(f"Discord notification sent successfully for {language.upper()}")
                    else:
                        lang_results["failed"].append("discord")
                        logger.warning(f"Discord notification failed for {language.upper()}")

                if "file" in notification_methods:
                    logger.info(f"Writing digest to disk for {language.upper()}...")
                    file_notifier = FileNotifier()
                    if file_notifier.send(news_digest, language=language):
                        lang_results["sent"].append("file")
                        logger.info(f"Digest written to disk successfully for {language.upper()}")
                    else:
                        lang_results["failed"].append("file")
                        logger.warning(f"Writing digest to disk failed for {language.upper()}")

                for method in lang_results["sent"]:
                    result_key = f"{method} ({language.upper()})"
                    if result_key not in overall_results["sent"]:
                        overall_results["sent"].append(result_key)

                for method in lang_results["failed"]:
                    result_key = f"{method} ({language.upper()})"
                    if result_key not in overall_results["failed"]:
                        overall_results["failed"].append(result_key)

                history_should_record = (
                    ("email" in lang_results["sent"])
                    or ("email" not in notification_methods and bool(lang_results["sent"]))
                )
                if history_should_record:
                    recorded_count = news_gen.record_selected_history(language=language)
                    history_entry_count = news_gen.last_history_entry_count
                    logger.info(
                        f"Recorded {recorded_count} sent stories in history for {language.upper()}"
                    )

                logger.info(f"Language {language.upper()} completed successfully")

            except Exception as lang_error:
                status_error = str(lang_error)
                logger.error(f"Error processing language {language.upper()}: {str(lang_error)}", exc_info=True)

                for method in notification_methods:
                    result_key = f"{method} ({language.upper()})"
                    if result_key not in overall_results["failed"]:
                        overall_results["failed"].append(result_key)

        logger.info("=" * 60)
        logger.info("AI News Bot Completed")
        logger.info(f"Processed {len(languages)} language(s): {', '.join(lang.upper() for lang in languages)}")
        logger.info(f"Successfully sent: {', '.join(overall_results['sent']) if overall_results['sent'] else 'None'}")
        if overall_results["failed"]:
            logger.warning(f"Failed to send: {', '.join(overall_results['failed'])}")
        logger.info("=" * 60)

        if notification_methods and not overall_results["sent"]:
            logger.error("All notifications failed")
            status_error = status_error or "All notifications failed"
            return 1

        if _env_enabled("RUN_DEPARTMENT_NEWS", default=False):
            logger.info("=" * 60)
            logger.info("Starting Department News Runs")
            logger.info("=" * 60)
            try:
                from department_news_bot import main as run_department_news

                department_exit_code = run_department_news()
                if department_exit_code == 0:
                    department_news_status = "success"
                    logger.info("Department newsletters completed successfully")
                else:
                    department_news_status = "failed"
                    status_error = status_error or "Department newsletters failed"
                    logger.error("Department newsletters failed")
                    return department_exit_code
            except Exception as department_error:
                department_news_status = "failed"
                status_error = str(department_error)
                logger.error(
                    f"Department newsletter execution error: {department_error}",
                    exc_info=True,
                )
                return 1

        return 0

    except KeyboardInterrupt:
        logger.info("Application interrupted by user")
        status_error = "Application interrupted by user"
        return 130

    except Exception as e:
        logger.error(f"Application error: {str(e)}", exc_info=True)
        status_error = str(e)
        return 1

    finally:
        if run_tracker and run_started_at:
            succeeded = not notification_methods or email_status == "sent" or "email" not in notification_methods
            final_email_status = email_status
            if not succeeded and "email" in notification_methods and final_email_status == "pending":
                final_email_status = "failed"
            run_tracker.finish(
                started_at=run_started_at,
                status="success" if succeeded else "failed",
                selected_story_count=selected_story_count,
                repeat_filtered_count=repeat_filtered_count,
                stale_filtered_count=stale_filtered_count,
                history_entry_count=history_entry_count,
                email_status=final_email_status,
                error=None if succeeded else status_error,
                extra={
                    "languages": languages,
                    "notification_methods": notification_methods,
                    "department_news_status": department_news_status,
                },
            )

if __name__ == "__main__":
    sys.exit(main())
