from __future__ import annotations

import json
import logging
import os
import socket
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from .adapters import (
    AdapterError,
    AuthError,
    ProtocolPendingError,
    UnsupportedAction,
    create_adapter,
)
from .config import (
    LOG_DIR,
    WEB_DIR,
    infer_real_adapter,
    is_mock_adapter,
    load_config,
    load_credentials,
    normalize_adapter_kind,
    public_device_config,
    resolve_device_credentials,
    save_credentials,
    update_device_on_disk,
)
from .monitor import Monitor
from .storage import Store, now_iso, redact

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

logger = logging.getLogger("router-manager")


def setup_logging() -> Path:
    log_path = LOG_DIR / f"router-manager-{datetime.now():%Y%m%d-%H%M%S}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    return log_path


CONFIG = load_config()
STORE = Store()


def _startup_migrate_adapters() -> None:
    """存量实例兼容：默认演示适配器在已有真实凭据时升级为真实适配器。

    用户在界面手动固定过适配器（adapter_manual=true）时完全尊重其选择。
    仅修改磁盘 config.json 的 adapter 字段，不触碰凭据文件。
    """
    for device in CONFIG.get("devices", []):
        device_id = str(device.get("id", ""))
        if not device_id or device.get("adapter_manual"):
            continue
        if is_mock_adapter(device.get("adapter")) and device.get("password"):
            new_kind = infer_real_adapter(device)
            old_kind = device.get("adapter")
            device["adapter"] = new_kind
            try:
                update_device_on_disk(device_id, {"adapter": new_kind})
            except OSError:
                logger.warning(
                    "适配器自动迁移写盘失败 device=%s（内存仍切换）", device_id
                )
            logger.info(
                "设备 %s 已由 %s 自动切换到 %s（检测到已保存凭据）",
                device_id, old_kind, new_kind,
            )


_startup_migrate_adapters()

ADAPTERS = {}
for device in CONFIG.get("devices", []):
    if device.get("enabled", True):
        ADAPTERS[str(device["id"])] = create_adapter(device)

MONITOR = Monitor(CONFIG, STORE, ADAPTERS)

DANGEROUS_ACTIONS = {"reboot", "set_wifi", "mesh_pair"}
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/icon.png": ("icon.png", "image/png"),
}


