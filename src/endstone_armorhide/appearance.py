from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import UUID

from bedrock_protocol import (
    ChangeDimensionPacket,
    DecodeError,
    ItemRegistryPacket,
    MobArmorEquipmentPacket,
    RemoveActorPacket,
    v2225,
)
from bedrock_protocol.v2225 import AddPlayerPacket

from .settings import Flags
from .wire import actor_runtime_id, project_armor, registry_elytra_id

if TYPE_CHECKING:
    from endstone import Player, Server
    from endstone.event import PacketSendEvent

    from .settings import Settings


# Verified against the vanilla item registry on BDS 1.26.65.1 (protocol 2225).
_VANILLA_ELYTRA_ID = 574
_ARMOR_ID = MobArmorEquipmentPacket.ID
_OBSERVED_PACKETS = {
    _ARMOR_ID,
    AddPlayerPacket.ID,
    RemoveActorPacket.ID,
    ChangeDimensionPacket.ID,
    ItemRegistryPacket.ID,
}
_VISIBLE = Flags()


@dataclass(frozen=True, slots=True)
class _Identity:
    player_id: UUID
    entity_id: int
    runtime_id: int

    @classmethod
    def of(cls, player: Player) -> _Identity:
        return cls(player.unique_id, player.id, player.runtime_id)


@dataclass(slots=True)
class _Delivery:
    upstream: bytes
    projected: bytes


@dataclass(slots=True)
class _Armor:
    owner: _Identity
    original: bytes | None = None
    # None with an original means a failed send left the client state uncertain.
    delivery: _Delivery | None = None


@dataclass(slots=True)
class _View:
    recipient: _Identity
    armor: dict[int, _Armor] = field(default_factory=dict)
    blocked_initial_actors: set[int] | None = None


