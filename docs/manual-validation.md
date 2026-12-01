# Manual validation

Start an Endstone test server with the Bedrock Dedicated Server version you want to check and install the ArmorHide wheel. Record the Endstone and Bedrock Dedicated Server versions and the server's protocol number. Confirm startup succeeds and `plugins` lists ArmorHide. Join with a wearer and an observer using the standard Minecraft Bedrock client. Both can be regular players.

## Check equipment visibility

1. Have the wearer equip a full armor set. Stand nearby as the observer. Run `/armorhide armor off` and `/armorhide elytra off` as the wearer and confirm the full set is visible.
2. Run `/armorhide armor on` as the wearer. The observer should see all four armor pieces disappear. Run `/armorhide armor off` and check that they reappear.
3. Swap the chestplate for elytra and move the observer behind the wearer. Run `/armorhide elytra on` and then `/armorhide elytra off`. Check that the wings disappear and return while the other pieces stay visible.
4. Keep the elytra equipped. From both categories set to `off`, turn `armor` on, then `elytra` on, then `armor` off. The observer should see only the wings, then no equipment, then only the other armor. The wearer should see the equipped pieces in their inventory and in third person throughout.

## Check persistence and reload

1. Leave `armor` set to `on` and `elytra` set to `off`. Move the wearer out of the observer's tracking range and back. Only the elytra should be visible when the wearer reappears.
2. Restart the server and reconnect with the same players. Check `/armorhide status` as the wearer and confirm the observer still sees only the elytra.
3. With both players nearby, run `reload` in the server console. The observer should see the full equipped set as the old plugin instance shuts down. Have the wearer re-equip a piece or leave tracking range and return, then confirm the saved visibility settings take effect again. If the plugin has yet to identify elytra from the server's item registry, chest equipment stays visible when only one category is hidden. Equipment packets with ambiguous layouts pass through unchanged.

## Observed results

### v0.1.0 protocol 2193 packet checks

Endpilot clients connected over loopback NetherNet on Windows with Endstone 0.11.14 and Bedrock Dedicated Server 1.26.52.3 (protocol 2193). Packet checks confirmed all four armor and elytra hide and show transitions and independent visibility for another player. An earlier check on the same protocol confirmed that the wearer's inventory stayed intact.

### Earlier protocol 2225 checks

An earlier v0.1.0 wheel was tested on Windows with Endstone 0.11.16 and Bedrock Dedicated Server 1.26.65.1 (protocol 2225). Packet captures from two observers confirmed independent armor and elytra settings, persistence across reconnects and restart, tracking updates, and restoration on disable. A separate check in the standard Minecraft Bedrock client visually confirmed that both armor and elytra could be hidden and shown again.
