"""The evening draft waiting for each user, kept on disk so it survives a restart."""
import json
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from const import CONFIG_PATH

DRAFTS_DIR = Path(CONFIG_PATH + "/drafts")

# Until this hour, a message still counts towards yesterday's unanswered draft.
CATCH_UP_HOUR = 12


@dataclass
class Draft:
    day: str  # YYYY-MM-DD
    text: str
    facts: list[str]

    @property
    def date(self) -> date:
        return date.fromisoformat(self.day)


def _path(user_id: int) -> Path:
    return DRAFTS_DIR / f"{user_id}.json"


def save(user_id: int, draft: Draft):
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    _path(user_id).write_text(json.dumps(asdict(draft)), encoding="utf-8")


def load(user_id: int) -> Optional[Draft]:
    try:
        return Draft(**json.loads(_path(user_id).read_text(encoding="utf-8")))
    except (FileNotFoundError, json.JSONDecodeError, TypeError):
        return None


def take(user_id: int, day: Optional[str] = None) -> Optional[Draft]:
    """Remove and return the draft, so a double tap can't save it twice."""
    draft = load(user_id)
    if draft is None or (day is not None and draft.day != day):
        return None
    _path(user_id).unlink(missing_ok=True)
    return draft


def take_current(user_id: int, now: Optional[datetime] = None) -> Optional[Draft]:
    """Take the draft that a new message belongs to, if there is one."""
    now = now or datetime.now()
    draft = load(user_id)
    if draft is None:
        return None
    yesterday = now.date() - timedelta(days=1)
    if draft.date == now.date() or (draft.date == yesterday and now.hour < CATCH_UP_HOUR):
        return take(user_id, draft.day)
    return None
