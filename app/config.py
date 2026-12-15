from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser() if value else default


# fnOS 等只读安装目录可通过环境变量把可变数据/日志重定向到数据卷。
DATA_DIR = _env_path("RM_DATA_DIR", ROOT_DIR / "data")
LOG_DIR = _env_path("RM_LOG_DIR", ROOT_DIR / "logs")
BACKUP_DIR = DATA_DIR / "backups"
WEB_DIR = ROOT_DIR / "web"
CONFIG_PATH = _env_path("RM_CONFIG_PATH", DATA_DIR / "config.json")
CREDENTIALS_PATH = _env_path("RM_CREDENTIALS_PATH", DATA_DIR / "credentials.json")
EXAMPLE_CONFIG_PATH = ROOT_DIR / "config.example.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "host": "127.0.0.1",
    "port": 8890,
    "poll_interval_sec": 300,
    "weak_rssi_dbm": -75,
    "offline_after_missed_polls": 2,
    "devices": [],
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def password_env_name(device_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9]", "_", device_id).upper()
    return f"RM_PASSWORD_{safe}"


def load_credentials() -> dict[str, Any]:
    """读取界面保存的设备凭据。

    结构：{"version": 1, "devices": {"<id>": {"username": ..., "password": ...}}}。
    文件损坏时不覆盖原文件，仅按“无界面凭据”处理，避免误删用户数据。
    """
    try:
        raw = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": 1, "devices": {}}
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "devices": {}}
    if not isinstance(raw, dict) or not isinstance(raw.get("devices"), dict):
        return {"version": 1, "devices": {}}
    return raw


def save_credentials(data: dict[str, Any]) -> None:
    """原子写入凭据文件并尽量收紧权限（POSIX 下 600）。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "devices": data.get("devices", {})}
    tmp_path = CREDENTIALS_PATH.with_name(CREDENTIALS_PATH.name + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        # Windows 的 chmod 仅能切换只读位，ACL 需部署侧另行收紧；不阻断功能。
        pass
    os.replace(tmp_path, CREDENTIALS_PATH)
    try:
        os.chmod(CREDENTIALS_PATH, 0o600)
    except OSError:
        pass


def resolve_device_credentials(
    device: dict[str, Any],
    stored_devices: dict[str, Any] | None = None,
) -> tuple[str, str, str]:
    """合并界面凭据 / 环境变量 / config 兜底，返回 (username, password, source)。

    优先级：界面保存（ui）> 环境变量（env）> config.json 明文（config）> 无。
    环境变量适合无人值守部署；用户在界面显式保存后以界面值为准。
    """
    dev_id = str(device.get("id", ""))
    stored = {}
    if isinstance(stored_devices, dict):
        candidate = stored_devices.get(dev_id)
        if isinstance(candidate, dict):
            stored = candidate

    username = str(stored.get("username") or device.get("username") or "").strip()

    # load_config 会把注入后的运行时密码写回 device["password"]；清除界面
    # 凭据后需要回退到“磁盘 config.json 原始密码”，因此优先使用启动时快照。
    if "_file_password" in device:
        config_password = str(device.get("_file_password") or "")
    else:
        config_password = str(device.get("password", "") or "")
    password = config_password
    source = "config" if config_password else "none"

    env_password = os.environ.get(password_env_name(dev_id), "")
    if env_password:
        password = env_password
        source = "env"

    stored_password = str(stored.get("password", "") or "")
    if stored_password:
        password = stored_password
        source = "ui"

    return username, password, source


def load_config() -> dict[str, Any]:
    """读取 config.json；首次运行从示例复制。

    密码来源见 resolve_device_credentials：界面凭据文件、环境变量或 config 兜底。
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    if not CONFIG_PATH.exists():
        # 兼容早期把 config.json 放在代码根目录的本地运行方式。
        legacy_config = ROOT_DIR / "config.json"
        if legacy_config.exists() and legacy_config.resolve() != CONFIG_PATH.resolve():
            shutil.copyfile(legacy_config, CONFIG_PATH)
        else:
            shutil.copyfile(EXAMPLE_CONFIG_PATH, CONFIG_PATH)

    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raw = {}
    cfg = _deep_merge(DEFAULT_CONFIG, raw)

    if os.environ.get("RM_HOST"):
        cfg["host"] = os.environ["RM_HOST"].strip()
    if os.environ.get("RM_PORT"):
        try:
            cfg["port"] = int(os.environ["RM_PORT"])
        except ValueError:
            pass

    stored_devices = load_credentials().get("devices", {})

    for device in cfg.get("devices", []):
        # 记录磁盘 config.json 自带的密码（通常为空），避免运行时注入值污染回退逻辑。
        device["_file_password"] = str(device.get("password", "") or "")
        username, password, source = resolve_device_credentials(device, stored_devices)
        device["username"] = username
        device["password"] = password
        device["password_source"] = source
        device.setdefault("timeout_sec", 6)

    return cfg


