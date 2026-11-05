#!/usr/bin/env python3
"""工具自带的 macOS 表单；管道等待结果，不使用 MCP Elicitation。"""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import platform
from pathlib import PurePosixPath
import re
import selectors
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import design_config
from providers.lanhu import bridge
from scripts import design_session, import_cookie

DEFAULT_SUBPATH = "/app/src/main/res/drawable-xxhdpi"


def preferences_path():
    home = design_config.design_home()
    path = home / "form-defaults.json"
    if home.is_symlink() or path.is_symlink():
        raise ValueError("表单默认配置路径是符号链接，拒绝读写。")
    return path


def load_preferences():
    saved = design_config._read_json(preferences_path(), {})
    return clean_preferences(saved)


def clean_preferences(values):
    if not isinstance(values, dict):
        return {}
    return {key: value for key, value in values.items()
            if key in design_session.TASK_INPUT_FIELDS or key == "project_root"}


def load_project_profiles():
    saved = design_config._read_json(preferences_path(), {})
    raw = saved.get("project_profiles", {})
    profiles = {key: clean_preferences(value) for key, value in raw.items()
                if isinstance(key, str) and isinstance(value, dict)} if isinstance(raw, dict) else {}
    # 兼容旧版仅保存最后一次配置的文件，不主动改写本机数据。
    if isinstance(saved.get("project_id"), str):
        profiles.setdefault(saved["project_id"], clean_preferences(saved))
    return profiles


def save_preferences(result):
    path = preferences_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(str(path.parent / ".form-defaults.lock"), flags, 0o600), "w") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        profiles = load_project_profiles()
        values = clean_preferences(result)
        profiles[result["project_id"]] = values
        design_config._write_json(path, {**values, "project_profiles": profiles})


def output_path(root, subpath):
    if not isinstance(subpath, str) or not subpath.strip():
        raise ValueError("图片输出目录不能为空，请填写项目根目录之后的路径。")
    value = subpath.strip()
    parts = PurePosixPath(value.lstrip("/")).parts
    if value.startswith("//") or "\\" in value or not parts or ".." in parts or "~" in parts:
        raise ValueError("图片输出目录必须是项目内路径，不能包含上级目录或外部路径。")
    candidate, relative = bridge._validate_form_image_output_path(root, str(Path(root).joinpath(*parts)))
    return str(candidate), "/" + relative.replace(os.sep, "/")


def configured_allowlist():
    """只读取目标 MCP 条目的允许路径，不复制或显示其他配置。"""
    home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    text = (home / "config.toml").read_text(encoding="utf-8")
    blocks = re.findall(r"(?ms)^\[([^\]\n]+)\]\s*\n(.*?)(?=^\[|\Z)", text)
    values = []
    for name, body in blocks:
        if name.strip() not in ("mcp_servers.lanhu_design", "mcp_servers.lanhu_design.env"):
            continue
        pattern = r'''(?:"LANHU_ALLOWED_PROJECT_ROOTS"|LANHU_ALLOWED_PROJECT_ROOTS)\s*=\s*("(?:[^"\\]|\\.)*"|'[^'\n]*')'''
        for match in re.finditer(pattern, body):
            raw = match.group(1)
            values.append(json.loads(raw) if raw.startswith('"') else raw[1:-1])
    if len(values) != 1 or not values[0]:
        raise ValueError("无法唯一读取蓝湖工具的项目允许路径；未修改任何配置。")
    return values[0]


