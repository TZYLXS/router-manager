# Router Manager（运营商路由器本地管理器）

面向电信/移动/联通定制路由器的本地 Web 管理面板。当前适配 TP-Link 电信系 dynaform 固件（实测机型 WTA301，`192.168.5.1`，固件 `2.0.2`），提供：

- 总览：WAN、联网状态、运行时长、终端/Mesh 规模；
- 终端列表：主机名、IP/MAC、有线或 Wi-Fi 接入、Mesh 标记；
- EasyMesh / e-Link / 易展节点与回传速率、挂载终端数；
- Wi-Fi 状态（SSID、频段、加密、信道；不展示/落盘无线密码）；
- 后台定时巡检、终端上下线、WAN 断开、Mesh 节点离线事件；
- 写操作审计（参数脱敏）与状态备份框架；
- 设备免登录指纹探测与真实账号登录采集。

> **0.2.1 起可直接在面板“审计 / 备份 / 接入”页填写并保存路由器账号密码；0.2.0 起 `tplink_dynaform` 适配器已支持真实登录与只读采集**（WAN/终端/Mesh/Wi-Fi）。
> 未配置管理密码时可继续使用 `mock` 适配器演示；重启、改 Wi-Fi、Mesh 配对等**写操作尚未逆向，会被明确拒绝**，不会下发臆造请求。协议细节见 [`docs/wta301-protocol.md`](docs/wta301-protocol.md)。

## 启动

要求 Python 3.10+，无第三方运行时依赖。

```powershell
cd router-manager
.\start.ps1
```

或双击 `start.cmd`。默认只监听 `http://127.0.0.1:8890`，不暴露到局域网。

首次启动会从 `config.example.json` 生成配置（新版数据目录为 `data/config.json`，并自动迁移旧的根目录 `config.json`）。修改设备地址、巡检间隔后重启即可。

按端口停止后台服务：

```powershell
Get-NetTCPConnection -LocalPort 8890 -State Listen |
  Select-Object -ExpandProperty OwningProcess -Unique |
  Stop-Process -Force
```

## 接入真实 WTA301

1. 打开面板“审计 / 备份 / 接入”页，确认设备地址与管理账号；未配置密码时设备处于演示数据模式（顶部徽标显示“仿真数据”）。
2. 输入管理账号与密码，点击“保存并测试连接”。保存有效凭据后会自动从演示适配器切换到 `tplink_dynaform`，随后登录并完成首次采集；也可用“切换到真实设备 / 使用演示数据”按钮手动切换。密码保存在应用数据目录 `credentials.json`（权限 `600`），接口不回显，也不写入日志、快照或审计。

   无人值守部署也可用环境变量注入（**不要写入 `config.json`**）：

```powershell
$env:RM_PASSWORD_WTA301_HOME = "管理密码"
.\start.ps1
```

3. 连接成功后点击“立即巡检”，或调用 `POST /api/poll`；也可先执行免登录指纹探测。

高级部署可直接在 `config.json` 显式设置 `"adapter": "tplink_dynaform"`；设置 `"adapter_manual": true` 后，界面手动选择的适配器不会被启动/保存凭据时的自动迁移覆盖。

密码环境变量名规则：`RM_PASSWORD_` + 设备 ID 中的非字母数字字符转 `_` 并大写（`wta301-home` → `RM_PASSWORD_WTA301_HOME`）。凭据优先级为：面板保存（`credentials.json`）> 环境变量 > `config.json` 兜底；在面板清除后回退到环境变量。

登录使用原厂 `securityEncode` 密码混淆与会话 `stok`，无需浏览器。遇到锁定类错误码会按错误类型退避，避免频繁重试触发更严锁定；在面板保存新密码后会自动清除退避并立即重试，无需重启服务。

### 网络位置

WTA301 的管理面 `192.168.5.1` 位于其 LAN/WLAN 内侧，而 WAN 可能处于上一级路由子网（示例网段 `192.168.10.x`）。与路由器同一 WLAN 的电脑可直接采集；上级子网中的 NAS/容器默认无法直达管理地址，需要把采集端接到路由器内侧，或打通静态路由/中继 AP 统一二层。详见 [`docs/nas-easymesh.md`](docs/nas-easymesh.md)。

### fnOS / FPK 部署

FPK 安装后可直接在 fnOS 桌面打开应用，到“审计 / 备份 / 接入”页填写账号密码；无人值守时也可在应用数据目录 `device.env` 用 `RM_PASSWORD_*` 注入（包内提供 `device.env.example`，权限 `600`，0.2.1 启动脚本会自动 `export`）。服务监听 `0.0.0.0:8890` 供 fnOS 桌面 iframe 访问。NAS 与路由器网络未打通时，设备会显示离线/采集错误，不影响应用本身启动。

#### 运行身份与端口安全