def public_device_config(device: dict[str, Any]) -> dict[str, Any]:
    """返回可给前端的设备配置，去除密码等敏感字段。"""
    adapter_kind = str(device.get("adapter", "")).lower()
    is_mock = adapter_kind in MOCK_ADAPTER_KINDS
    return {
        "id": device.get("id"),
        "name": device.get("name"),
        "adapter": device.get("adapter"),
        "base_url": device.get("base_url"),
        "username": device.get("username"),
        "enabled": device.get("enabled", True),
        "note": device.get("note", ""),
        "has_password": bool(device.get("password")),
        # ui=界面保存；env=环境变量；config=配置文件兜底；none=未配置。
        "password_source": device.get("password_source", "none"),
        "password_env": password_env_name(str(device.get("id", ""))),
        # 用户是否在界面手动固定过适配器（手动选择后不做自动迁移）。
        "adapter_manual": bool(device.get("adapter_manual", False)),
        # 演示模式与是否支持真实登录；前端据此展示模式切换与凭据表单。
        "demo_mode": is_mock,
        "auth_supported": not is_mock,
    }


MOCK_ADAPTER_KINDS = {"mock", "simulate", "demo"}
REAL_ADAPTER_KINDS = {"tplink_dynaform"}
# 当前唯一的真实适配器实现；未来支持更多固件时再按厂商/型号推断。
DEFAULT_REAL_ADAPTER = "tplink_dynaform"
# 允许通过接口写回磁盘 config.json 的设备字段白名单（绝不含密码）。
DISK_DEVICE_WRITABLE_FIELDS = {"adapter", "adapter_manual", "real_adapter"}


def is_mock_adapter(kind: str | None) -> bool:
    return str(kind or "").strip().lower() in MOCK_ADAPTER_KINDS


def normalize_adapter_kind(kind: str | None) -> str | None:
    """把外部传入的适配器标识归一化为内部类型；非法值返回 None。"""
    value = str(kind or "").strip().lower()
    if value in MOCK_ADAPTER_KINDS:
        return "mock"
    if value in {"tplink", "tplink_dynaform", "tplink-ctc", "wta301"}:
        return "tplink_dynaform"
    return None


def infer_real_adapter(device: dict[str, Any]) -> str:
    hint = str(device.get("real_adapter") or "").strip().lower()
    if hint in REAL_ADAPTER_KINDS:
        return hint
    return DEFAULT_REAL_ADAPTER


def update_device_on_disk(device_id: str, fields: dict[str, Any]) -> bool:
    """只更新磁盘 config.json 中指定设备的非密白名单字段。

    直接基于磁盘 JSON 修改并原子替换，避免把运行时注入的 password、
    _file_password 等内存字段写回配置文件。
    """
    if not CONFIG_PATH.exists():
        return False
    allowed = {k: v for k, v in fields.items() if k in DISK_DEVICE_WRITABLE_FIELDS}
    if not allowed:
        return False
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    devices = raw.get("devices")
    if not isinstance(devices, list):
        return False

    found = False
    for dev in devices:
        if isinstance(dev, dict) and str(dev.get("id")) == str(device_id):
            dev.update(allowed)
            found = True
            break
    if not found:
        return False

    tmp_path = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    try:
        mode = CONFIG_PATH.stat().st_mode & 0o777
    except OSError:
        mode = 0o644
    tmp_path.write_text(
        json.dumps(raw, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    try:
        os.chmod(tmp_path, mode)
    except OSError:
        pass
    os.replace(tmp_path, CONFIG_PATH)
    return True