def prepare_form(session_id, preview=False):
    snapshot = design_session.show_session(session_id)
    if snapshot["status"] != "active":
        raise ValueError("当前任务已结束，不能打开配置窗口。")
    accounts = [{"id": x["account_id"], "label": x["label"], "cookie_configured": x["cookie_configured"]}
                for x in design_config.load_lanhu_accounts()]
    first_use = not accounts
    if first_use:
        accounts = [{"id": "default", "label": "蓝湖账号", "cookie_configured": False}]
    projects = []
    for item in design_config.load_android_projects():
        try:
            root = bridge._allowed_project_root(str(design_config.resolve_android_project(item["project_id"])))
        except (ValueError, bridge.BridgeError):
            continue
        projects.append({"id": item["project_id"], "label": item["project_id"] + " — " + root, "root": root})
    if not projects:
        raise ValueError("没有可用的已登记且已授权的 Android 项目。")
    saved = load_preferences()
    profiles = load_project_profiles()
    defaults = dict(saved)
    has_inputs = bool(snapshot.get("design_url") or snapshot.get("requirements_url") or snapshot.get("group_name") or snapshot.get("board_name"))
    if has_inputs:
        defaults.update({k: snapshot.get(k) for k in design_session.TASK_INPUT_FIELDS})
        defaults["project_root"] = (snapshot.get("project") or {}).get("root", "")
        defaults["image_output_subpath"] = snapshot.get("image_output_subpath") or DEFAULT_SUBPATH
        defaults["project_name"] = snapshot.get("project_name") or profiles.get(snapshot["project_id"], {}).get("project_name") or snapshot["project_id"]
    elif not saved:
        defaults.update({k: snapshot.get(k) for k in ("account_id", "convert_to_webp", "webp_quality")})
    defaults.setdefault("project_root", "")
    defaults.setdefault("image_output_subpath", "")
    defaults.setdefault("project_name", "")
    # 只有唯一选项时才自动选择；多选且旧值无效时使用明确的本机默认值。
    for key, choices, fallback in [
        ("account_id", accounts, design_config.default_lanhu_account()),
        ("project_id", projects, design_config.default_android_project()),
    ]:
        if defaults.get(key) not in {x["id"] for x in choices}:
            defaults[key] = fallback if fallback in {x["id"] for x in choices} else None
    if first_use:
        defaults["account_id"] = "default"
    selected = next((x for x in accounts if x["id"] == defaults["account_id"]), None)
    if selected is None:
        raise ValueError("本机有多个蓝湖账号且没有明确选择，请先确定本任务的账号。")
    for item in projects:
        values = {"project_name": item["id"], "project_id": item["id"],
                  "image_output_subpath": DEFAULT_SUBPATH, "design_url": "", "requirements_url": "", "group_name": "", "board_name": "",
                  "convert_to_webp": True, "webp_quality": 100, "account_id": selected["id"],
                  **profiles.get(item["id"], {}), "project_root": item["root"]}
        if values.get("account_id") not in {x["id"] for x in accounts}:
            values["account_id"] = selected["id"]
        values["project_name"] = values.get("project_name") or item["id"]
        item["values"] = values
        item["label"] = values["project_name"] + " — " + item["root"]
        item["cookie_required"] = not next(x for x in accounts if x["id"] == values["account_id"])["cookie_configured"]
    return snapshot, {"accounts": accounts, "projects": projects, "defaults": defaults, "preview": preview,
                      "cookie_required": not selected["cookie_configured"]}


