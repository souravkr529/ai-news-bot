import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

class RunStatusTracker:

    def __init__(self, output_dir: Optional[str] = None, filename: str = "last_run.json"):
        self.output_dir = Path(output_dir or os.getenv("FILE_OUTPUT_DIR", "output"))
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.status_path = self.output_dir / filename

    def start(self) -> Dict[str, Any]:

        payload = {
            "started_at": datetime.now(timezone.utc).isoformat(),
            "finished_at": None,
            "status": "running",
            "selected_story_count": 0,
            "repeat_filtered_count": 0,
            "stale_filtered_count": 0,
            "history_entry_count": 0,
            "email_status": "pending",
            "error": None,
        }
        self._write(payload)
        return payload

    def finish(
        self,
        started_at: str,
        status: str,
        selected_story_count: int,
        repeat_filtered_count: int,
        stale_filtered_count: int,
        history_entry_count: int,
        email_status: str,
        error: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:

        payload = {
            "started_at": started_at,
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "status": status,
            "selected_story_count": selected_story_count,
            "repeat_filtered_count": repeat_filtered_count,
            "stale_filtered_count": stale_filtered_count,
            "history_entry_count": history_entry_count,
            "email_status": email_status,
            "error": error,
        }
        if extra:
            payload.update(extra)
        self._write(payload)
        return payload

    def _write(self, payload: Dict[str, Any]) -> None:
        self.status_path.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2),
            encoding="utf-8",
        )