def default_device_id() -> str | None:
    if ADAPTERS:
        return next(iter(ADAPTERS))
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = f"RouterManager/{__version__}"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _json(self, status: int, payload: dict | list) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length <= 0:
            return {}
        if length > 1_048_576:
            raise ValueError("请求体超过 1 MiB")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _query(self) -> dict[str, str]:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        return {k: v[0] for k, v in qs.items() if v}

    def _device_id(self, query: dict[str, str], body: dict | None = None) -> str | None:
        device_id = query.get("device_id")
        if body and body.get("device_id"):
            device_id = str(body["device_id"])
        device_id = device_id or default_device_id()
        if device_id and device_id not in ADAPTERS:
            return None
        return device_id

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = self._query()

        if path in STATIC_FILES:
            filename, mime = STATIC_FILES[path]
            self._serve_static(filename, mime)
            return

        if path == "/api/health":
            self._json(200, {"ok": True, "version": __version__, "ts": now_iso()})
            return

        if path == "/api/config":
            self._json(200, {
                "poll_interval_sec": CONFIG.get("poll_interval_sec"),
                "weak_rssi_dbm": CONFIG.get("weak_rssi_dbm"),
                "devices": [public_device_config(d) for d in CONFIG.get("devices", [])],
            })
            return

        if path == "/api/devices":
            self._json(200, {"devices": self._device_summaries()})
            return

        if path == "/api/state":
            device_id = self._device_id(query)
            if not device_id:
                self._json(404, {"ok": False, "error": "没有可用设备"})
                return
            snap = MONITOR.latest(device_id)
            if not snap:
                self._json(404, {"ok": False, "error": "尚未采集，请先手动巡检"})
                return
            self._json(200, snap)
            return

        if path == "/api/events":
            limit = int(query.get("limit", 100))
            self._json(200, {"events": STORE.recent_events(limit)})
            return

        if path == "/api/audit":
            limit = int(query.get("limit", 100))
            self._json(200, {"audit": list(reversed(STORE.tail("audit", limit)))})
            return

        if path == "/api/snapshots":
            limit = int(query.get("limit", 50))
            self._json(200, {"snapshots": list(reversed(STORE.tail("snapshots", limit)))})
            return

        if path == "/api/backups":
            self._json(200, {"backups": STORE.list_backups()})
            return

        self._json(404, {"ok": False, "error": f"未知路径: {path}"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = self._query()

        try:
            body = self._read_json()
        except (json.JSONDecodeError, ValueError) as exc:
            self._json(400, {"ok": False, "error": f"无效 JSON: {exc}"})
            return

        parts = [p for p in path.split("/") if p]
        # /api/devices/<id>/probe | connect
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "devices":
            device_id = parts[2]
            action = parts[3]
            adapter = ADAPTERS.get(device_id)
            if not adapter:
                self._json(404, {"ok": False, "error": "设备不存在或未启用"})
                return
            if action == "probe":
                self._json(200, {"ok": True, "probe": adapter.probe()})
                return
            if action == "connect":
                try:
                    # 不回传 login() 的返回（可能是 stok 等会话凭据）。
                    if hasattr(adapter, "login"):
                        adapter.login()
                    self._json(200, {"ok": True, "result": {"logged_in": True}})
                except ProtocolPendingError as exc:
                    self._json(501, {"ok": False, "code": "protocol_pending", "error": str(exc)})
                except AuthError as exc:
                    self._json(401, {"ok": False, "code": "auth_error", "error": str(exc)})
                except AdapterError as exc:
                    self._json(502, {"ok": False, "error": str(exc)})
                return
            if action == "credentials":
                self._handle_credentials(device_id, body)
                return
            if action == "adapter":
                self._handle_adapter(device_id, body)
                return

        if path == "/api/poll":
            device_id = self._device_id(query, body)
            if not device_id:
                self._json(404, {"ok": False, "error": "没有可用设备"})
                return
            try:
                snap = MONITOR.poll_now(device_id)
                self._json(200, {"ok": True, "snapshot": snap})
            except Exception as exc:
                self._json(502, {"ok": False, "error": str(exc), "error_type": exc.__class__.__name__})
            return

        if path == "/api/actions":
            self._handle_action(query, body)
            return

        self._json(404, {"ok": False, "error": f"未知路径: {path}"})

    def _find_device_config(self, device_id: str) -> dict | None:
        for device in CONFIG.get("devices", []):
            if str(device.get("id")) == device_id:
                return device
        return None

    def _apply_device_secret(self, device_id: str, device: dict) -> None:
        """凭据文件或环境变化后，重新解析并热更新运行中的适配器。"""
        stored_devices = load_credentials().get("devices", {})
        username, password, source = resolve_device_credentials(device, stored_devices)
        device["username"] = username
        device["password"] = password
        device["password_source"] = source
        adapter = ADAPTERS.get(device_id)
        if adapter is None:
            return
        try:
            adapter.update_credentials(username=username, password=password)
        except AttributeError:
            adapter.username = username
            adapter.password = password
            if hasattr(adapter, "reset_session"):
                adapter.reset_session()

    def _rebuild_adapter(self, device_id: str):
        """按当前设备配置重建运行时适配器，并丢弃旧适配器的采集缓存。"""
        device = self._find_device_config(device_id)
        if device is None:
            return None
        adapter = create_adapter(device)
        ADAPTERS[device_id] = adapter
        MONITOR.reset_device(device_id)
        return adapter

    def _maybe_upgrade_from_mock(self, device_id: str, device: dict) -> bool:
        """保存了真实凭据后，把未手动固定的演示设备升级到真实适配器。"""
        if device.get("adapter_manual"):
            return False
        if not is_mock_adapter(device.get("adapter")):
            return False
        if not device.get("password"):
            return False
        new_kind = infer_real_adapter(device)
        old_kind = device.get("adapter")
        device["adapter"] = new_kind
        try:
            update_device_on_disk(device_id, {"adapter": new_kind})
        except OSError:
            logger.warning("适配器切换写盘失败 device=%s（内存仍切换）", device_id)
        self._rebuild_adapter(device_id)
        logger.info("设备 %s 由 %s 切换到 %s", device_id, old_kind, new_kind)
        return True

    def _handle_adapter(self, device_id: str, body: dict) -> None:
        device = self._find_device_config(device_id)
        if device is None or device_id not in ADAPTERS:
            self._json(404, {"ok": False, "error": "设备不存在或未启用"})
            return

        target = normalize_adapter_kind(body.get("adapter"))
        if target is None:
            self._json(400, {
                "ok": False,
                "code": "invalid_adapter",
                "error": f"不支持的适配器类型：{body.get('adapter')}",
            })
            return

        old_kind = str(device.get("adapter") or "")
        device["adapter"] = target
        # 用户通过界面显式选择后，启动/保存凭据的自动迁移不再覆盖。
        device["adapter_manual"] = True
        persisted = update_device_on_disk(device_id, {
            "adapter": target,
            "adapter_manual": True,
        })
        self._rebuild_adapter(device_id)

        STORE.append("audit", {
            "device_id": device_id,
            "source": "web",
            "action": "adapter_switch",
            "status": "success",
            "params": {"from": old_kind, "to": target, "persisted": persisted},
        })
        self._json(200, {
            "ok": True,
            "adapter_switched": old_kind != target,
            "device": public_device_config(device),
        })

    def _handle_credentials(self, device_id: str, body: dict) -> None:
        device = self._find_device_config(device_id)
        if device is None or device_id not in ADAPTERS:
            self._json(404, {"ok": False, "error": "设备不存在或未启用"})
            return

        started = datetime.now()
        audit_record = {
            "device_id": device_id,
            "source": "web",
            "action": "credentials_update",
            "status": "started",
            # 审计只记录账号与“是否改了密码”，绝不记录密码本身。
            "params": {},
        }

        def finish(status: str, code: str = "", error: str = "") -> None:
            audit_record.update({
                "status": status,
                "duration_ms": int((datetime.now() - started).total_seconds() * 1000),
            })
            if code:
                audit_record["code"] = code
            if error:
                audit_record["error"] = error
            STORE.append("audit", audit_record)

        try:
            creds = load_credentials()
            devices = creds.setdefault("devices", {})

            if bool(body.get("clear")):
                existed = devices.pop(device_id, None) is not None
                save_credentials(creds)
                self._apply_device_secret(device_id, device)
                audit_record["action"] = "credentials_clear"
                audit_record["params"] = {
                    "removed_stored": existed,
                    "password_source": device.get("password_source"),
                }
                finish("success")
                self._json(200, {"ok": True, "device": public_device_config(device)})
                return

            raw_username = body.get("username")
            raw_password = body.get("password")
            username = str(raw_username).strip() if raw_username is not None else None
            password = str(raw_password) if raw_password is not None else None

            if username is not None and len(username) > 64:
                self._json(400, {"ok": False, "error": "账号长度不能超过 64 个字符"})
                return
            if password is not None and len(password) > 128:
                self._json(400, {"ok": False, "error": "密码长度不能超过 128 个字符"})
                return

            entry = dict(devices.get(device_id) or {})
            username_changed = False
            password_changed = False

            if username:
                username_changed = entry.get("username") != username
                entry["username"] = username
            if password:
                # 密码框留空表示“不修改”；只有提交非空值才覆盖。
                password_changed = entry.get("password") != password
                entry["password"] = password

            if not username_changed and not password_changed:
                if not device.get("password") and not entry.get("password"):
                    self._json(400, {
                        "ok": False,
                        "code": "missing_password",
                        "error": "请输入路由器管理密码",
                    })
                    return
                self._apply_device_secret(device_id, device)
                switched = self._maybe_upgrade_from_mock(device_id, device)
                self._json(200, {
                    "ok": True,
                    "changed": False,
                    "adapter_switched": switched,
                    "device": public_device_config(device),
                })
                return

            entry["updated_at"] = now_iso()
            devices[device_id] = entry
            save_credentials(creds)
            self._apply_device_secret(device_id, device)
            switched = self._maybe_upgrade_from_mock(device_id, device)

            audit_record["params"] = {
                "username": device.get("username") or "",
                "password_changed": password_changed,
                "password_source": device.get("password_source"),
                "adapter_switched": switched,
            }
            finish("success")
            self._json(200, {
                "ok": True,
                "changed": True,
                "adapter_switched": switched,
                "device": public_device_config(device),
            })
        except OSError as exc:
            finish("failed", "credential_store_error",
                   f"凭据文件写入失败：{exc.__class__.__name__}")
            logger.warning("凭据保存失败 device=%s: %s",
                           device_id, exc.__class__.__name__)
            self._json(500, {"ok": False, "error": "凭据保存失败，请检查应用数据目录权限"})
        except Exception as exc:  # noqa: BLE001
            finish("failed", "error", exc.__class__.__name__)
            self._json(500, {"ok": False, "error": "凭据保存时发生内部错误"})

    def _handle_action(self, query: dict[str, str], body: dict) -> None:
        device_id = self._device_id(query, body)
        if not device_id:
            self._json(404, {"ok": False, "error": "没有可用设备"})
            return

        action = str(body.get("action", "")).strip()
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        confirm = bool(body.get("confirm"))

        if not action:
            self._json(400, {"ok": False, "error": "缺少 action"})
            return
        if action in DANGEROUS_ACTIONS and not confirm:
            self._json(400, {
                "ok": False,
                "code": "confirmation_required",
                "error": f"操作 {action} 需要二次确认",
            })
            return

        adapter = ADAPTERS[device_id]
        audit_record = {
            "device_id": device_id,
            "action": action,
            "params": redact(params),
            "confirm": confirm,
            "source": "web",
            "status": "started",
        }
        started = datetime.now()
        try:
            if action == "backup":
                filename, content, _mime = adapter.backup_config()
                backup_info = STORE.write_backup(filename, content)
                result = {"backup": backup_info}
            else:
                result = adapter.perform(action, params)

            audit_record.update({
                "status": "success",
                "duration_ms": int((datetime.now() - started).total_seconds() * 1000),
                "result_summary": self._summarize_result(result),
            })
            STORE.append("audit", audit_record)
            self._json(200, {"ok": True, "result": result})
        except UnsupportedAction as exc:
            self._audit_failure(audit_record, started, "unsupported", str(exc), 501, self)
        except ProtocolPendingError as exc:
            self._audit_failure(audit_record, started, "protocol_pending", str(exc), 501, self)
        except AuthError as exc:
            self._audit_failure(audit_record, started, "auth_error", str(exc), 401, self)
        except AdapterError as exc:
            self._audit_failure(audit_record, started, "adapter_error", str(exc), 502, self)
        except Exception as exc:  # noqa: BLE001
            self._audit_failure(audit_record, started, "error", str(exc), 500, self)

    @staticmethod
    def _audit_failure(record: dict, started: datetime, code: str, message: str,
                       http_status: int, handler: "Handler") -> None:
        record.update({
            "status": "failed",
            "code": code,
            "error": message,
            "duration_ms": int((datetime.now() - started).total_seconds() * 1000),
        })
        STORE.append("audit", record)
        handler._json(http_status, {"ok": False, "code": code, "error": message})

    @staticmethod
    def _summarize_result(result: object) -> dict:
        if isinstance(result, dict):
            return {k: result[k] for k in list(result)[:12] if k not in {"content", "raw"}}
        return {"value": str(result)[:300]}

    def _device_summaries(self) -> list[dict]:
        result = []
        for device in CONFIG.get("devices", []):
            item = public_device_config(device)
            device_id = item["id"]
            snap = MONITOR.latest(device_id)
            item["enabled"] = bool(device.get("enabled", True))
            if not snap:
                item["last_status"] = "never_polled"
            elif snap.get("ok"):
                data = snap.get("data", {})
                item["last_status"] = "online"
                item["last_ts"] = snap.get("ts")
                item["simulated"] = bool(data.get("simulated"))
                item["model"] = (data.get("device") or {}).get("model")
                item["summary"] = {
                    "clients": len(data.get("clients", []) or []),
                    "agents": len((data.get("mesh") or {}).get("agents", []) or []),
                    "wan": (data.get("wan") or {}).get("status"),
                }
            else:
                item["last_status"] = "error"
                item["last_ts"] = snap.get("ts")
                item["error"] = snap.get("error")
            result.append(item)
        return result

    def _serve_static(self, filename: str, mime: str) -> None:
        path = WEB_DIR / filename
        try:
            content = path.read_bytes()
        except FileNotFoundError:
            self._json(404, {"ok": False, "error": f"静态文件缺失: {filename}"})
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)


def find_available_port(host: str, start_port: int, attempts: int = 10) -> int:
    for port in range(start_port, start_port + attempts):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            return port
        except OSError:
            continue
        finally:
            sock.close()
    raise RuntimeError(f"端口 {start_port}-{start_port + attempts - 1} 均被占用")


def main() -> int:
    log_path = setup_logging()

    # 记录常驻进程的真实运行身份，便于部署审计与 fnOS 上架核查。
    import getpass

    try:
        run_user = getpass.getuser()
    except Exception:  # noqa: BLE001
        run_user = str(os.geteuid())
    logger.info(
        "router-manager %s 启动，运行身份 uid=%s user=%s",
        __version__, os.geteuid(), run_user,
    )
    if os.geteuid() == 0:
        logger.warning(
            "服务当前以 root 运行；fnOS 上架版本应通过 config/privilege 的 "
            "run-as=package 与启动脚本降权，使用专用包用户。"
        )

    host = str(CONFIG.get("host", "127.0.0.1"))
    port = find_available_port(host, int(CONFIG.get("port", 8890)))
    httpd = ThreadingHTTPServer((host, port), Handler)
    MONITOR.start()
    logger.info("router-manager %s 启动: http://%s:%s", __version__, host, port)
    logger.info("日志文件: %s", log_path)
    logger.info("已加载设备适配器: %s", ", ".join(ADAPTERS.keys()) or "(无)")
    print(f"\n  Router Manager 已启动: http://{host}:{port}\n  日志: {log_path}\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        logger.info("收到退出信号，正在停止...")
    finally:
        MONITOR.stop()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