class Appearance:
    """Keep the upstream armor and this plugin's overlay for each client actor."""

    def __init__(self, settings: Settings, server: Server) -> None:
        self._settings = settings
        self._server = server
        self._active = True
        self._elytra_id: int | None = _VANILLA_ELYTRA_ID
        # Players already online on enable can receive armor before we see an
        # AddPlayer. A fresh connection always starts from its own AddPlayer packets.
        online = [_Identity.of(player) for player in server.online_players if player.is_valid]
        self._initial_actors = {actor.runtime_id: actor for actor in online}
        self._initial_entity_ids = {actor.entity_id for actor in online}
        self._views = {actor.player_id: _View(actor, blocked_initial_actors=set()) for actor in online}
        self._sending: dict[tuple[_Identity, int], _Delivery | None] = {}

    def joined(self, player: Player) -> None:
        if self._active and player.is_valid:
            self._view(_Identity.of(player))

    def forget(self, player: Player) -> None:
        player_id = player.unique_id
        self._views.pop(player_id, None)
        for runtime_id, actor in tuple(self._initial_actors.items()):
            if actor.player_id == player_id:
                del self._initial_actors[runtime_id]
                self._initial_entity_ids.discard(actor.entity_id)
        for view in self._views.values():
            for runtime_id, armor in tuple(view.armor.items()):
                if armor.owner.player_id == player_id:
                    del view.armor[runtime_id]

    def outgoing(self, event: PacketSendEvent) -> None:
        packet_id = event.packet_id
        if not self._active or packet_id not in _OBSERVED_PACKETS:
            return
        try:
            if packet_id == ItemRegistryPacket.ID:
                # The server can send its registry before associating the peer with a player.
                elytra_id = registry_elytra_id(event.payload)
                if elytra_id != self._elytra_id:
                    self._elytra_id = elytra_id
                    self._refresh_pairs()
                return

            recipient = event.player
            if recipient is None:
                return
            if packet_id == ChangeDimensionPacket.ID:
                if recipient.unique_id in self._views:
                    v2225.decode(ChangeDimensionPacket, event.payload)
                    self._views.pop(recipient.unique_id, None)
                return
            if not recipient.is_valid:
                return
            identity = _Identity.of(recipient)
            if packet_id == AddPlayerPacket.ID:
                self._add_player(identity, event.payload)
            elif packet_id == RemoveActorPacket.ID:
                view = self._views.get(identity.player_id)
                if view is not None and view.recipient == identity:
                    self._remove_actor(view, v2225.decode(RemoveActorPacket, event.payload).entity_id)
            else:
                self._observe_armor(identity, event)
        except DecodeError:
            return

    def refresh(self, player: Player) -> int:
        """Reproject cached armor for the player and return the number of sends."""
        if not self._active or not player.is_valid:
            return 0
        return self._refresh_pairs(_Identity.of(player))

    def restore(self) -> None:
        """Stop projecting and restore the latest upstream bytes to affected clients."""
        self._active = False
        self._refresh_pairs(restore=True)
        self._views.clear()
        self._initial_actors.clear()
        self._initial_entity_ids.clear()

    def _view(self, identity: _Identity) -> _View:
        view = self._views.get(identity.player_id)
        if view is None or view.recipient != identity:
            view = self._views[identity.player_id] = _View(identity)
        return view

    def _add_player(self, recipient: _Identity, payload: bytes) -> None:
        packet = v2225.decode(AddPlayerPacket, payload)
        if packet.uuid == recipient.player_id or packet.runtime_id == recipient.runtime_id:
            return
        # AddPlayer identifies the actor even before the wearer's PlayerJoinEvent.
        owner = _Identity(packet.uuid, packet.abilities_data.target_player, packet.runtime_id)
        view = self._view(recipient)
        self._remove_actor(view, owner.entity_id)
        for runtime_id, armor in tuple(view.armor.items()):
            if armor.owner.player_id == owner.player_id:
                del view.armor[runtime_id]
        view.armor[owner.runtime_id] = _Armor(owner)

    def _remove_actor(self, view: _View, entity_id: int) -> None:
        # The startup fallback must not reopen an actor's previous tracking lifetime.
        if view.blocked_initial_actors is not None and entity_id in self._initial_entity_ids:
            view.blocked_initial_actors.add(entity_id)
        for runtime_id, armor in view.armor.items():
            if armor.owner.entity_id == entity_id:
                del view.armor[runtime_id]
                break

    def _observe_armor(self, recipient: _Identity, event: PacketSendEvent) -> None:
        view = self._views.get(recipient.player_id)
        if view is None or view.recipient != recipient or (not view.armor and view.blocked_initial_actors is None):
            return
        upstream = event.payload
        runtime_id = actor_runtime_id(upstream)
        if runtime_id == recipient.runtime_id:
            return

        armor = view.armor.get(runtime_id)
        if armor is None:
            if view.blocked_initial_actors is None:
                return
            owner = self._initial_actors.get(runtime_id)
            if owner is None or owner.entity_id in view.blocked_initial_actors:
                return
            player = self._server.get_player(owner.player_id)
            if player is None or not player.is_valid or _Identity.of(player) != owner:
                return
            armor = _Armor(owner)
        flags = self._settings.get(armor.owner.player_id)
        if flags == _VISIBLE:
            v2225.decode(MobArmorEquipmentPacket, upstream)
        projected = project_armor(upstream, flags, self._elytra_id)
        if projected != upstream:
            event.payload = projected
        delivery = _Delivery(upstream, projected)
        key = recipient, runtime_id
        if key in self._sending:
            self._sending[key] = delivery
            return

        armor.original = upstream
        armor.delivery = delivery
        view.armor[runtime_id] = armor

    def _refresh_pairs(self, owner: _Identity | None = None, *, restore: bool = False) -> int:
        sent = 0
        failures: list[Exception] = []
        for view in tuple(self._views.values()):
            if owner is None:
                candidates = tuple(view.armor.values())
            else:
                armor = view.armor.get(owner.runtime_id)
                candidates = (armor,) if armor is not None and armor.owner == owner else ()
            recipient = None
            for armor in candidates:
                if self._views.get(view.recipient.player_id) is not view:
                    break
                original = armor.original
                if original is None or view.armor.get(armor.owner.runtime_id) is not armor:
                    continue
                flags = _VISIBLE if restore else self._settings.get(armor.owner.player_id)
                delivery = armor.delivery
                if (
                    delivery is not None
                    and project_armor(delivery.upstream, flags, self._elytra_id) == delivery.projected
                ):
                    continue
                if recipient is None:
                    recipient = self._server.get_player(view.recipient.player_id)
                    if recipient is None or not recipient.is_valid or _Identity.of(recipient) != view.recipient:
                        break
                try:
                    sent += self._send(recipient, view, armor, original)
                except Exception as exc:  # noqa: BLE001 - attempt every recipient before reporting errors.
                    failures.append(exc)
        if failures:
            raise ExceptionGroup("Could not send ArmorHide appearance", failures)
        return sent

    def _send(self, recipient: Player, view: _View, armor: _Armor, original: bytes) -> bool:
        key = view.recipient, armor.owner.runtime_id
        if key in self._sending:
            return False
        self._sending[key] = None
        # A send that raises might already have modified the recipient's view.
        previous, armor.delivery = armor.delivery, None
        try:
            # Earlier listeners see the saved upstream equipment. The outgoing
            # handler projects their result without replacing that saved packet.
            recipient.send_packet(_ARMOR_ID, original)
            delivery = self._sending[key]
            if self._active and delivery is None:
                armor.delivery = previous
                raise RuntimeError(f"Armor packet did not reach the outgoing handler for {view.recipient.player_id}")
        finally:
            del self._sending[key]
        armor.delivery = delivery if delivery is not None else _Delivery(original, original)
        return True
