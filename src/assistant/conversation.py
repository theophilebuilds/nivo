"""Per-conversation state for the advisor (src/assistant/advisor.py): the last turns and the pending clarification.

One small JSON file per conversation under data/conversations/ (data/ is git-ignored). The file name is a hash of the
conversation id, so a WhatsApp address ("whatsapp:+33…") never appears in a file name. No personal data is added:
only the messages the person sent and the advisor's replies, kept for the follow-up question.
"""

import hashlib
import json
import time
import uuid
from pathlib import Path

from src.collecte.common import DATA

CONV_DIR = DATA / "conversations"
MAX_TURNS = 12  # kept per conversation (the model only sees the last few)


def new_id():
    return uuid.uuid4().hex


def _key(conversation_id):
    return hashlib.sha256(str(conversation_id).encode()).hexdigest()[:24]


class Store:
    """File store: load(cid) -> state dict, save(cid, state). `root` is injectable for tests."""

    def __init__(self, root=None):
        self.root = Path(root) if root else CONV_DIR

    def path(self, conversation_id):
        return self.root / f"{_key(conversation_id)}.json"

    def load(self, conversation_id):
        p = self.path(conversation_id)
        if p.exists():
            try:
                return json.loads(p.read_text())
            except (json.JSONDecodeError, OSError):
                pass  # a broken file starts a fresh conversation
        return {"key": _key(conversation_id), "profile_id": None, "turns": [], "pending": None}

    def save(self, conversation_id, state):
        state["turns"] = state.get("turns", [])[-MAX_TURNS:]
        state["updated"] = time.time()
        self.root.mkdir(parents=True, exist_ok=True)
        p = self.path(conversation_id)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1))
        tmp.replace(p)
        return state


def add_turn(state, role, text, day=None):
    state.setdefault("turns", []).append({"role": role, "text": text, "day": day})
    return state