- 自 1.0.0 安全修订起，包内 `config/privilege` 使用 `run-as=package`，常驻 Web/采集服务以 fnOS 专用包用户 `router-manager` 运行；安装/升级脚本仅在需要时以特权身份把 `TRIM_PKGVAR` 数据目录、`credentials.json`、`device.env` 的属主与 `600` 权限收敛给该用户，启动脚本在对外提供服务前完成降权，不以 root 常驻。
- `0.0.0.0:8890` 仅用于可信局域网内的 fnOS 桌面/浏览器访问，**请勿在路由器或防火墙上配置公网端口映射**。如需限制为本机访问，可在数据目录 `device.env` 设置 `RM_HOST=127.0.0.1`（此时跨机桌面 iframe 需经反向代理或 fnOS 统一网关访问）。后续版本计划接入 fnOS 统一网关（Unix Socket + NAS 登录态）以收敛独立端口暴露面。

## 数据与日志

- `data/config.json`：设备与巡检配置（不含界面保存的密码）；
- `data/credentials.json`：面板保存的账号密码（权限 `600`，不进入快照、事件、审计、日志与安装包）；
- `data/snapshots.jsonl`：每轮巡检快照；
- `data/events.jsonl`：告警与上下线事件；
- `data/audit.jsonl`：写操作审计；
- `data/state-*.json`：最新状态与终端基线；
- `data/backups/`：备份文件；
- `logs/`：运行日志与标准输出/错误重定向。

Wi-Fi 密钥与登录 `stok` 不写入数据文件；管理密码仅保存在独立的 `credentials.json`（或由环境变量注入），不进入 `config.json`、快照、事件、审计与日志，也不通过 API 回传。当前数据量小，使用 JSONL/JSON 存储；后续做长期指标查询时可在 `storage.py` 之上替换为数据库。

## 主要 API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查与版本 |
| GET | `/api/config` | 设备公开配置（`has_password`、`password_source`，不含密码） |
| GET | `/api/devices` | 设备与最近采集状态 |
| GET | `/api/state?device_id=` | 最新完整快照 |
| POST | `/api/poll` | 立即巡检，body `{"device_id":"..."}` |
| GET | `/api/events?limit=100` | 事件 |
| GET | `/api/audit?limit=100` | 审计 |
| GET | `/api/snapshots?limit=50` | 历史快照 |
| GET | `/api/backups` | 备份列表 |
| POST | `/api/actions` | 写操作，危险操作需 `"confirm": true` |
| POST | `/api/devices/<id>/probe` | 免登录指纹探测 |
| POST | `/api/devices/<id>/connect` | 测试登录（仅返回是否成功，不回传令牌） |
| POST | `/api/devices/<id>/credentials` | 保存账号密码（`{username,password}`，空密码表示不改）或清除（`{"clear":true}`） |

写操作示例：

```json
{
  "device_id": "wta301-home",
  "action": "reboot",
  "params": {},
  "confirm": true
}
```

`reboot`、`set_wifi`、`mesh_pair`、`backup` 等真实写接口尚未完成抓包适配，当前会返回“不支持/未实现”错误并记录审计，不会执行。

## 更新记录

- **1.0.0**：首个正式版本，包含明/暗主题切换（首次跟随系统、选择后本地记忆）、面板 favicon、顶栏标识与 fnOS 品牌图标；修复演示模式下保存账号后仍显示仿真数据的问题，保存凭据可自动切换到真实适配器并重新采集，接入页支持手动切换真实/演示模式；安全修订为以 fnOS 专用包用户（`run-as=package`）运行并收敛数据/凭据权限，不再以 root 常驻；此前 0.2.x 已具备 WTA301 真实登录采集与界面凭据管理。
- **0.2.1**：支持在面板填写、保存、清除路由器账号密码并一键测试连接；新增权限 `600` 的 `credentials.json` 与 `password_source` 状态，密码不回显、不入日志/审计/快照；保存后清除登录退避并热更新会话；修复 fnOS `cmd/main` 未导出 `device.env` 变量的问题。
- **0.2.0**：打通 WTA301 真实登录（`securityEncode`、`stok` 会话、失效单次重登）与 `/ds` 只读采集；映射 WAN、终端、Mesh 节点、Wi-Fi；敏感字段不落盘、不回传；登录错误码识别与锁定退避。
- **0.1.0**：首个 fnOS FPK 版本，总览/终端/Mesh/Wi-Fi/事件/审计面板、Mock 适配器与 dynaform 协议骨架、JSONL 存储与签名打包。

## 与 NAS / EasyMesh 组网的关系

NAS 不运行 EasyMesh，它是终端。要让上级子网中的飞牛 NAS 进入 WTA301 的 `192.168.5.0/24` Mesh 网络，应将上级路由改为 AP/有线中继模式并统一二层，或把 NAS 接到 WTA301 下游交换机；详见 [`docs/nas-easymesh.md`](docs/nas-easymesh.md)。
