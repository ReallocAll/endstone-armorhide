# ArmorHide

ArmorHide is an [Endstone](https://endstone.dev/) plugin for Minecraft Bedrock. Players can independently hide their own armor and elytra from other players. The wearer keeps their equipment, armor protection, and elytra flight.

## Installation

Requires Endstone 0.11 with Bedrock Dedicated Server 1.26.65.1 (protocol 2225) and CPython 3.12 or newer on Windows x64 or Linux x64. The release was tested with Endstone 0.11.16 on Windows.

1. Download `endstone_armorhide-<version>-py3-none-any.whl` from the [latest release](https://github.com/ReallocAll/endstone-armorhide/releases/latest).
2. Stop the server and place the wheel in `plugins/`. If you're updating, replace the old ArmorHide wheel.
3. Start the server and run `plugins` in the server console to check that ArmorHide loaded. Endstone may need internet access at startup to install `bedrock-protocol==0.5.1`.

## Quick start

Run `/armorhide armor on` in game to hide your armor from other players. Elytra visibility has its own setting. Both are visible by default, and your preferences carry over when you reconnect or the server restarts.

| Command | Action |
| --- | --- |
| `/armorhide` or `/armorhide status` | Check your armor and elytra settings. |
| `/armorhide armor [on\|off]` | Hide or show your helmet, chestplate, leggings, and boots. |
| `/armorhide elytra [on\|off]` | Hide or show elytra equipped in your chest slot. |

`on` hides, `off` shows, and leaving out `on` or `off` toggles the setting. Players have the `armorhide.use` permission by default.

## Documentation

- [简体中文使用指南](docs/usage.zh-CN.md)
- [Manual validation](docs/manual-validation.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

## License

Licensed under the [MIT License](LICENSE).
