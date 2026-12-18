# ArmorHide 使用指南

ArmorHide 允许玩家分别设置自己的盔甲和鞘翅在其他玩家画面中是否显示，默认两类装备都显示。装备仍留在身上，物品栏、护甲 HUD、自身第三人称外观、战斗和鞘翅飞行仍由原版管理。

## 安装

需要 Endstone 0.11，以及 x86-64 Windows 或 Linux 上的 CPython 3.12 或更新版本。ArmorHide 使用 `bedrock-protocol` 0.5.0 or newer 中为当前服务器选用的数据包格式。

1. 从[最新发布](https://github.com/ReallocAll/endstone-armorhide/releases/latest)下载 `endstone_armorhide-<版本>-py3-none-any.whl`。
2. 停止服务端，将下载的文件放入 `plugins/` 目录。更新时替换旧版 ArmorHide 安装包。
3. 启动服务端，在控制台运行 `plugins` 确认 ArmorHide 已加载。Endstone 会在启动时安装插件依赖，下载依赖可能需要联网。

本版在 Windows 上使用 Endstone 0.11.14 和 Bedrock Dedicated Server 1.26.52.3（协议 2193）验证了数据包行为。此前在 Windows 上使用 Endstone 0.11.16 和 Bedrock Dedicated Server 1.26.65.1（协议 2225）进行了运行验证。其他基岩版版本能否隐藏装备，取决于服务器发出的数据包是否与选用的格式兼容。[手动验证指南（英文）](manual-validation.md)

## 玩家命令

在游戏内输入命令。`armorhide.use` 权限默认授予普通玩家，每位玩家可以设置自己的装备外观。

| 命令 | 用途 |
| --- | --- |
| `/armorhide` 或 `/armorhide status` | 查看盔甲和鞘翅的当前显示设置。 |
| `/armorhide armor on` / `/armorhide armor off` | 隐藏或显示头、胸、腿、脚槽中的普通盔甲。 |
| `/armorhide elytra on` / `/armorhide elytra off` | 隐藏或显示胸槽中的鞘翅。 |
| `/armorhide armor` / `/armorhide elytra` | 切换对应类别的显示状态。 |

`on` 开启隐藏，`off` 恢复显示。例如，运行 `/armorhide armor on` 和 `/armorhide elytra off` 后，其他玩家仍能看到你装备的鞘翅。

## 设置保存与热加载

设置按玩家保存在插件数据目录的 SQLite 文件 `settings.sqlite3` 中，玩家重新登录或服务端重启后继续生效。

停用插件时，观察者会重新看到此前隐藏的装备。在玩家在线时启用或重载插件，已经能看到穿戴者的玩家要等到服务端发送新的装备数据才会看到隐藏效果。穿戴者可以取下装备再穿上，也可以走出观察者的追踪范围再返回。

无法确认格式的装备数据包会原样发送。热重载后，如果插件尚未从服务端的物品注册表识别出鞘翅，且玩家只隐藏了盔甲或鞘翅其中一类，胸槽装备会保持可见。
