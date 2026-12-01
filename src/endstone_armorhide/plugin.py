from dataclasses import replace
from pathlib import Path
from sqlite3 import Error as SQLiteError
from sys import implementation, version_info
from typing import TYPE_CHECKING, ClassVar

from endstone import Player
from endstone.command import Command, CommandSender
from endstone.event import (
    EventPriority,
    PacketSendEvent,
    PlayerJoinEvent,
    PlayerQuitEvent,
    event_handler,
)
from endstone.plugin import Plugin

from .settings import Flags, Settings

if TYPE_CHECKING:
    from .appearance import Appearance


_COMMAND = "armorhide"
_PERMISSION = "armorhide.use"
_PROTOCOL = 2225
_USAGE = "用法 /armorhide [status] 或 /armorhide armor|elytra [on|off]（on 隐藏，off 显示，省略则切换）"
_STORAGE_UNAVAILABLE = "装备外观设置无法读取。"
_APPEARANCE_UNAVAILABLE = "装备外观功能初始化失败。"
_DISABLED = "装备外观功能已停用。"


def _status(flags: Flags) -> str:
    armor = "隐藏" if flags.hide_armor else "显示"
    elytra = "隐藏" if flags.hide_elytra else "显示"
    return f"装备外观设置　盔甲 {armor}，鞘翅 {elytra}。"


class ArmorHidePlugin(Plugin):
    api_version = "0.11"
    description = "设置自己的盔甲和鞘翅外观"
    commands: ClassVar[dict[str, dict[str, str | list[str]]]] = {
        _COMMAND: {
            "description": description,
            "usages": [f"/{_COMMAND}", f"/{_COMMAND} <args: message>"],
            "permissions": [_PERMISSION],
        },
    }
    permissions: ClassVar[dict[str, dict[str, str | bool]]] = {
        _PERMISSION: {"description": "允许设置自己的装备外观", "default": True},
    }

    _settings: Settings | None = None
    _appearance: "Appearance | None" = None
    _unavailable = _DISABLED

    def on_enable(self) -> None:
        protocol = self.server.protocol_version
        if protocol != _PROTOCOL:
            self._unavailable = f"装备外观仅支持基岩版协议 {_PROTOCOL}，当前协议为 {protocol}。"
            self.logger.warning(f"ArmorHide requires Bedrock protocol {_PROTOCOL}; found {protocol}.")
            return

        if implementation.name != "cpython" or version_info < (3, 12):
            self._unavailable = "装备外观需要 CPython 3.12 或更高版本。"
            self.logger.warning("ArmorHide requires CPython 3.12 or newer.")
            return

        try:
            self._settings = Settings(Path(self.data_folder) / "settings.sqlite3")
        except (OSError, SQLiteError, ValueError) as exc:
            self._unavailable = _STORAGE_UNAVAILABLE
            self.logger.error(f"Could not open ArmorHide settings: {exc}")
            return

        try:
            from .appearance import Appearance

            self._appearance = Appearance(self._settings, self.server)
            self.register_events(self)
        except Exception as exc:  # noqa: BLE001
            self.logger.error(f"Could not initialize ArmorHide appearance: {exc}")
            self.on_disable()
            self._unavailable = _APPEARANCE_UNAVAILABLE
            return

        for player in self.server.online_players:
            self._join(player)

    def on_disable(self) -> None:
        # Disable packet rewrites before sending the original equipment back.
        appearance, self._appearance = self._appearance, None
        settings, self._settings = self._settings, None
        self._unavailable = _DISABLED

        if appearance is not None:
            try:
                appearance.restore()
            except Exception as exc:  # noqa: BLE001
                self.logger.error(f"Could not restore ArmorHide appearance: {exc}")

        if settings is not None:
            try:
                settings.close()
            except SQLiteError as exc:
                self.logger.error(f"Could not close ArmorHide settings: {exc}")

    def on_command(self, sender: CommandSender, command: Command, args: list[str]) -> bool:
        if command.name != _COMMAND:
            return False
        if not isinstance(sender, Player):
            sender.send_message("只有玩家可以设置装备外观。")
            return False
        if not sender.has_permission(_PERMISSION):
            sender.send_message("你没有权限设置装备外观。")
            return False

        match " ".join(args).split():
            case [] | ["status"]:
                category = None
            case [("armor" | "elytra") as category, *mode] if mode in ([], ["on"], ["off"]):
                pass
            case _:
                sender.send_message(_USAGE)
                return False

        if self._settings is None or self._appearance is None:
            sender.send_message(self._unavailable)
            if category is None:
                sender.send_message(_USAGE)
            return False

        player_id = sender.unique_id
        flags = self._settings.get(player_id)
        if category is None:
            sender.send_message(_status(flags))
            sender.send_message(_USAGE)
            return True

        field = f"hide_{category}"
        hidden = mode == ["on"] if mode else not getattr(flags, field)
        updated = replace(flags, **{field: hidden})
        changed = updated != flags
        if changed:
            try:
                self._settings.set(player_id, updated)
            except (OSError, SQLiteError) as exc:
                self.logger.error(f"Could not save ArmorHide settings for {player_id}: {exc}")
                sender.send_message("装备外观设置保存失败。")
                return False

        # Reapplying the same setting can retry a failed refresh without rewriting the store.
        try:
            self._appearance.refresh(sender)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning(f"Could not refresh ArmorHide appearance for {player_id}: {exc}")
            sender.send_message("设置已保存，外观刷新失败。" if changed else "装备外观刷新失败。")
            return False

        result = "已保存。" if changed else "设置未变。"
        sender.send_message(f"{result}{_status(updated)}")
        return True

    @event_handler(priority=EventPriority.HIGHEST, ignore_cancelled=True)
    def _on_packet_send(self, event: PacketSendEvent) -> None:
        if self._appearance is not None:
            self._appearance.outgoing(event)

    def _join(self, player: Player) -> None:
        if self._appearance is not None:
            try:
                self._appearance.joined(player)
            except Exception as exc:  # noqa: BLE001
                self.logger.warning(
                    f"Could not initialize ArmorHide appearance for {player.unique_id}: {exc}"
                )

    @event_handler
    def _on_player_join(self, event: PlayerJoinEvent) -> None:
        self._join(event.player)

    @event_handler
    def _on_player_quit(self, event: PlayerQuitEvent) -> None:
        if self._appearance is not None:
            self._appearance.forget(event.player)
