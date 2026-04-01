import os
import requests
from typing import Optional, Dict, Any
from datetime import datetime
from ..logger import setup_logger

logger = setup_logger(__name__)

class WebhookNotifier:

    def __init__(
        self,
        webhook_url: Optional[str] = None,
        timeout: int = 30
    ):
        self.webhook_url = webhook_url or os.getenv("WEBHOOK_URL")
        self.timeout = timeout

        if not self.webhook_url:
            logger.warning("Webhook URL not configured")
        else:
            logger.info(f"WebhookNotifier initialized (URL: {self._mask_url(self.webhook_url)})")

    def send(
        self,
        content: str,
        title: Optional[str] = None,
        additional_data: Optional[Dict[str, Any]] = None,
        language: str = "en"
    ) -> bool:
        if not self.webhook_url:
            logger.error("Webhook URL is not configured. Skipping webhook send.")
            return False

        try:

            if title is None:
                today = datetime.now().strftime("%Y-%m-%d")
                lang_suffix = f" [{language.upper()}]" if language != "en" else ""
                title = f"AI News Digest - {today}{lang_suffix}"

            payload = {
                "title": title,
                "content": content,
                "timestamp": datetime.now().isoformat(),
                "source": "Newsletter",
                "language": language
            }

            if additional_data:
                payload.update(additional_data)

            logger.info(f"Sending webhook to {self._mask_url(self.webhook_url)}")
            logger.debug(f"Payload keys: {list(payload.keys())}")

            response = requests.post(
                self.webhook_url,
                json=payload,
                timeout=self.timeout,
                headers={"Content-Type": "application/json"}
            )

            response.raise_for_status()

            logger.info(f"Webhook sent successfully (status: {response.status_code})")
            return True

        except requests.exceptions.Timeout:
            logger.error(f"Webhook request timed out after {self.timeout} seconds")
            return False
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to send webhook: {str(e)}", exc_info=True)
            return False
        except Exception as e:
            logger.error(f"Unexpected error sending webhook: {str(e)}", exc_info=True)
            return False

    def _mask_url(self, url: str) -> str:
        if not url:
            return ""

        try:
            from urllib.parse import urlparse
            parsed = urlparse(url)
            return f"{parsed.scheme}://{parsed.netloc}/***"
        except Exception:
            return "***"