def validate_submission(content, snapshot, *, preview=False):
    if not isinstance(content, dict):
        return {"status": "invalid_submission", "errors": ["缺少表单字段。"]}
    content = dict(content)
    raw_cookie = content.pop("cookie_input", "")
    project_name = content.get("project_name")
    if not isinstance(project_name, str) or not project_name.strip() or len(project_name.strip()) > 80 or any(c in project_name for c in "\r\n\t"):
        return {"status": "invalid_submission", "errors": ["Android 项目：请输入不超过80字的项目名称，或从下拉列表中选择。"]}
    project_name = project_name.strip()
    account_id = content.get("account_id")
    accounts = {x["account_id"]: x for x in design_config.load_lanhu_accounts()}
    creating_account = not accounts and account_id == "default"
    if account_id not in accounts and not creating_account:
        return {"status": "invalid_submission", "errors": ["蓝湖账号未登记或已被移除。"]}
    cookies = None
    if raw_cookie:
        try:
            cookies = import_cookie.parse_form_cookie(raw_cookie)
        except ValueError as exc:
            return {"status": "invalid_submission", "errors": [str(exc)]}
    elif not accounts.get(account_id, {}).get("cookie_configured", False):
        return {"status": "invalid_submission", "errors": ["所选账号尚无本机凭据，请填写蓝湖 Cookie。"]}
    try:
        raw_root = str(content.get("01_android_project_root") or "").strip()
        if not raw_root or not Path(raw_root).is_absolute():
            raise ValueError("根目录必须填写绝对路径。")
        root = bridge._allowed_project_root(raw_root)
        matches = [x["project_id"] for x in design_config.load_android_projects()
                   if str(design_config.resolve_android_project(x["project_id"])) == root]
        if len(matches) != 1:
            raise ValueError("根目录必须对应一个已登记且已授权的项目；不会自动修改登记或权限。")
        project_id = matches[0]
    except (ValueError, TypeError, bridge.BridgeError) as exc:
        return {"status": "invalid_submission", "errors": ["根目录：" + str(exc)]}
    try:
        absolute_output, subpath = output_path(root, content.get("02_image_output_path"))
    except (ValueError, bridge.BridgeError) as exc:
        return {"status": "invalid_submission", "errors": ["图片输出目录：" + str(exc)]}
    try:
        requirements_url = design_session.validate_requirements_url(content.get("08_requirements_url"))
    except ValueError as exc:
        return {"status": "invalid_submission", "errors": [str(exc)]}
    # 复用已有路径、链接、字段和 WebP 校验。账号按注册表独立检查，兼容旧版默认账号。
    result = bridge._collect_design_task_inputs(
        {"project_id": project_id, "allow_group_scope": True},
        input_responses={"design_task_inputs": {"action": "accept", "content": {
            **content, "01_android_project_root": root, "02_image_output_path": absolute_output,
        }}},
    )
    if result.get("status") != "accepted":
        errors = result.get("errors", [result.get("message", "配置校验失败。")])
        return {"status": "invalid_submission", "errors": [error.replace("准确画板名称", "页面图片名称").replace("蓝湖设计稿链接", "当前项目设计图链接") for error in errors]}
    result["android_export_profile"] = dict(bridge.ANDROID_EXPORT_PROFILE)
    result["requirements_url"] = requirements_url
    result["account_id"] = account_id
    result["project_name"] = project_name
    result["image_output_subpath"] = subpath
    result["scope"] = "board" if result["board_name"] else "group"
    if not preview:
        updates = {key: result[key] for key in design_session.TASK_INPUT_FIELDS}
        def save_credentials():
            if creating_account:
                import_cookie._save_cookie(cookies, account_id, label="蓝湖账号")
            else:
                import_cookie.save_existing_account_cookie(cookies, account_id)
        try:
            design_session.update_session(snapshot["session_id"], updates,
                                          confirm_inputs=True, expected_session=snapshot,
                                          before_confirm=save_credentials if cookies else None,
                                          creating_account=creating_account)
        except (OSError, ValueError) as exc:
            return {"status": "invalid_submission", "errors": [str(exc)]}
        try:
            save_preferences(result)
        except (OSError, ValueError):
            result["preferences_saved"] = False
            result["warning"] = "本次任务已确认，但未能保存下次打开的默认配置。"
        else:
            result["preferences_saved"] = True
    result.update({"task_session_id": snapshot["session_id"], "preview": preview,
                   "inputs_confirmed": not preview, "cookie_updated": bool(cookies) and not preview})
    return result


def _compile_helper(directory):
    bundle = Path(directory) / "Design to Android.app"
    contents = bundle / "Contents"
    executable = contents / "MacOS" / "DesignForm"
    executable.parent.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleExecutable": "DesignForm", "CFBundleIdentifier": "local.design-to-android.form",
        "CFBundleName": "Design to Android", "CFBundlePackageType": "APPL",
        "NSHighResolutionCapable": True,
    }))
    compiled = subprocess.run([
        "/usr/bin/xcrun", "swiftc", "-module-cache-path", str(Path(directory) / "modules"),
        str(ROOT / "scripts" / "DesignForm.swift"), "-o", str(executable),
    ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90, check=False)
    if compiled.returncode:
        raise RuntimeError("配置窗口编译失败；请确认本机 Command Line Tools 可用。")
    return executable


def build_helper(directory):
    """仅缓存本工具自己编译的窗口；源码、架构或 SDK 变化时重建。"""
    sdk = subprocess.run(["/usr/bin/xcrun", "--show-sdk-version"], capture_output=True,
                         timeout=10, check=True).stdout
    key = hashlib.sha256((ROOT / "scripts/DesignForm.swift").read_bytes()
                         + platform.machine().encode() + sdk).hexdigest()[:24]
    home = design_config.design_home()
    cache = home / "cache" / "forms"
    for path in (home, home / "cache", cache):
        if path.is_symlink():
            raise ValueError("窗口缓存路径是符号链接，拒绝执行。")
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination = cache / (key + ".app")
    executable = destination / "Contents/MacOS/DesignForm"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(str(cache / ".build-lock"), flags, 0o600), "w") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if executable.is_file() and not destination.is_symlink() and not executable.is_symlink():
            return executable
        if destination.exists() or destination.is_symlink():
            raise ValueError("窗口缓存不完整，拒绝覆盖未知文件。")
        built = _compile_helper(directory)
        with tempfile.TemporaryDirectory(prefix=".build-", dir=str(cache)) as staging:
            bundle = Path(staging) / "window.app"
            shutil.copytree(built.parents[2], bundle)
            os.replace(str(bundle), str(destination))
    return executable


