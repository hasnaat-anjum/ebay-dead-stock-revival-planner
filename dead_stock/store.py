"""Atomic JSON store with a .bak backup and an event history."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .models import Listing

DEFAULT_STORE = Path("dead_stock_data.json")


class Store:
    """Listings + history persisted as one JSON file.

    Writes are atomic: data goes to a temp file in the same directory,
    is fsynced, the previous file is copied to ``<name>.bak``, and the
    temp file is renamed over the original.  A crash mid-write can
    therefore never leave a half-written store.
    """

    def __init__(self, path: str | Path = DEFAULT_STORE):
        self.path = Path(path)
        self.listings: list[Listing] = []
        self.history: list[dict] = []

    @property
    def backup_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".bak")

    def load(self) -> "Store":
        if not self.path.exists():
            self.listings, self.history = [], []
            return self
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            # Fall back to the backup rather than losing the seller's data.
            if self.backup_path.exists():
                data = json.loads(self.backup_path.read_text(encoding="utf-8"))
            else:
                raise
        self.listings = [Listing.from_dict(item) for item in data.get("listings", [])]
        self.history = list(data.get("history", []))
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "listings": [item.to_dict() for item in self.listings],
            "history": self.history,
        }
        text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=self.path.name + ".", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            if self.path.exists():
                shutil.copyfile(self.path, self.backup_path)
            os.replace(tmp_name, self.path)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def record(self, event: str, detail: str) -> None:
        self.history.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "event": event,
                "detail": detail,
            }
        )

    def upsert_many(self, incoming: list[Listing]) -> tuple[int, int]:
        """Insert or update by (sku, channel). Returns (added, updated)."""
        index = {item.key: i for i, item in enumerate(self.listings)}
        added = updated = 0
        for item in incoming:
            if item.key in index:
                self.listings[index[item.key]] = item
                updated += 1
            else:
                index[item.key] = len(self.listings)
                self.listings.append(item)
                added += 1
        return added, updated
