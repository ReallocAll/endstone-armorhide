"""Repeat the Armor Hide comparison in the local Bedrock lab.

After Armor Demo joins, place it near the observer and equip it from the lab
console. The bot and the observer can both remain regular players.

    replaceitem entity "Armor Demo" slot.armor.head 0 minecraft:diamond_helmet
    replaceitem entity "Armor Demo" slot.armor.chest 0 minecraft:diamond_chestplate
    replaceitem entity "Armor Demo" slot.armor.legs 0 minecraft:diamond_leggings
    replaceitem entity "Armor Demo" slot.armor.feet 0 minecraft:diamond_boots
    replaceitem entity "Armor Demo" slot.hotbar 0 minecraft:elytra

Type armor demo in regular in-game chat to start or repeat the comparison.
"""

import asyncio
import re

from endpilot import Bot, TextPacketType

ADDRESS = "http://127.0.0.1:24647"
NAME = "Armor Demo"
TRIGGER = "armor demo"
STAGE_SECONDS = 4
CHEST_SLOT = 1
CHESTPLATE = "minecraft:diamond_chestplate"
ELYTRA = "minecraft:elytra"
BASELINE = ("minecraft:diamond_helmet", CHESTPLATE, "minecraft:diamond_leggings", "minecraft:diamond_boots")


async def set_hidden(bot: Bot, piece: str, hidden: bool) -> None:
    state = "on" if hidden else "off"
    command = f"/armorhide {piece} {state}"
    visibility = "隐藏" if hidden else "显示"
    either = "(?:隐藏|显示)"
    armor = visibility if piece == "armor" else either
    elytra = visibility if piece == "elytra" else either
    feedback = re.compile(f"(?:已保存。|设置未变。)装备外观设置　盔甲 {armor}，鞘翅 {elytra}。")
    received = asyncio.get_running_loop().create_future()

    def on_text(entry):
        if not received.done() and feedback.fullmatch(entry.message):
            received.set_result(None)

    unsubscribe = bot.subscribe_text(on_text, kind=TextPacketType.RAW)
    try:
        await bot.send_command(command)
        await asyncio.wait_for(received, timeout=6)
    except TimeoutError as error:
        raise RuntimeError(f"The plugin did not confirm {command}.") from error
    finally:
        unsubscribe()


def equipped(bot: Bot) -> tuple[str | None, ...]:
    registry = bot.item_registry
    if registry is None:
        raise RuntimeError("The item registry has not arrived.")
    slots = bot.armor_slots
    return tuple(registry.name_for_id(int(slots[slot].id)) if slot in slots else None for slot in range(4))


async def equip_chest(bot: Bot, item: str) -> None:
    if equipped(bot)[CHEST_SLOT] == item:
        return

    registry = bot.item_registry
    if registry is None:
        raise RuntimeError("The item registry has not arrived.")
    item_id = registry.id_for_name(item)
    source = next((slot for slot, stack in bot.inventory_slots.items() if int(stack.id) == item_id), None)
    if source is None:
        raise RuntimeError(f"Give {NAME} {item} before starting the demo.")

    await bot.open_inventory_screen()
    try:
        result = await bot.equip_armor(source, CHEST_SLOT)
        if result.result.name != "SUCCESS" or equipped(bot)[CHEST_SLOT] != item:
            raise RuntimeError(f"The server did not confirm equipping {item}.")
    finally:
        await bot.close_container()


async def stage(bot: Bot, description: str) -> None:
    print(description, flush=True)
    await bot.send_chat(description)
    await asyncio.sleep(STAGE_SECONDS)


async def demonstrate(bot: Bot) -> None:
    await set_hidden(bot, "armor", False)
    await set_hidden(bot, "elytra", False)
    await equip_chest(bot, CHESTPLATE)
    if equipped(bot) != BASELINE:
        raise RuntimeError(f"Equip {NAME} with a full diamond set before starting the demo.")

    await stage(bot, "Diamond armor visible.")
    await set_hidden(bot, "armor", True)
    await stage(bot, "Diamond armor hidden.")
    await set_hidden(bot, "armor", False)
    await stage(bot, "Diamond armor visible again.")

    await equip_chest(bot, ELYTRA)
    await stage(bot, "Elytra visible. View from behind.")
    await set_hidden(bot, "elytra", True)
    await stage(bot, "Elytra hidden. The other armor stays visible.")
    await set_hidden(bot, "elytra", False)
    await stage(bot, "Elytra visible again.")
    await equip_chest(bot, CHESTPLATE)
    await bot.send_chat(f"Demo complete. Type {TRIGGER} to repeat.")


async def handle_triggers(bot: Bot, trigger: asyncio.Event) -> None:
    while True:
        await trigger.wait()
        try:
            await demonstrate(bot)
        except (RuntimeError, TimeoutError) as error:
            print(f"Demo stopped. {error}", flush=True)
            await bot.send_chat("Demo stopped. Check the lab console before retrying.")
        finally:
            trigger.clear()


async def main() -> None:
    bot = Bot(NAME, protocol=2225)
    try:
        await bot.join_nethernet(ADDRESS)
        trigger = asyncio.Event()

        def on_chat(entry):
            if entry.kind == "chat" and entry.message == TRIGGER:
                trigger.set()

        unsubscribe = bot.subscribe_chat(on_chat)
        runner = asyncio.create_task(handle_triggers(bot, trigger))
        session_end = asyncio.create_task(bot.wait_for_session_end(timeout=None))
        try:
            print(f"Joined {ADDRESS} as {NAME}. Equip the bot, then type {TRIGGER} in chat.", flush=True)
            completed, _ = await asyncio.wait((runner, session_end), return_when=asyncio.FIRST_COMPLETED)
            for task in completed:
                task.result()
        finally:
            unsubscribe()
            runner.cancel()
            session_end.cancel()
            await asyncio.gather(runner, session_end, return_exceptions=True)
    finally:
        await bot.close()


if __name__ == "__main__":
    asyncio.run(main())
