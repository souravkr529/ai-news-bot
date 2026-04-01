import os
from datetime import datetime
from pathlib import Path
from typing import Optional
from ..logger import setup_logger

logger = setup_logger(__name__)

class FileNotifier:

    def __init__(self, output_dir: Optional[str] = None):
        self.output_dir = Path(output_dir or os.getenv("FILE_OUTPUT_DIR", "output"))
        self.output_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"FileNotifier initialized (dir: {self.output_dir})")

    def send(self, content: str, language: str = "en") -> bool:
        try:
            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            dated_filename = f"ai-news-digest-{language}-{timestamp}.md"
            latest_filename = f"latest-{language}.md"

            dated_path = self.output_dir / dated_filename
            latest_path = self.output_dir / latest_filename

            dated_path.write_text(content, encoding="utf-8")
            latest_path.write_text(content, encoding="utf-8")

            logger.info(f"Digest written to {dated_path}")
            return True
        except Exception as exc:
            logger.error(f"Failed to write digest to disk: {exc}", exc_info=True)
            return False