def run_window(payload, validate, *, timeout=900, on_ready=None):
    if sys.platform != "darwin":
        return {"status": "unavailable", "message": "工具自带配置窗口当前仅支持 macOS。"}
    with tempfile.TemporaryDirectory(prefix="design-form-") as temporary:
        executable = build_helper(temporary)
        process = subprocess.Popen([str(executable)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL)
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        buffer = bytearray()
        deadline = time.monotonic() + timeout
        def send(value):
            process.stdin.write(json.dumps(value, ensure_ascii=False).encode("utf-8") + b"\n")
            process.stdin.flush()
        try:
            send(payload)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"status": "timeout", "message": "配置窗口等待超时，任务未确认。"}
                if not selector.select(min(remaining, 1)):
                    if process.poll() is not None:
                        return {"status": "unavailable", "message": "配置窗口无法运行或已退出，任务未确认。"}
                    continue
                chunk = os.read(process.stdout.fileno(), 65537)
                if not chunk:
                    return {"status": "cancelled", "message": "配置窗口已关闭，任务未确认。"}
                buffer.extend(chunk)
                if len(buffer) > 65536:
                    raise ValueError("配置窗口响应超过大小限制。")
                while b"\n" in buffer:
                    line, _, rest = buffer.partition(b"\n")
                    buffer = bytearray(rest)
                    response = json.loads(line)
                    if response.get("action") == "ready":
                        if on_ready:
                            on_ready(executable.parents[2])
                    elif response.get("action") == "cancel":
                        return {"status": "cancelled", "message": "已取消配置，任务草稿保留。"}
                    elif response.get("action") == "submit":
                        result = validate(response.get("content"))
                        try:
                            send({"status": result["status"], "errors": result.get("errors", [])})
                        except BrokenPipeError:
                            if result["status"] != "accepted":
                                raise
                        if result["status"] == "accepted":
                            return result
                    else:
                        raise ValueError("配置窗口返回了无效响应。")
        finally:
            selector.close()
            try:
                process.stdin.close()
            except OSError:
                pass
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()


def collect_task_inputs(session_id, *, preview=False, timeout=900, on_ready=None):
    # 仅为当前进程读取允许路径，不写全局配置，不改变远程工具的授权。
    previous = os.environ.get("LANHU_ALLOWED_PROJECT_ROOTS")
    try:
        os.environ["LANHU_ALLOWED_PROJECT_ROOTS"] = configured_allowlist()
        snapshot, payload = prepare_form(session_id, preview)
        return run_window(payload, lambda content: validate_submission(content, snapshot, preview=preview),
                          timeout=timeout, on_ready=on_ready)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return {"status": "unavailable", "message": "无法打开或完成本机配置窗口；任务未自动开始，请检查工具运行环境。"}
    finally:
        if previous is None:
            os.environ.pop("LANHU_ALLOWED_PROJECT_ROOTS", None)
        else:
            os.environ["LANHU_ALLOWED_PROJECT_ROOTS"] = previous


def main():
    parser = argparse.ArgumentParser(description="打开工具自带的 macOS 配置窗口并等待提交。")
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--preview", action="store_true", help="仅验证窗口，不保存或确认任务。")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 900:
        parser.error("等待时间必须为 1–900 秒。")
    result = collect_task_inputs(args.session_id, preview=args.preview, timeout=args.timeout,
                                on_ready=lambda app: print("配置窗口已打开：" + str(app), file=sys.stderr, flush=True))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("status") in ("accepted", "cancelled") else 2


if __name__ == "__main__":
    raise SystemExit(main())
