import sys
import unittest

import bedrock_protocol as bp
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch
from uuid import uuid4

from bedrock_protocol import (
    ChangeDimensionPacket,
    ItemData,
    ItemRegistryPacket,
    ItemStackNetId,
    MobArmorEquipmentPacket,
    PassengerOfBlockArguments,
    RemoveActorPacket,
    SerializedAbilitiesData,
    SerializedNetworkItemStackDescriptor,
    SetTimePacket,
    v2225,
)
AddPlayerPacket = v2225.packets[12]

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
        self.inventory = SimpleNamespace(chestplate=SimpleNamespace(type=SimpleNamespace(id="minecraft:diamond_chestplate")))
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
        self.outgoing(None, ItemRegistryPacket(items=[ItemData(id=574, name="minecraft:elytra")]))

    def enable(self, online=(), protocol=2225):
        server = SimpleNamespace(online_players=online, get_player=self.players.get, protocol_version=protocol)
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
        self.owner.inventory.chestplate.type.id = "minecraft:elytra"
        self.preferences[self.owner.unique_id] = Flags(hide_elytra=True)
        self.assertEqual(self.appearance.refresh(self.owner), 0)

        viewer_original = self.armor(chest=item(574, b"viewer upstream elytra data"))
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

    def test_hot_enable_classifies_the_wire_torso_for_each_viewer(self):
        for protocol in (2225, 2259, 3000):
            with self.subTest(protocol=protocol):
                self.appearance = self.enable([self.owner, self.viewer, self.witness], protocol)
                self.preferences[self.owner.unique_id] = Flags(hide_elytra=True)
                self.owner.inventory.chestplate.type.id = "minecraft:elytra"
                elytra = self.armor(chest=ELYTRA)
                plate = self.armor(chest=item(711, b"viewer-specific armor"))

                expected = self.armor(chest=item()) if protocol == 2225 else elytra
                self.assertEqual(self.armor_update(self.viewer, elytra), expected)
                self.assertEqual(self.armor_update(self.witness, plate), plate)
                self.appearance.restore()
                self.assertEqual(self.viewer.sent, [elytra] if protocol == 2225 else [])
                self.assertEqual(self.witness.sent, [])
                self.viewer.sent.clear()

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

    def test_revision_codecs_handle_equipment_registry_and_actor_lifetimes(self):
        versions = {int(name[1:]): codec for name, codec in vars(bp).items()
                    if name.startswith("v") and name[1:].isdigit()}
        cases = [(version, versions[version]) for version in (712, 776, 1001, 2168, 2193, 2225, 2259)
                 if version in versions]
        cases += [(protocol, versions[max(v for v in versions if v <= protocol)])
                  for protocol in (2226, 3000)]
        for protocol, codec in cases:
            with self.subTest(protocol=protocol):
                self.appearance = self.enable(protocol=protocol)
                self.viewer.sent.clear()

                def outgoing(recipient, packet):
                    return self.outgoing_raw(recipient, packet.ID, codec.encode(packet))

                types = {packet.__name__: packet for packet in codec.packets.values()}
                if "ItemRegistryPacket" in types:
                    registry = types["ItemRegistryPacket"](items=[ItemData(name="minecraft:elytra", id=437)])
                else:
                    start_type = types["StartGamePacket"]
                    # Different releases expose the historical entry class in
                    # different owner modules. Construct the actual packet fixture.
                    candidates = [getattr(module, "StartGameItemEntry", None)
                                  for module in (sys.modules[start_type.__module__], bp, *versions.values())]
                    for entry_type in dict.fromkeys(candidates):
                        if entry_type is None:
                            continue
                        try:
                            registry = start_type(items=[entry_type(name="minecraft:elytra", id=437)])
                        except TypeError:
                            continue
                        break
                    else:
                        self.fail("No compatible StartGame registry entry type in the installed library")
                outgoing(None, registry)

                extra = {}
                if getattr(bp, "v2259", None) is codec:
                    extra["passenger_of_block_data"] = PassengerOfBlockArguments(block_type=151)
                spawn_type = codec.packets[12]
                abilities_type = type(spawn_type().abilities_data)
                spawn = spawn_type(
                    uuid=self.owner.unique_id,
                    runtime_id=self.owner.runtime_id,
                    abilities_data=abilities_type(target_player=self.owner.id),
                    **extra,
                )
                outgoing(self.viewer, spawn)

                armor_type = codec.packets[32]
                descriptor = type(armor_type().head)
                if hasattr(descriptor(), "net_id"):
                    net_id = {"net_id": ItemStackNetId(raw_id=9)}
                elif codec.VERSION == 1001:
                    net_id = {"net_id_variant": ItemStackNetId(raw_id=9)}
                else:
                    net_id = {"net_id_variant": 9}
                head = descriptor(id=-91, stack_size=1, user_data_buffer=b"head", **net_id)
                legs = descriptor(id=351, stack_size=1, user_data_buffer=b"legs")
                feet = descriptor(id=352, stack_size=1, user_data_buffer=b"feet")
                body = descriptor(id=353, stack_size=1, user_data_buffer=b"body")
                air = descriptor()
                for chest_id, is_elytra in ((437, True), (574, False)):
                    chest = descriptor(id=chest_id, stack_size=1, user_data_buffer=b"chest", **net_id)
                    original = armor_type(
                        runtime_id=self.owner.runtime_id, head=head, torso=chest, legs=legs, feet=feet, body=body
                    )
                    for hide_armor, hide_elytra in ((False, False), (True, False), (False, True), (True, True)):
                        self.preferences[self.owner.unique_id] = Flags(hide_armor, hide_elytra)
                        hide_chest = hide_elytra if is_elytra else hide_armor
                        expected = armor_type(
                            runtime_id=self.owner.runtime_id,
                            head=air if hide_armor else head,
                            torso=air if hide_chest else chest,
                            legs=air if hide_armor else legs,
                            feet=air if hide_armor else feet,
                            body=body,
                        )
                        self.assertEqual(outgoing(self.viewer, original), codec.encode(expected))

                self.preferences[self.owner.unique_id] = Flags()
                self.assertEqual(self.appearance.refresh(self.owner), 1)
                self.assertEqual(self.viewer.sent, [codec.encode(original)])

                self.preferences[self.owner.unique_id] = Flags(True, True)
                outgoing(self.viewer, RemoveActorPacket(entity_id=self.owner.id))
                self.assertEqual(outgoing(self.viewer, original), codec.encode(original))
                outgoing(self.viewer, spawn)
                self.assertNotEqual(outgoing(self.viewer, original), codec.encode(original))
                outgoing(self.viewer, ChangeDimensionPacket(dimension_id=1, loading_screen_id=7))
                self.assertEqual(outgoing(self.viewer, original), codec.encode(original))
                self.assertEqual(self.appearance.refresh(self.owner), 0)

    def test_rejected_fallback_equipment_retires_only_the_affected_baseline(self):
        original = self.armor()
        end = next(index for index, byte in enumerate(original) if byte < 128)
        noncanonical = original[:end] + bytes((original[end] | 128, 0)) + original[end + 1:]
        rejected_payloads = [noncanonical]
        legacy = getattr(bp, "v712", None)
        if legacy is not None:
            armor_type = legacy.packets[32]
            head = type(armor_type().head)(id=123, stack_size=1)
            rejected_payloads.append(legacy.encode(armor_type(runtime_id=self.owner.runtime_id, head=head)))
        for rejected in rejected_payloads:
            with self.subTest(rejected=rejected.hex()):
                self.appearance = self.enable([self.owner, self.viewer, self.witness], 3000)
                self.preferences[self.owner.unique_id] = Flags(True, True)
                for recipient in (self.viewer, self.witness):
                    self.assertNotEqual(self.armor_update(recipient, original), original)

                self.assertEqual(self.armor_update(self.viewer, rejected), rejected)
                self.preferences[self.owner.unique_id] = Flags(hide_armor=True)
                self.assertEqual(self.appearance.refresh(self.owner), 1)
                self.assertEqual(self.viewer.sent, [])
                self.appearance.restore()
                self.assertEqual(self.viewer.sent, [])
                self.assertEqual(self.witness.sent[-1], original)
                self.witness.sent.clear()

    def test_rejected_synthetic_equipment_keeps_the_original_for_retry(self):
        self.appearance = self.enable([self.owner, self.viewer], 3000)
        original = self.armor()
        self.armor_update(self.viewer, original)

        def break_replay(event):
            event.payload = event.payload[:-1]

        self.viewer.on_send = break_replay
        self.preferences[self.owner.unique_id] = Flags(True, True)
        with self.assertRaises(ExceptionGroup):
            self.appearance.refresh(self.owner)
        self.assertEqual(self.viewer.sent, [original[:-1]])
        self.viewer.on_send = None
        self.assertEqual(self.appearance.refresh(self.owner), 1)
        self.assertNotEqual(self.viewer.sent[-1], original)
        self.appearance.restore()
        self.assertEqual(self.viewer.sent[-1], original)

    def test_unreadable_lifecycle_packets_retire_existing_baselines(self):
        for packet_id in (ChangeDimensionPacket.ID, RemoveActorPacket.ID, AddPlayerPacket.ID):
            with self.subTest(packet_id=packet_id):
                self.appearance = self.enable([self.owner, self.viewer], 3000)
                self.preferences[self.owner.unique_id] = Flags(True, True)
                original = self.armor()
                self.assertNotEqual(self.armor_update(self.viewer, original), original)

                rejected = b"\x80"
                self.assertEqual(self.outgoing_raw(self.viewer, packet_id, rejected), rejected)
                self.assertEqual(self.armor_update(self.viewer, original), original)
                self.appearance.restore()
                self.assertEqual(self.viewer.sent, [])
