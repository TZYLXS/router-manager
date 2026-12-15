from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class AdapterError(Exception):
    """设备交互通用错误。"""


class AuthError(AdapterError):
    """登录或会话失效。"""


class ProtocolPendingError(AdapterError):
    """真实设备协议尚未通过抓包/逆向补全。"""


class UnsupportedAction(AdapterError):
    """当前适配器或固件不支持该写操作。"""


class RouterAdapter(ABC):
    """所有运营商路由器适配器的统一接口。

    采集类方法返回普通 dict/list，方便 JSON 序列化；
    写操作应只在设备协议明确后实现，并由上层统一记录审计日志。
    """

    adapter_type = "base"
    vendor = "unknown"

    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.device_id = str(config.get("id", "device"))
        self.name = str(config.get("name", self.device_id))
        self.base_url = str(config.get("base_url", "")).rstrip("/")
        self.username = str(config.get("username", ""))
        self.password = str(config.get("password", ""))
        self.timeout = float(config.get("timeout_sec", 6))
        # 会话型适配器可使用这两个字段缓存登录态；基类提供统一清理入口。
        self._stok = ""
        self._logged_in = False

    def reset_session(self) -> None:
        """清除已登录会话与失败退避。

        用户在界面更新账号密码或主动要求重新登录时调用，避免复用旧会话、
        或被旧密码产生的进程内退避挡住。有额外冷却状态的子类应覆写本方法。
        """
        self._stok = ""
        self._logged_in = False

    def update_credentials(self, username: str | None = None,
                          password: str | None = None) -> None:
        """热更新账号密码并使旧会话失效。空用户名/密码表示不修改对应字段。"""
        if username is not None and str(username).strip():
            self.username = str(username).strip()
        if password:
            self.password = str(password)
        self.reset_session()

    @abstractmethod
    def probe(self) -> dict[str, Any]:
        """不登录的可达性与指纹探测。"""

    @abstractmethod
    def collect(self) -> dict[str, Any]:
        """一次采集面板所需的全部只读状态。

        返回结构：
        {
          "online": bool,
          "device": {...}, "wan": {...}, "wifi": [...],
          "clients": [...], "mesh": {"nodes": [...], "backhaul": ...}
        }
        """

    def reboot(self) -> dict[str, Any]:
        raise UnsupportedAction("当前适配器未实现重启操作")

    def set_wifi(self, params: dict[str, Any]) -> dict[str, Any]:
        raise UnsupportedAction("当前适配器未实现 Wi-Fi 修改")

    def mesh_pair(self, params: dict[str, Any]) -> dict[str, Any]:
        raise UnsupportedAction("当前适配器未实现 Mesh 配对")

    def backup_config(self) -> tuple[str, bytes, str]:
        """返回 (文件名, 文件内容, MIME)。"""
        raise UnsupportedAction("当前适配器未实现配置备份")

    def perform(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        params = params or {}
        if action == "reboot":
            return self.reboot()
        if action == "set_wifi":
            return self.set_wifi(params)
        if action == "mesh_pair":
            return self.mesh_pair(params)
        if action == "backup":
            filename, content, mime = self.backup_config()
            return {"backup_file": filename, "bytes": len(content), "mime": mime}
        raise UnsupportedAction(f"未知操作: {action}")
