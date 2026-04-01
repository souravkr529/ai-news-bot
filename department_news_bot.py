import os
import sys
from typing import List

from src.config import Config
from src.department_news import DEPARTMENT_DEFINITIONS, DepartmentNewsGenerator
from src.logger import setup_logger
from src.notifiers import EmailNotifier
from src.runtime_status import RunStatusTracker

def _parse_list(value: str) -> List[str]:
    if not value:
        return []
    normalized = value.replace(";", ",")
    return [item.strip().lower() for item in normalized.split(",") if item.strip()]

def main() -> int:
    logger = setup_logger("department_news_bot")
    config = Config()
    logger = setup_logger(
        "department_news_bot",
        level=config.log_level,
        log_format=config.log_format,
    )

    generator = DepartmentNewsGenerator(
        provider_name=config.llm_provider,
        api_key=config.llm_api_key,
        model=config.llm_model,
        enable_web_search=config.enable_web_search,
        fallback_provider_name=config.llm_fallback_provider,
        fallback_api_key=config.llm_fallback_api_key,
        fallback_model=config.llm_fallback_model,
        output_dir=config.file_output_dir,
        max_age_hours=config.news_max_age_hours,
        repeat_window_hours=config.news_repeat_block_hours,
        newsletter_title=config.newsletter_title,
    )
    logger.info("Department news max_items_per_source: %s", config.max_items_per_source)
    if config.llm_fallback_provider:
        logger.info(
            "Department news LLM fallback: %s (%s)",
            config.llm_fallback_provider,
            config.llm_fallback_model or "default",
        )

    enabled_departments = _parse_list(os.getenv("DEPARTMENT_NEWS_ENABLED", "hr,finance,sales"))
    languages = config.ai_response_languages
    overall_failed: List[str] = []

    for department in enabled_departments:
        if department not in DEPARTMENT_DEFINITIONS:
            logger.warning("Skipping unsupported department: %s", department)
            continue

        recipients = generator.get_department_recipients(department)
        if not recipients:
            logger.info(
                "Skipping %s because %s is not configured",
                department.upper(),
                DEPARTMENT_DEFINITIONS[department]["recipient_env"],
            )
            continue

        tracker = RunStatusTracker(
            output_dir=os.path.join(config.file_output_dir, "department_news", department),
            filename=f"last_run_{department}.json",
        )
        started_at = tracker.start()["started_at"]
        selected_story_count = 0
        repeat_filtered_count = 0
        stale_filtered_count = 0
        history_entry_count = 0
        email_status = "pending"
        error = None

        try:
            for language in languages:
                digest = generator.generate_department_digest(
                    department=department,
                    language=language,
                    max_items_per_source=config.max_items_per_source,
                )
                selected_story_count += generator.last_selected_count
                repeat_filtered_count += generator.last_repeat_filtered_count
                stale_filtered_count += generator.last_stale_filtered_count

                subject = DEPARTMENT_DEFINITIONS[department]["title"]
                if language.lower() != "en":
                    subject = f"{subject} [{language.upper()}]"

                notifier = EmailNotifier(
                    email_to=",".join(recipients),
                    email_to_separate="",
                )
                if notifier.send(digest, subject=subject, language=language):
                    email_status = "sent"
                else:
                    email_status = "failed"
                    overall_failed.append(f"{department.upper()} ({language.upper()})")

                generator.record_selected_history(department=department, language=language)
                history_entry_count = generator.last_history_entry_count

            tracker.finish(
                started_at=started_at,
                status="success" if email_status == "sent" else "failed",
                selected_story_count=selected_story_count,
                repeat_filtered_count=repeat_filtered_count,
                stale_filtered_count=stale_filtered_count,
                history_entry_count=history_entry_count,
                email_status=email_status,
                error=error,
                extra={
                    "department": department,
                    "languages": languages,
                    "recipients": recipients,
                },
            )
        except Exception as exc:
            error = str(exc)
            overall_failed.append(department.upper())
            logger.error("Department run failed for %s: %s", department.upper(), exc, exc_info=True)
            tracker.finish(
                started_at=started_at,
                status="failed",
                selected_story_count=selected_story_count,
                repeat_filtered_count=repeat_filtered_count,
                stale_filtered_count=stale_filtered_count,
                history_entry_count=history_entry_count,
                email_status="failed",
                error=error,
                extra={
                    "department": department,
                    "languages": languages,
                    "recipients": recipients,
                },
            )

    return 0 if not overall_failed else 1

if __name__ == "__main__":
    sys.exit(main())
