from bedrock_protocol import DecodeError, ItemRegistryPacket, MobArmorEquipmentPacket, v2225

from .settings import Flags


# A protocol 2225 air descriptor writes each field, all with a zero value.
_EMPTY_DESCRIPTOR = bytes(8)


def _read_varuint(payload: bytes, offset: int, bits: int, field: str) -> tuple[int, int]:
    value = 0
    for shift in range(0, bits, 7):
        if offset == len(payload):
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


def project_armor(payload: bytes, flags: Flags, elytra_id: int | None) -> bytes:
    """Clear hidden slots, raising DecodeError for malformed payloads when hiding is enabled."""
    if not (flags.hide_armor or flags.hide_elytra):
        return payload

    packet = v2225.decode(MobArmorEquipmentPacket, payload)
    hide_torso = flags.hide_armor and flags.hide_elytra
    if elytra_id is not None:
        hide_torso = flags.hide_elytra if packet.torso.id == elytra_id else flags.hide_armor

    slots = (
        (packet.head, flags.hide_armor),
        (packet.torso, hide_torso),
        (packet.legs, flags.hide_armor),
        (packet.feet, flags.hide_armor),
    )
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


def registry_elytra_id(payload: bytes) -> int | None:
    """Look up minecraft:elytra in the registry, raising DecodeError for malformed payloads."""
    packet = v2225.decode(ItemRegistryPacket, payload)
    return next((item.id for item in packet.items if item.name == "minecraft:elytra"), None)
