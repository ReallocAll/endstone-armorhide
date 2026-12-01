import sqlite3
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Flags:
    hide_armor: bool = False
    hide_elytra: bool = False


_DEFAULT_FLAGS = Flags()


class Settings:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        try:
            self._connection.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    player_id TEXT PRIMARY KEY,
                    hide_armor INTEGER NOT NULL,
                    hide_elytra INTEGER NOT NULL
                )
            """)
            self._flags = {
                UUID(player_id): Flags(bool(hide_armor), bool(hide_elytra))
                for player_id, hide_armor, hide_elytra in self._connection.execute(
                    "SELECT player_id, hide_armor, hide_elytra FROM settings"
                )
            }
        except (sqlite3.Error, ValueError):
            self._connection.close()
            raise

    def get(self, player_id: UUID) -> Flags:
        return self._flags.get(player_id, _DEFAULT_FLAGS)

    def set(self, player_id: UUID, flags: Flags) -> None:
        if flags == self.get(player_id):
            return

        if flags == _DEFAULT_FLAGS:
            with self._connection:
                self._connection.execute("DELETE FROM settings WHERE player_id = ?", (str(player_id),))
            del self._flags[player_id]
            return

        with self._connection:
            self._connection.execute(
                """
                INSERT INTO settings (player_id, hide_armor, hide_elytra) VALUES (?, ?, ?)
                ON CONFLICT(player_id) DO UPDATE SET
                    hide_armor = excluded.hide_armor,
                    hide_elytra = excluded.hide_elytra
                """,
                (str(player_id), flags.hide_armor, flags.hide_elytra),
            )
        self._flags[player_id] = flags

    def close(self) -> None:
        self._connection.close()
