import unittest
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch
from uuid import uuid4

from bedrock_protocol import (
    ChangeDimensionPacket,
    ItemData,
    ItemRegistryPacket,
    MobArmorEquipmentPacket,
    RemoveActorPacket,
    SerializedAbilitiesData,
    SerializedNetworkItemStackDescriptor,
    SetTimePacket,
    v2225,
)
from bedrock_protocol.v2225 import AddPlayerPacket

from endstone_armorhide.appearance import Appearance
from endstone_armorhide.settings import Flags


def item(item_id=0, data=b""):
    return SerializedNetworkItemStackDescriptor(id=item_id, stack_size=int(bool(item_id)), user_data_buffer=data)


HEAD = item(350, b"helmet with upstream NBT")
CHEST = item(351, b"chestplate with upstream NBT")
ELYTRA = item(574, b"elytra with upstream NBT")
LEGS = item(352)
FEET = item(353)
BODY = item(200, b"cosmetic body slot")


class Player:
    def __init__(self, runtime_id, player_id=None):
        self.unique_id = player_id or uuid4()
        self.id = -runtime_id - 1000
        self.runtime_id = runtime_id
        self.is_valid = True
        self.sent = []
        self.on_send = None

    def send_packet(self, packet_id, payload):
        event = SimpleNamespace(packet_id=packet_id, player=self, payload=payload)
        if self.on_send is not None and self.on_send(event) is False:
            return
        self.appearance.outgoing(event)
        self.sent.append(event.payload)


