# WTA301 / TP-Link dynaform 对接说明

最后验证：2026-12-16，固件 `2.0.2 Build 241204 Rel.63521`，硬件 `WTA301 1.1`，管理地址 `http://192.168.5.1`（域名 `router.ctc`）。

对应实现：`app/adapters/tplink_dynaform.py`，密码混淆常量与算法在 `app/adapters/_tp_security.py`。

## 1. 登录

无登录前 Cookie/nonce 依赖，密码需要先做原厂前端的 `securityEncode` 混淆，**不能直接提交明文**（明文会得到 `-40401 EUNAUTH`）。

```
POST /
Content-Type: application/json; charset=UTF-8

{"method":"do","login":{"username":"admin","password":"<securityEncode 输出>"}}
```

- 前端 `$.orgAuthPwd(pwd) = $.securityEncode(AUTH_KEY, pwd, AUTH_DICT)`；
- 算法：逐位取 `key` 与密码字符码异或，对字典长度取模取字符；每轮两个操作数先重置为 `187`，较短一侧保持 `187`；输出长度为 `max(len(key), len(pwd))`；
- `AUTH_KEY` / `AUTH_DICT` 是原厂公开 JS 中的固定查表常量，已提取到 `_tp_security.py`，不含任何用户密码；
- 请求 JSON 的字符串值按原厂 `JSON.stringify` replacer 再做一次 `encodeURIComponent`（字母数字与常见符号形态不变，适配器已统一处理）。

成功响应：

```json
{"error_code": 0, "stok": "<URL 编码的会话令牌>"}
```

前端会 `decodeURIComponent(stok)` 后存入 `sessionStorage`。适配器在后续请求 URL 中再次 `encodeURIComponent`。

## 2. 只读数据接口 `/ds`

```
POST /stok=<encodeURIComponent(stok)>/ds
Content-Type: application/json; charset=UTF-8

{"method":"get", "<section>": {"name": ...} 或 {"table": ...}}
```

顶层 `error_code=0` 表示成功。建议按下面分组查询；不同 section 的 `name` 组合有校验，随意合并可能返回 `-40101`。

| 模块 | 请求体（除 `method:"get"`） |
| --- | --- |
| 设备/系统/网络 | `device_info:{name:"info"}`、`system:{name:["sys","sys_mode"]}`、`network:{name:["iface_mac","lan","wan_status"]}` |
| 在线终端 | `hosts_info:{table:"online_host"}`（另有 `table:"host_info"` 全量表） |
| Mesh | `mapd:{name:["role_selection"]}`、`custom_mapd:{name:["pair_cfg"]}`、`hyfi:{table:"connected_ext"}` |
| Wi-Fi 总开关 | `custom_wireless:{name:["wifi_switch"]}` |
| 2.4G 射频 | `wireless:{name:"wlan_host_2g"}` |
| 5G 射频 | `wireless:{name:"wlan_host_5g"}` |

注意：`wifi_switch` 不能和 `wlan_host_2g/5g` 放进同一个 `wireless.name` 数组，否则 `-40101`；三个无线请求应分开。

### 列表层级

终端与 Mesh 节点不是平铺数组，每项是单键包裹对象：

```text
online_host:    [ {"host_info_N": { ...终端字段... }} ]
connected_ext:  [ {"connected_ext_N": { ...节点字段... }} ]
```

### 字段语义与坑

- `hostname`、Wi-Fi `ssid` 为 URL 编码字符串，需要 `unquote`；
- MAC 为横杠格式（`XX-XX-...`），适配器统一转成冒号大写；
- `wifi_mode=="1"` 且 `type=="1"` 多为无线终端，`"0"` 多为有线；
- 终端表没有 RSSI、协商速率字段；`up_speed/down_speed` 的单位未最终确认，适配器仅以 `*_raw` 保留，不标注为 Mbps；
- Mesh 回传字段 `uplink_type` 的确切枚举含义未最终确认，`link_rate` 由 `rate`（bps）换算；
- 无线配置中包含明文 `key`（Wi-Fi 密码），适配器**刻意不映射该字段**，不进入 API、快照、事件、审计与日志。

## 3. 错误码与锁定保护

来自原厂 `language/cn/error.js`：

| 码 | 常量 | 含义/处理 |
| --- | --- | --- |
| `0` | `ENONE` | 成功 |
| `-40101` | `ESYSTEM` 等 | 参数/组合错误（如错误合并无线查询） |
| `-40401` | `EUNAUTH` | 未授权：密码编码错误、凭据错误或会话无效 |
| `-40402` | `ECODEUNAUTH` | 验证码类未授权 |
| `-40403` | `ESESSIONTIMEOUT` | 会话超时 |
| `-40404` | `ESYSLOCKED` | 临时锁定 |
| `-40408` | `ESYSLOCKEDFOREVER` | 长期/永久锁定，通常需重启或运营商解除 |
| `-40412` | `ESYSLOCKEDONEMINUTE` | 锁定约一分钟 |
| `-40413` | `ESYSONEUSER` | 单管理员在线限制 |

会话失效（HTTP 401/302、登录页 HTML 或鉴权错误码）时，适配器最多自动重新登录一次。对锁定类错误采用进程内退避，避免按轮询反复提交；**不要做默认密码爆破，也不要在密码错误后立即高频重试**。

## 4. 尚未实现的写操作

重启、Wi-Fi 修改、Mesh 配对、配置导出等写接口的表单编码、CSRF/确认参数尚未抓包确认。适配器对这些操作明确抛出 `UnsupportedAction`，不会凭读接口结构臆造写请求。

## 5. 网络位置限制

WAN 侧可能位于上一级路由子网（示例：WAN `192.168.10.x`、网关 `192.168.10.1`），管理面 `192.168.5.1` 只在路由器 LAN/WLAN 内侧可达。因此：

- 与 WTA301 同一 WLAN/LAN 的本机可直接采集；
- 位于上级子网的 fnOS NAS 默认无法直达 `192.168.5.1`，FPK 安装到 NAS 前需要打通路由（NAS 接到 WTA301 内侧、或配置静态路由/中继 AP 统一二层），否则只能部署在同网段主机。

## 6. 凭据与隐私

- 管理密码只通过 `RM_PASSWORD_<设备ID>` 环境变量注入，不写入 `config.json`；
- 登录 `stok` 仅保存在适配器进程内存，不回传前端、不写入快照/日志；
- Wi-Fi `key`、管理密码、会话令牌均不进入 `data/*.jsonl` 与 `data/state-*.json`；
- 仅监听 `127.0.0.1`（fnOS 包内通过 `RM_HOST=0.0.0.0` 供本机反代/iframe），不要直接暴露到公网。
