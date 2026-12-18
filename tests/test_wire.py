import unittest

import bedrock_protocol as bp

from bedrock_protocol import (
    DecodeError,
    ItemData,
    ItemRegistryPacket,
    MobArmorEquipmentPacket,
    SerializedNetworkItemStackDescriptor,
    v2225,
)

from endstone_armorhide.settings import Flags
from endstone_armorhide.wire import ArmorWire, actor_runtime_id


_ELYTRA_ID = 542
_CHESTPLATE_ID = 711
_WIRE = ArmorWire(2225)
project_armor = _WIRE.project_armor


def _item(item_id: int, stack_id: int | None) -> SerializedNetworkItemStackDescriptor:
    return SerializedNetworkItemStackDescriptor(
        id=item_id,
        stack_size=1,
        aux_value=275,
        net_id_variant=stack_id,
        block_runtime_id=42127,
        user_data_buffer=b"\xff\x00\x81opaque\x00" + item_id.to_bytes(2, "little", signed=True),
    )


def _armor(torso_id: int) -> MobArmorEquipmentPacket:
    return MobArmorEquipmentPacket(
        runtime_id=987654,
        head=_item(-109, 38),
        torso=_item(torso_id, -7),
        legs=_item(508, None),
        feet=_item(509, 0),
        body=_item(_ELYTRA_ID, -10),
    )


class WireTest(unittest.TestCase):
    def test_each_visibility_mode_preserves_visible_descriptors(self):
        cases = (
            (_CHESTPLATE_ID, Flags(), ()),
            (_CHESTPLATE_ID, Flags(hide_armor=True), ("head", "torso", "legs", "feet")),
            (_CHESTPLATE_ID, Flags(hide_elytra=True), ()),
            (_CHESTPLATE_ID, Flags(True, True), ("head", "torso", "legs", "feet")),
            (_ELYTRA_ID, Flags(), ()),
            (_ELYTRA_ID, Flags(hide_armor=True), ("head", "legs", "feet")),
            (_ELYTRA_ID, Flags(hide_elytra=True), ("torso",)),
            (_ELYTRA_ID, Flags(True, True), ("head", "torso", "legs", "feet")),
        )
        for torso, flags, hidden in cases:
            with self.subTest(torso=torso, flags=flags):
                packet = _armor(torso)
                original = v2225.encode(packet)
                self.assertEqual(actor_runtime_id(original), packet.runtime_id)
                actual = project_armor(original, flags, _ELYTRA_ID)
                for slot in hidden:
                    setattr(packet, slot, SerializedNetworkItemStackDescriptor())
                self.assertEqual(actual, v2225.encode(packet))
                if not hidden:
                    self.assertIs(actual, original)

    def test_unknown_elytra_id(self):
        for torso in (_ELYTRA_ID, _CHESTPLATE_ID):
            with self.subTest(torso=torso):
                packet = _armor(torso)
                original = v2225.encode(packet)
                self.assertIs(project_armor(original, Flags(hide_elytra=True), None), original)

                packet.head = packet.legs = packet.feet = SerializedNetworkItemStackDescriptor()
                self.assertEqual(project_armor(original, Flags(hide_armor=True), None), v2225.encode(packet))

                packet.torso = SerializedNetworkItemStackDescriptor()
                self.assertEqual(project_armor(original, Flags(True, True), None), v2225.encode(packet))

    def test_nonminimal_visible_fields_survive_projection(self):
        def nonminimal(packet):
            raw = v2225.encode(packet)
            # Overlong runtime ID plus the fifth descriptor's overlong aux value.
            return b"\x81\x00" + raw[1:-4] + b"\x80\x00" + raw[-3:]

        packet = MobArmorEquipmentPacket(
            runtime_id=1,
            head=_item(441, 12),
            body=SerializedNetworkItemStackDescriptor(id=71),
        )
        original = nonminimal(packet)
        self.assertEqual(v2225.decode(MobArmorEquipmentPacket, original).body.id, 71)
        packet.head = SerializedNetworkItemStackDescriptor()
        self.assertEqual(project_armor(original, Flags(hide_armor=True), None), nonminimal(packet))

    def test_empty_slots_are_a_no_op(self):
        original = v2225.encode(MobArmorEquipmentPacket(runtime_id=1, body=_item(543, None)))
        self.assertIs(project_armor(original, Flags(True, True), _ELYTRA_ID), original)

    def test_runtime_id_limits(self):
        maximum = (1 << 64) - 1
        self.assertEqual(actor_runtime_id(v2225.encode(MobArmorEquipmentPacket(runtime_id=maximum))), maximum)
        for payload in (b"", b"\x80", b"\x80" * 10, b"\xff" * 9 + b"\x02"):
            with self.subTest(payload=payload), self.assertRaises(DecodeError):
                actor_runtime_id(payload)

    def test_malformed_equipment_is_rejected_when_projecting(self):
        original = v2225.encode(_armor(_ELYTRA_ID))
        for payload in (b"\x01", original[:-1], original + b"\x00"):
            with self.subTest(payload=payload), self.assertRaises(DecodeError):
                project_armor(payload, Flags(hide_elytra=True), _ELYTRA_ID)
        self.assertIs(project_armor(b"", Flags(), _ELYTRA_ID), b"")

    @unittest.skipUnless(hasattr(bp, "v712"), "historical codec not shipped")
    def test_legacy_payload_without_an_exact_round_trip_is_forwarded_verbatim(self):
        v712 = bp.v712
        armor_type = v712.packets[32]
        head = type(armor_type().head)(id=123, stack_size=1)
        canonical = v712.encode(armor_type(runtime_id=1, head=head))
        original = b"\x81\x00" + canonical[1:]
        self.assertEqual(v712.decode(armor_type, original).head, head)
        self.assertIs(ArmorWire(712).project_armor(original, Flags(True, True), None), original)

    @unittest.skipUnless(hasattr(bp, "v975"), "historical codec not shipped")
    def test_unknown_revision_uses_nearest_lower_codec(self):
        v975 = bp.v975
        payload = bytes.fromhex("070500010000001d003e02010000000000000000000000000000000000000000000000000000000000")
        wire = ArmorWire(988)
        self.assertIs(wire._codec, v975)
        self.assertEqual(wire.decode(wire.armor_id, payload), v975.decode(v975.packets[32], payload))

    def test_future_revision_uses_latest_available_codec(self):
        import bedrock_protocol

        versions = [int(name[1:]) for name in vars(bedrock_protocol) if name.startswith("v") and name[1:].isdigit()]
        latest = max(versions)
        wire = ArmorWire(latest + 1)
        self.assertTrue(wire.fallback)
        self.assertIs(wire._codec, getattr(bedrock_protocol, f"v{latest}"))

    def test_registry_looks_up_exact_name(self):
        other = ItemData(name="example:elytra", id=99)
        elytra = ItemData(name="minecraft:elytra", id=_ELYTRA_ID)
        original = v2225.encode(ItemRegistryPacket(items=[other, elytra]))
        self.assertEqual(_WIRE.registry_elytra_id(ItemRegistryPacket.ID, original), _ELYTRA_ID)
        self.assertIsNone(
            _WIRE.registry_elytra_id(ItemRegistryPacket.ID, v2225.encode(ItemRegistryPacket(items=[other])))
        )
        with self.assertRaises(DecodeError):
            _WIRE.registry_elytra_id(ItemRegistryPacket.ID, original[:-1])
