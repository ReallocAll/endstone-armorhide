from types import ModuleType
from typing import Any

import bedrock_protocol
from bedrock_protocol import DecodeError, EncodeError, MobArmorEquipmentPacket, SerializedNetworkItemStackDescriptor

from .settings import Flags


# The fixed-width descriptor layout writes all the air fields as zero.
_EMPTY_DESCRIPTOR = bytes(8)
_SLOTS = ("head", "torso", "legs", "feet")
_ELYTRA_NAME = "minecraft:elytra"


class ArmorWire:
    """Bind packet IDs and payload types from the server's codec revision."""

    def __init__(self, protocol: int) -> None:
        revisions = {
            int(name[1:]): codec
            for name, codec in vars(bedrock_protocol).items()
            if name.startswith("v") and name[1:].isdigit() and isinstance(codec, ModuleType)
        }
        codec = revisions.get(protocol)
        self.fallback = codec is None
        if codec is None:
            preceding = max((number for number in revisions if number < protocol), default=None)
            following = min((number for number in revisions if number > protocol), default=None)
            if preceding is None or following is None:
                bounds = sorted(revisions, key=lambda number: abs(number - protocol))[:2]
            else:
                bounds = (preceding, following)
            self._codecs = tuple(revisions[number] for number in bounds)
            codec = self._codecs[0]
        else:
            self._codecs = (codec,)

        ids = {packet.__name__: packet_id for packet_id, packet in codec.packets.items()}
        self.armor_id = ids.get("MobArmorEquipmentPacket")
        self.add_player_id = ids.get("AddPlayerPacket")
        self.remove_actor_id = ids.get("RemoveActorPacket")
        self.change_dimension_id = ids.get("ChangeDimensionPacket")
        # Before ItemRegistryPacket, StartGame carried the item registry.
        self.registry_id = ids.get("ItemRegistryPacket")
        if self.registry_id is None:
            start_game_id = ids.get("StartGamePacket")
            if hasattr(codec.packets.get(start_game_id), "items"):
                self.registry_id = start_game_id

        self.observed = {
            self.armor_id,
            self.add_player_id,
            self.remove_actor_id,
            self.change_dimension_id,
            self.registry_id,
        } - {None}
        self._preserve_spans = not self.fallback and codec.packets.get(self.armor_id) is MobArmorEquipmentPacket

    def decode(self, packet_id: int, payload: bytes) -> Any:
        return self._decode_candidates(packet_id, payload)[0][1]

    def registry_elytra_id(self, packet_id: int, payload: bytes) -> int | None:
        return _elytra_id(self.decode(packet_id, payload))

    def _decode_candidates(self, packet_id: int, payload: bytes) -> list[tuple[ModuleType, Any]]:
        packet_type = self._codecs[0].packets[packet_id]
        candidates = []
        for codec in self._codecs:
            if codec.packets.get(packet_id) is not packet_type:
                raise _layout_mismatch()
            packet = codec.decode(packet_type, payload)
            if self.fallback and not _round_trips(codec, packet, payload):
                raise _layout_mismatch()
            candidates.append((codec, packet))
        if len(candidates) == 2:
            first, second = (self._meaning(packet_id, packet) for _, packet in candidates)
            if first != second:
                raise _layout_mismatch()
        return candidates

    def _meaning(self, packet_id: int, packet: Any) -> object:
        if packet_id == self.armor_id:
            return packet.runtime_id, tuple(getattr(packet, slot).id for slot in (*_SLOTS, "body"))
        if packet_id == self.add_player_id:
            return packet.uuid, packet.runtime_id, packet.abilities_data.target_player
        if packet_id == self.remove_actor_id:
            return packet.entity_id
        if packet_id == self.registry_id:
            if not hasattr(packet, "items"):
                raise _layout_mismatch()
            return _elytra_id(packet)
        return None

    def project_armor(self, payload: bytes, flags: Flags, elytra_id: int | None) -> bytes:
        """Clear hidden slots when the equipment layout is understood."""
        if not (flags.hide_armor or flags.hide_elytra) or self.armor_id is None:
            return payload

        projections = [
            self._project_candidate(codec, packet, payload, flags, elytra_id)
            for codec, packet in self._decode_candidates(self.armor_id, payload)
        ]
        if len(projections) == 2 and projections[0] != projections[1]:
            raise _layout_mismatch()
        return projections[0]

    def _project_candidate(
        self, codec: ModuleType, packet: Any, payload: bytes, flags: Flags, elytra_id: int | None
    ) -> bytes:
        if elytra_id is None:
            hide_torso = flags.hide_armor and flags.hide_elytra
        else:
            hide_torso = flags.hide_elytra if packet.torso.id == elytra_id else flags.hide_armor

        hide_slots = (flags.hide_armor, hide_torso, flags.hide_armor, flags.hide_armor)
        slots = tuple((getattr(packet, slot), hide) for slot, hide in zip(_SLOTS, hide_slots))
        if self._preserve_spans:
            return _replace_descriptors(payload, slots)

        hidden = [(slot, item) for slot, (item, hide) in zip(_SLOTS, slots) if hide and item.id != 0]
        if not hidden or (not self.fallback and not _round_trips(codec, packet, payload)):
            return payload
        for slot, item in hidden:
            setattr(packet, slot, type(item)())
        try:
            return codec.encode(packet)
        except EncodeError as exc:
            if self.fallback:
                raise _layout_mismatch() from exc
            return payload


