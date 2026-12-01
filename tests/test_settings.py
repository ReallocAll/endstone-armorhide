import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from endstone_armorhide.settings import Flags, Settings


class SettingsTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "plugin-data" / "settings.sqlite3"

    def open_settings(self):
        settings = Settings(self.path)
        self.addCleanup(settings.close)
        return settings

    def test_persistence_isolation_and_default_row_removal(self):
        first_player, second_player = uuid4(), uuid4()
        armor_only = Flags(hide_armor=True)
        elytra_only = Flags(hide_elytra=True)
        settings = self.open_settings()

        self.assertEqual(settings.get(first_player), Flags())
        settings.set(first_player, armor_only)
        self.assertEqual(settings.get(second_player), Flags())
        settings.set(second_player, elytra_only)
        settings.close()

        reopened = self.open_settings()
        self.assertEqual(reopened.get(first_player), armor_only)
        self.assertEqual(reopened.get(second_player), elytra_only)
        reopened.set(first_player, Flags())
        self.assertEqual(reopened.get(first_player), Flags())
        reopened.close()

        with closing(sqlite3.connect(self.path)) as database:
            rows = database.execute("SELECT player_id FROM settings").fetchall()
        self.assertEqual(rows, [(str(second_player),)])

    def test_setting_current_values_skips_writes(self):
        player, other_player = uuid4(), uuid4()
        flags = Flags(hide_armor=True, hide_elytra=True)
        settings = self.open_settings()
        settings.set(player, flags)
        settings._connection.execute("PRAGMA query_only = ON")

        settings.set(player, flags)
        settings.set(other_player, Flags())

        self.assertEqual(settings.get(player), flags)
        self.assertEqual(settings.get(other_player), Flags())

    def test_failed_commit_keeps_previous_flags(self):
        player = uuid4()
        previous = Flags(hide_armor=True)
        updated = Flags(hide_elytra=True)
        settings = self.open_settings()
        settings.set(player, previous)

        def deny_commit(action, detail, _arg, _database, _source):
            if action == sqlite3.SQLITE_TRANSACTION and detail == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        settings._connection.set_authorizer(deny_commit)
        with self.assertRaises(sqlite3.DatabaseError):
            settings.set(player, updated)

        self.assertEqual(settings.get(player), previous)
        reopened = self.open_settings()
        self.assertEqual(reopened.get(player), previous)
        reopened.close()

        settings._connection.set_authorizer(None)
        settings.set(player, updated)
        self.assertEqual(settings.get(player), updated)
        settings.close()
        self.assertEqual(self.open_settings().get(player), updated)
