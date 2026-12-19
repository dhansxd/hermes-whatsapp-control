"""Track current Hermes turns and their original command times."""

from collections import OrderedDict
from contextlib import closing
from math import isfinite
from pathlib import Path
import sqlite3
from threading import Lock


class OwnerTurns:
    def __init__(self):
        self._lock = Lock()
        self._turns = OrderedDict()

    def observe(self, route, message_id, stamp):
        # Baileys also serializes protobuf Long as two signed 32-bit words.
        if isinstance(stamp, dict):
            low, high = stamp.get("low"), stamp.get("high")
            if (type(low) is not int or type(high) is not int
                    or not -(1 << 31) <= low < (1 << 31) or not 0 <= high < (1 << 31)):
                return
            stamp = (high << 32) | (low & 0xffffffff)
        if type(stamp) is not int or stamp <= 0:
            return
        root, chat = route
        try:
            with closing(sqlite3.connect(Path(root) / "owner-message-times.sqlite", timeout=0.25)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS owner_times(
                    chat TEXT, message TEXT, sent_at INTEGER NOT NULL, staged INTEGER DEFAULT 0,
                    PRIMARY KEY(chat, message))""")
                db.execute("INSERT OR IGNORE INTO owner_times(chat, message, sent_at) VALUES (?, ?, ?)",
                           (chat, message_id, stamp))
        except (sqlite3.Error, OverflowError):
            # Missing timing evidence must never interrupt normal gateway delivery.
            return

    @staticmethod
    def _stage_time(route, message_id):
        root, chat = route
        path = Path(root) / "owner-message-times.sqlite"
        if not path.is_file():
            return None
        try:
            with closing(sqlite3.connect(path, timeout=0.25)) as db, db:
                result = db.execute("SELECT sent_at FROM owner_times WHERE chat=? AND message=?",
                                    (chat, message_id)).fetchone()
                if result:
                    # Keep this turn replayable after a restart, and leave queued messages untouched.
                    db.execute("DELETE FROM owner_times WHERE chat=? AND staged=1 AND message<>?", (chat, message_id))
                    db.execute("UPDATE owner_times SET staged=1 WHERE chat=? AND message=?", (chat, message_id))
                    return result[0]
        except sqlite3.Error:
            pass
        return None

    def record(self, route, task, turn_id, *, authenticated, message_id=None, sent_at=None):
        if not (route and task and turn_id):
            return
        key = (route, task, turn_id)
        with self._lock:
            if key not in self._turns:
                if authenticated and message_id:
                    sent_at = self._stage_time(route, message_id)
                elif type(sent_at) in (float, int) and isfinite(sent_at) and sent_at > 0:
                    sent_at = int(sent_at)
                else:
                    sent_at = None
                self._turns[key] = (authenticated, sent_at)
            while len(self._turns) > 32:
                self._turns.popitem(last=False)

    def is_current(self, route, task, turn_id):
        key = (route, task, turn_id)
        with self._lock:
            latest = next((identity for identity in reversed(self._turns) if identity[0] == route), None)
            return latest == key and self._turns[key][0]

    def sent_at(self, route, task, turn_id):
        with self._lock:
            return self._turns.get((route, task, turn_id), (False, None))[1]