def _elytra_id(packet: Any) -> int | None:
    return next((item.id for item in packet.items if item.name == _ELYTRA_NAME), None)


def _round_trips(codec: ModuleType, packet: object, payload: bytes) -> bool:
    try:
        return codec.encode(packet) == payload
    except EncodeError:
        return False


def _layout_mismatch() -> DecodeError:
    return DecodeError("Payload has no unambiguous fallback codec layout", "layout mismatch", (), 0)


def _read_varuint(payload: bytes, offset: int, bits: int, field: str) -> tuple[int, int]:
    value = 0
    for shift in range(0, bits, 7):
        if offset >= len(payload):
            raise DecodeError(f"Truncated {field}", "truncated", (field,), offset)
        byte = payload[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80 and value < 1 << bits:
            return value, offset
    raise DecodeError(f"Out-of-range {field}", "out of range", (field,), offset)


def actor_runtime_id(payload: bytes) -> int:
    """Read the leading armor packet field, raising DecodeError on truncation or overflow."""
    value, _ = _read_varuint(payload, 0, 64, "runtime_id")
    return value


def _descriptor_end(payload: bytes, offset: int, has_stack_id: bool) -> int:
    # The typed decoder has already validated the descriptor. Walk the wire
    # fields so even non-minimal encodings in visible slots stay byte-for-byte.
    offset += 4  # int16 item ID and uint16 stack size
    _, offset = _read_varuint(payload, offset, 32, "aux_value")
    offset += 1  # optional stack ID presence
    if has_stack_id:
        _, offset = _read_varuint(payload, offset, 32, "net_id_variant")
    _, offset = _read_varuint(payload, offset, 32, "block_runtime_id")
    length, offset = _read_varuint(payload, offset, 32, "user_data_buffer")
    return offset + length


def _replace_descriptors(
    payload: bytes, slots: tuple[tuple[SerializedNetworkItemStackDescriptor, bool], ...]
) -> bytes:
    _, offset = _read_varuint(payload, 0, 64, "runtime_id")
    pieces: list[bytes] = []
    preserved_start = 0
    for item, hide in slots:
        end = _descriptor_end(payload, offset, item.net_id_variant is not None)
        if hide and item.id != 0:
            pieces.extend((payload[preserved_start:offset], _EMPTY_DESCRIPTOR))
            preserved_start = end
        offset = end

    if not pieces:
        return payload
    pieces.append(payload[preserved_start:])
    return b"".join(pieces)