class AppearanceTest(unittest.TestCase):
    def setUp(self):
        self.owner = Player(0x5462)
        self.viewer = Player(0x678C)
        self.witness = Player(0x7323)
        self.players = {player.unique_id: player for player in (self.owner, self.viewer, self.witness)}
        self.preferences = {}
        self.settings = SimpleNamespace(get=lambda player_id: self.preferences.get(player_id, Flags()))
        self.appearance = self.enable()

    def enable(self, online=()):
        server = SimpleNamespace(online_players=online, get_player=self.players.get)
        appearance = Appearance(self.settings, server)
        for player in self.players.values():
            player.appearance = appearance
        for player in online:
            appearance.joined(player)
        return appearance

    def armor(self, actor=None, *, head=HEAD, chest=CHEST, legs=LEGS, feet=FEET, body=BODY):
        actor = actor or self.owner
        return v2225.encode(
            MobArmorEquipmentPacket(
                runtime_id=actor.runtime_id,
                head=head,
                torso=chest,
                legs=legs,
                feet=feet,
                body=body,
            )
        )

    def outgoing_raw(self, recipient, packet_id, payload):
        event = SimpleNamespace(packet_id=packet_id, player=recipient, payload=payload)
        self.appearance.outgoing(event)
        return event.payload

    def outgoing(self, recipient, packet):
        return self.outgoing_raw(recipient, packet.ID, v2225.encode(packet))

    def armor_update(self, recipient, payload):
        return self.outgoing_raw(recipient, MobArmorEquipmentPacket.ID, payload)

    def spawn(self, recipient, actor=None):
        actor = actor or self.owner
        packet = AddPlayerPacket(
            uuid=actor.unique_id,
            runtime_id=actor.runtime_id,
            name="Wearer",
            abilities_data=SerializedAbilitiesData(target_player=actor.id),
        )
        self.assertEqual(self.outgoing(recipient, packet), v2225.encode(packet))

    def test_skips_unrelated_packets_self_mobs_and_recipients_without_tracking(self):
        self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
        self.spawn(self.viewer)
        self.spawn(self.owner)
        original = self.armor()
        unrelated = Mock(packet_id=SetTimePacket.ID)
        type(unrelated).payload = PropertyMock(side_effect=AssertionError("read unrelated packet body"))
        type(unrelated).player = PropertyMock(side_effect=AssertionError("read unrelated packet recipient"))
        self.appearance.outgoing(unrelated)

        self.assertEqual(self.armor_update(self.owner, original), original)
        self.assertEqual(self.armor_update(self.witness, original), original)
        self.assertEqual(self.armor_update(None, original), original)
        mob = self.armor(Player(0x824C))
        self.assertEqual(self.armor_update(self.viewer, mob), mob)
        self.assertEqual(self.appearance.refresh(self.owner), 0)

    def test_spawn_before_join_tracks_saved_preferences_and_refresh_restores_exact_bytes(self):
        self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
        self.spawn(self.viewer)
        original = self.armor(chest=ELYTRA)
        hidden = self.armor(head=item(), chest=ELYTRA, legs=item(), feet=item())

        self.assertEqual(self.armor_update(self.viewer, original), hidden)
        self.appearance.joined(self.owner)
        self.appearance.joined(self.viewer)
        self.preferences[self.owner.unique_id] = Flags(hide_elytra=True)
        self.assertEqual(self.appearance.refresh(self.owner), 1)
        self.assertEqual(self.viewer.sent, [self.armor(chest=item())])
        self.assertEqual(self.appearance.refresh(self.owner), 0)

        self.preferences[self.owner.unique_id] = Flags()
        self.assertEqual(self.appearance.refresh(self.owner), 1)
        self.assertEqual(self.viewer.sent[-1], original)
        self.assertEqual(self.owner.sent, [])

    def test_hot_enable_waits_for_actual_armor_and_preserves_each_recipients_latest_bytes(self):
        self.appearance = self.enable([self.owner, self.viewer, self.witness])
        self.preferences[self.owner.unique_id] = Flags(hide_elytra=True)
        self.assertEqual(self.appearance.refresh(self.owner), 0)

        viewer_original = self.armor(chest=ELYTRA)
        other_chest = item(574, b"other upstream elytra data")
        other_body = item(201, b"other upstream cosmetic body slot")
        witness_original = self.armor(chest=other_chest, body=other_body)
        self.assertEqual(self.armor_update(self.viewer, viewer_original), self.armor(chest=item()))
        self.assertEqual(self.armor_update(self.witness, witness_original), self.armor(chest=item(), body=other_body))
        latest = self.armor(chest=item(574, b"new damage NBT"))
        self.assertEqual(self.armor_update(self.viewer, latest), self.armor(chest=item()))

        self.appearance.restore()
        self.assertEqual(self.viewer.sent, [latest])
        self.assertEqual(self.witness.sent, [witness_original])
        self.assertEqual(self.owner.sent, [])
        self.assertEqual(self.armor_update(self.viewer, viewer_original), viewer_original)
        self.appearance.restore()
        self.assertEqual(self.viewer.sent, [latest])

    def test_registry_before_login_updates_existing_projection_and_missing_entry_is_unknown(self):
        self.spawn(self.viewer)
        self.preferences[self.owner.unique_id] = Flags(hide_elytra=True)
        original = self.armor(chest=item(123, b"changed registry elytra"))
        self.assertEqual(self.armor_update(self.viewer, original), original)
        self.outgoing(None, ItemRegistryPacket(items=[ItemData(id=123, name="minecraft:elytra")]))
        self.assertEqual(self.viewer.sent, [self.armor(chest=item())])

        self.outgoing_raw(None, ItemRegistryPacket.ID, b"\x80")
        self.assertEqual(self.appearance.refresh(self.owner), 0)
        self.outgoing(None, ItemRegistryPacket(items=[ItemData(id=123, name="minecraft:stone")]))
        self.assertEqual(self.viewer.sent[-1], original)
        self.appearance.restore()
        self.assertEqual(len(self.viewer.sent), 2)

    def test_remove_uses_unique_entity_id_and_only_fresh_spawn_reopens_tracking(self):
        self.appearance = self.enable([self.owner, self.viewer])
        self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
        original = self.armor()
        hidden = self.armor(head=item(), chest=item(), legs=item(), feet=item())
        # Removal can arrive before the first post-enable armor observation.
        self.outgoing(self.viewer, RemoveActorPacket(entity_id=self.owner.id))
        self.assertEqual(self.armor_update(self.viewer, original), original)
        self.spawn(self.viewer)
        self.assertEqual(self.armor_update(self.viewer, original), hidden)

        self.outgoing(self.viewer, RemoveActorPacket(entity_id=self.owner.runtime_id))
        self.assertEqual(self.armor_update(self.viewer, original), hidden)
        self.outgoing(self.viewer, RemoveActorPacket(entity_id=self.owner.id))
        self.assertEqual(self.armor_update(self.viewer, original), original)
        self.assertEqual(self.appearance.refresh(self.owner), 0)
        self.appearance.restore()
        self.assertEqual(self.viewer.sent, [])

    def test_dimension_and_quit_clear_only_affected_tracking_lifetimes(self):
        self.appearance = self.enable([self.owner, self.viewer, self.witness])
        self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
        original = self.armor()
        hidden = self.armor(head=item(), chest=item(), legs=item(), feet=item())
        self.assertEqual(self.armor_update(self.viewer, original), hidden)
        self.assertEqual(self.armor_update(self.witness, original), hidden)
        self.outgoing(self.viewer, ChangeDimensionPacket())
        self.assertEqual(self.armor_update(self.viewer, original), original)

        self.appearance.forget(self.witness)
        replacement = Player(self.witness.runtime_id + 100, self.witness.unique_id)
        replacement.appearance = self.appearance
        self.players[replacement.unique_id] = replacement
        self.appearance.joined(replacement)
        self.assertEqual(self.armor_update(replacement, original), original)
        self.spawn(replacement)
        self.assertEqual(self.armor_update(replacement, original), hidden)
        self.appearance.forget(self.owner)
        self.assertEqual(self.armor_update(replacement, original), original)
        self.appearance.restore()
        self.assertEqual(self.viewer.sent + self.witness.sent + replacement.sent, [])

    def test_exact_upstream_is_kept_during_reentrant_synthetic_modification(self):
        self.spawn(self.viewer)
        self.spawn(self.witness)
        viewer_original = self.armor()
        witness_original = self.armor(head=item(500, b"witness helmet"))
        witness_later = self.armor(head=item(501, b"latest witness helmet"))
        self.armor_update(self.viewer, viewer_original)
        self.armor_update(self.witness, witness_original)

        def on_viewer_send(event):
            packet = v2225.decode(MobArmorEquipmentPacket, event.payload)
            packet.body = item(300, b"earlier synthetic packet listener")
            event.payload = v2225.encode(packet)
            self.armor_update(self.witness, witness_later)

        self.viewer.on_send = on_viewer_send
        self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
        self.appearance.refresh(self.owner)
        self.viewer.on_send = None
        self.appearance.restore()
        self.assertEqual(self.viewer.sent[-1], viewer_original)
        self.assertEqual(self.witness.sent[-1], witness_later)

    def test_synthetic_refresh_applies_visibility_after_earlier_listener_rewrites(self):
        self.spawn(self.viewer)
        original = self.armor()
        self.armor_update(self.viewer, original)
        helmet = item(350, b"listener helmet")
        elytra = item(574, b"listener elytra")
        body = item(300, b"listener body")

        def restore_cosmetics(event):
            packet = v2225.decode(MobArmorEquipmentPacket, event.payload)
            packet.head = helmet
            packet.torso = elytra
            packet.body = body
            event.payload = v2225.encode(packet)

        self.viewer.on_send = restore_cosmetics
        self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
        self.assertEqual(self.appearance.refresh(self.owner), 1)
        self.assertEqual(self.viewer.sent, [self.armor(head=item(), chest=elytra, legs=item(), feet=item(), body=body)])
        self.assertEqual(self.appearance.refresh(self.owner), 0)

        self.preferences[self.owner.unique_id] = Flags(hide_armor=True, hide_elytra=True)
        self.assertEqual(self.appearance.refresh(self.owner), 1)
        self.assertEqual(
            self.viewer.sent[-1], self.armor(head=item(), chest=item(), legs=item(), feet=item(), body=body)
        )
        self.assertEqual(self.appearance.refresh(self.owner), 0)

        self.preferences[self.owner.unique_id] = Flags()
        self.assertEqual(self.appearance.refresh(self.owner), 1)
        self.assertEqual(self.viewer.sent[-1], self.armor(head=helmet, chest=elytra, body=body))
        self.assertEqual(self.appearance.refresh(self.owner), 0)
        self.appearance.restore()
        self.assertEqual(len(self.viewer.sent), 3)

    def test_failed_send_leaves_pair_recoverable_and_refresh_completes_other_recipients(self):
        for recipient in (self.viewer, self.witness):
            self.spawn(recipient)
            self.armor_update(recipient, self.armor())

        self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
        hidden = self.armor(head=item(), chest=item(), legs=item(), feet=item())
        original = self.armor()
        with (
            patch.object(self.viewer, "send_packet", side_effect=RuntimeError("send failed")),
            self.assertRaises(ExceptionGroup),
        ):
            self.appearance.refresh(self.owner)
        self.assertEqual(self.witness.sent, [hidden])
        self.preferences[self.owner.unique_id] = Flags()
        self.viewer.on_send = lambda event: False
        with self.assertRaises(ExceptionGroup):
            self.appearance.refresh(self.owner)
        self.assertEqual(self.witness.sent, [hidden, original])
        self.viewer.on_send = None
        self.appearance.restore()
        self.assertEqual(self.viewer.sent, [original])
        self.assertEqual(self.witness.sent, [hidden, original])

    def test_restore_stops_projection_when_one_recipient_send_fails(self):
        self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
        original = self.armor()
        for recipient in (self.viewer, self.witness):
            self.spawn(recipient)
            self.armor_update(recipient, original)

        with (
            patch.object(self.viewer, "send_packet", side_effect=RuntimeError("send failed")),
            self.assertRaises(ExceptionGroup),
        ):
            self.appearance.restore()
        self.assertEqual(self.witness.sent, [original])
        self.assertEqual(self.armor_update(self.viewer, original), original)
        self.assertEqual(self.appearance.refresh(self.owner), 0)

        self.appearance.restore()
        self.assertEqual(self.viewer.sent, [original])
        self.assertEqual(self.witness.sent, [original])

    def test_malformed_updates_never_replace_recoverable_armor(self):
        self.spawn(self.viewer)
        self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
        original = self.armor()
        self.armor_update(self.viewer, original)
        malformed = original[:-1]
        self.assertEqual(self.armor_update(self.viewer, malformed), malformed)
        self.appearance.restore()
        self.assertEqual(self.viewer.sent, [original])
