import sys
import unittest
from pathlib import Path
from sqlite3 import OperationalError
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from uuid import uuid4

from endstone import Player
from endstone.command import Command, CommandSender
from endstone.event import (
    EventPriority,
    PacketSendEvent,
    PlayerJoinEvent,
    PlayerQuitEvent,
)

from endstone_armorhide.appearance import Appearance
from endstone_armorhide.plugin import ArmorHidePlugin
from endstone_armorhide.settings import Flags, Settings


class PluginHarness(ArmorHidePlugin):
    # The native loader supplies these properties on a running server.
    server = None
    logger = None
    name = "armorhide"
    data_folder = None
    plugin_loader = None
    is_enabled = True


class PluginTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder) / "settings.sqlite3"
        self.player = self.make_player()
        self.other = self.make_player()
        self.command = Command("armorhide")
        self.events = {}
        self.plugin = PluginHarness()
        self.plugin.data_folder = folder
        self.plugin.logger = Mock(spec=["error", "warning"])
        self.plugin.server = SimpleNamespace(
            online_players=[self.player, self.other],
            protocol_version=2225,
            plugin_manager=SimpleNamespace(register_event=self.register_event),
        )
        self.addCleanup(self.plugin.on_disable)
        self.appearance = Mock(spec=["outgoing", "refresh", "forget", "restore", "joined"])
        self.appearance_ctor = Mock(return_value=self.appearance)
        self.enterContext(
            patch.dict(
                sys.modules,
                {
                    "endstone_armorhide.appearance": SimpleNamespace(Appearance=self.appearance_ctor),
                },
            )
        )

    def make_player(self):
        player = Mock(spec=Player)
        player.unique_id = uuid4()
        player.has_permission.return_value = True
        return player

    def register_event(self, name, callback, priority, owner, ignore_cancelled):
        self.assertNotIn(name, self.events)
        self.assertIs(owner, self.plugin)
        self.events[name] = (callback, priority, ignore_cancelled)

    def registered_event(self, event_type):
        return self.events[getattr(event_type, "NAME", event_type.__name__)]

    def run_command(self, *args, sender=None):
        player = self.player if sender is None else sender
        return self.plugin.on_command(player, self.command, list(args))

    def saved(self):
        store = Settings(self.path)
        try:
            return store.get(self.player.unique_id), store.get(self.other.unique_id)
        finally:
            store.close()

    def test_status_and_independent_private_preferences(self):
        self.plugin.on_enable()
        for args in ([], ["status"]):
            with self.subTest(args=args):
                self.player.send_message.reset_mock()
                self.assertTrue(self.run_command(*args))
                status, usage = [entry.args[0] for entry in self.player.send_message.call_args_list]
                self.assertIn("盔甲 显示，鞘翅 显示", status)
                self.assertIn("/armorhide", usage)
        self.appearance.refresh.assert_not_called()

        self.assertTrue(self.run_command("armor on"))  # Bedrock's message overload passes one string.
        self.assertEqual(self.saved(), (Flags(hide_armor=True), Flags()))
        self.assertTrue(self.run_command("elytra"))
        self.assertEqual(self.saved(), (Flags(hide_armor=True, hide_elytra=True), Flags()))
        self.assertTrue(self.run_command("armor", "off"))
        self.assertTrue(self.run_command("armor", "off"))
        self.assertEqual(self.saved(), (Flags(hide_elytra=True), Flags()))
        self.assertEqual(self.appearance.refresh.call_args_list, [call(self.player)] * 4)
        self.other.send_message.assert_not_called()

    def test_rejects_bad_arguments_console_and_denied_players(self):
        self.plugin.on_enable()
        for args in (["armor", "maybe"], ["elytra on extra"], ["status armor"], ["other", "on"]):
            with self.subTest(args=args):
                self.assertFalse(self.run_command(*args))
                self.assertIn("/armorhide", self.player.send_message.call_args.args[0])

        console = Mock(spec=CommandSender)
        self.assertFalse(self.run_command("armor on", sender=console))
        console.send_message.assert_called_once()
        self.other.has_permission.return_value = False
        self.assertFalse(self.run_command("armor on", sender=self.other))
        self.other.has_permission.assert_called_once_with("armorhide.use")
        self.other.send_message.assert_called_once()
        self.assertIs(ArmorHidePlugin.permissions["armorhide.use"]["default"], True)
        self.assertEqual(self.saved(), (Flags(), Flags()))
        self.appearance.refresh.assert_not_called()

    def test_unknown_protocol_enables_real_appearance_and_saves_preferences(self):
        self.plugin.server.protocol_version = 3000
        self.plugin.server.get_player = {self.player.unique_id: self.player, self.other.unique_id: self.other}.get
        self.appearance_ctor.side_effect = Appearance
        self.plugin.on_enable()

        self.assertEqual(len(self.events), 3)
        self.assertTrue(self.run_command("armor on"))
        self.assertTrue(self.run_command("status"))
        self.assertIn("/armorhide", self.player.send_message.call_args.args[0])
        self.assertEqual(self.saved(), (Flags(hide_armor=True), Flags()))

    def test_lifecycle_registers_one_observer_and_restores_before_store_close(self):
        self.plugin.on_enable()
        self.assertEqual(len(self.events), 3)
        self.assertEqual(self.appearance.joined.call_args_list, [call(self.player), call(self.other)])

        packet_callback, priority, ignore_cancelled = self.registered_event(PacketSendEvent)
        self.assertEqual((priority, ignore_cancelled), (EventPriority.HIGHEST, True))
        packet_event = Mock(spec=PacketSendEvent)
        packet_callback(packet_event)
        self.appearance.outgoing.assert_called_once_with(packet_event)

        joined = self.make_player()
        self.registered_event(PlayerJoinEvent)[0](SimpleNamespace(player=joined))
        self.appearance.joined.assert_called_with(joined)
        self.registered_event(PlayerQuitEvent)[0](SimpleNamespace(player=joined))
        self.appearance.forget.assert_called_once_with(joined)

        store = self.appearance_ctor.call_args.args[0]
        self.appearance.outgoing.reset_mock()
        with patch.object(store, "close", wraps=store.close) as close:

            def restore():
                close.assert_not_called()
                packet_callback(packet_event)

            self.appearance.restore.side_effect = restore
            self.plugin.on_disable()
            close.assert_called_once()
        self.appearance.restore.assert_called_once()
        self.appearance.outgoing.assert_not_called()

    def test_write_failure_leaves_preferences_and_appearance_untouched(self):
        self.plugin.on_enable()
        store = self.appearance_ctor.call_args.args[0]
        with patch.object(store, "set", side_effect=OperationalError("write failed")):
            self.assertFalse(self.run_command("armor on"))
        self.assertEqual(self.saved(), (Flags(), Flags()))
        self.appearance.refresh.assert_not_called()
        self.assertIn("保存失败", self.player.send_message.call_args.args[0])

    def test_unreadable_store_refuses_changes_without_registering_observers(self):
        self.path.write_bytes(b"not a SQLite database")
        self.plugin.on_enable()

        self.assertFalse(self.run_command("armor on"))
        self.assertIn("无法读取", self.player.send_message.call_args.args[0])
        self.assertEqual(self.path.read_bytes(), b"not a SQLite database")
        self.assertEqual(self.events, {})
        self.appearance_ctor.assert_not_called()

    def test_refresh_failure_reports_saved_preference_and_same_command_retries(self):
        self.plugin.on_enable()
        self.appearance.refresh.side_effect = RuntimeError("send failed")

        self.assertFalse(self.run_command("elytra on"))
        self.assertEqual(self.saved(), (Flags(hide_elytra=True), Flags()))
        self.assertIn("设置已保存，外观刷新失败", self.player.send_message.call_args.args[0])

        store = self.appearance_ctor.call_args.args[0]
        self.appearance.refresh.side_effect = None
        with patch.object(store, "set", wraps=store.set) as save:
            self.assertTrue(self.run_command("elytra on"))
            save.assert_not_called()
        self.assertEqual(self.appearance.refresh.call_args_list, [call(self.player)] * 2)

    def test_partial_initialization_closes_store_and_refuses_changes(self):
        store = Mock(spec=Settings)
        self.appearance_ctor.side_effect = ImportError("missing codec")
        with patch("endstone_armorhide.plugin.Settings", return_value=store) as open_store:
            self.plugin.on_enable()
        open_store.assert_called_once_with(self.path)
        store.close.assert_called_once()
        self.assertFalse(self.run_command("armor on"))
        self.assertIn("初始化失败", self.player.send_message.call_args.args[0])
        self.assertEqual(self.events, {})
        store.set.assert_not_called()
        self.plugin.on_disable()
        store.close.assert_called_once()
