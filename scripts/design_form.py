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
from design_config import preferences_path
from providers.lanhu import bridge
from scripts import design_session, import_cookie

DEFAULT_SUBPATH = design_config.DEFAULT_IMAGE_SUBPATH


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
        if str(design_config.resolve_android_project(result["project_id"])) != result["project_root"]:
            raise ValueError("项目登记已变化，请重新选择工程。")
        profiles = load_project_profiles()
        values = clean_preferences(result)
        profiles[result["project_id"]] = values
        design_config._write_json(path, {**values, "project_profiles": profiles})


def remove_saved_project(project_id, root, snapshot, *, preview=False):
    """配置窗口的显式 X 删除；只撤销该登记及其授权，不触碰 Android 工程。"""
    if preview:
        return {"status": "invalid_submission", "errors": ["预览模式不能删除已保存的项目。"]}
    try:
        project_id = design_config.validate_project_id(project_id)
        session = design_session.show_session(snapshot["session_id"])
        if session["status"] != "active" or any(
            session.get(field) != snapshot.get(field)
            for field in (*design_session.SESSION_FIELDS, "status", "created_at", "updated_at")
        ):
            raise ValueError("当前任务已发生变化，请重新打开配置窗口。")
        if not isinstance(root, str) or not Path(root).is_absolute():
            raise ValueError("没有有效的项目根目录。")
        from scripts import manage_projects
        manage_projects.change_project(project_id, allow_default_removal=True, expected_root=Path(root).resolve())
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        return {"status": "invalid_submission", "errors": ["删除项目配置失败：" + str(exc)]}
    snapshot.get("form_project_roots", {}).pop(project_id, None)
    return {"status": "project_removed", "project_id": project_id}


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
    """读取已安装 MCP 的实时授权路径。"""
    return design_config.installed_lanhu_mcp_allowlist()



def prepare_form(session_id, preview=False):
    snapshot = design_session.show_session(session_id, check_requirements=False)
    if snapshot["status"] != "active":
        raise ValueError("当前任务已结束，不能打开配置窗口。")
    accounts = [{"id": x["account_id"], "label": x["label"], "cookie_configured": x["cookie_configured"]}
                for x in design_config.load_lanhu_accounts()]
    first_use = not accounts
    if first_use:
        accounts = [{"id": "default", "label": "蓝湖账号", "cookie_configured": False}]
    projects = []
    for item in design_config.load_android_projects():
        root = item["root"]
        if not Path(root).is_absolute():
            continue
        # 已登记但目录或授权失效的项目也必须可见，便于用户点 × 清理。
        projects.append({"id": item["project_id"], "label": item["project_id"] + " — " + root,
                         "root": root, "is_default": item["is_default"]})
    project_roots = {item["id"]: os.path.realpath(item["root"]) for item in projects}
    task_root = (snapshot.get("project") or {}).get("root", "")
    if task_root != project_roots.get(snapshot.get("project_id")):
        task_root = ""
    saved = load_preferences()
    if saved.get("project_root") and saved["project_root"] != project_roots.get(saved.get("project_id")):
        saved = {}
    profiles = load_project_profiles()
    defaults = dict(saved)
    # 旧会话未区分显式选择与本机默认值，保留其中已记录的账号。
    task_account = snapshot.get("account_id") if snapshot.get("account_explicit", True) else None
    has_inputs = bool(snapshot.get("design_url") or snapshot.get("requirements_path") or snapshot.get("group_name") or snapshot.get("board_name"))
    export_options = {} if has_inputs else design_session.explicit_draft_options(snapshot)
    draft_project = export_options.pop("project_id", None)
    if has_inputs:
        defaults.update({k: snapshot.get(k) for k in design_session.TASK_INPUT_FIELDS})
        defaults["project_root"] = task_root
        defaults["image_output_subpath"] = snapshot.get("image_output_subpath") or DEFAULT_SUBPATH
        defaults["project_name"] = snapshot.get("project_name") or profiles.get(snapshot["project_id"], {}).get("project_name") or snapshot["project_id"]
    elif draft_project:
        profile = profiles.get(draft_project, {})
        defaults = {
            "account_id": saved.get("account_id") or snapshot.get("account_id"),
            "image_output_subpath": DEFAULT_SUBPATH, "convert_to_webp": True, "webp_quality": 100,
            **profile, "project_id": draft_project, "project_name": profile.get("project_name") or draft_project,
            "project_root": task_root,
        }
    elif not saved:
        defaults.update({k: snapshot.get(k) for k in ("account_id", "convert_to_webp", "webp_quality")})
    defaults.update(export_options)
    if task_account:
        if not any(account["id"] == task_account for account in accounts) or first_use:
            raise ValueError("本任务指定的蓝湖账号已被移除，请先为任务选择已登记账号。")
        defaults["account_id"] = task_account
    defaults.setdefault("project_root", "")
    defaults.setdefault("image_output_subpath", "")
    defaults.setdefault("project_name", "")
    # 只有唯一选项时才自动选择；多选且旧值无效时使用明确的本机默认值。
    for key, choices, fallback in [
        ("account_id", accounts, design_config.default_lanhu_account()),
        ("project_id", projects, None if draft_project else design_config.default_android_project()),
    ]:
        if defaults.get(key) not in {x["id"] for x in choices}:
            defaults[key] = fallback if fallback in {x["id"] for x in choices} else None
    if first_use:
        defaults["account_id"] = "default"
    selected = next((x for x in accounts if x["id"] == defaults["account_id"]), None)
    if selected is None:
        raise ValueError("本机有多个蓝湖账号且没有明确选择，请先确定本任务的账号。")
    for item in projects:
        values = {"project_name": item["id"],
                  "image_output_subpath": DEFAULT_SUBPATH, "design_url": "", "requirements_path": "", "group_name": "", "board_name": "",
                  "convert_to_webp": True, "webp_quality": 100, "account_id": selected["id"],
                  **profiles.get(item["id"], {}), **export_options,
                  "project_id": item["id"], "project_root": item["root"]}
        if task_account or values.get("account_id") not in {x["id"] for x in accounts}:
            values["account_id"] = selected["id"]
        values["project_name"] = values.get("project_name") or item["id"]
        item["values"] = values
        item["label"] = values["project_name"] + " — " + item["root"]
        item["cookie_required"] = not next(x for x in accounts if x["id"] == values["account_id"])["cookie_configured"]
    root_notice = {
        "changed": "项目别名已改指向其他目录。请核对根目录，确认后重新核对所选工程的页面。",
        "unverified": "旧任务未记录已确认的工程目录。请核对根目录，确认后重新核对页面。",
        "unavailable": "原项目目录当前不可用。请核对目标工程和根目录。"
    }.get(snapshot.get("project_root_status"), "")
    if draft_project and not defaults["project_root"]:
        root_notice = "草稿指定的工程目录不可用，请在窗口中重新选择目标工程。"
    snapshot["form_project_roots"] = project_roots
    return snapshot, {"accounts": accounts, "projects": projects, "defaults": defaults, "preview": preview, "root_notice": root_notice,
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
    if snapshot.get("account_explicit", True) and snapshot.get("account_id") and account_id != snapshot["account_id"]:
        return {"status": "invalid_submission", "errors": ["蓝湖账号与本任务的选择不一致，请重新打开配置窗口。"]}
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
        raw_root = content.get("01_android_project_root")
        if not isinstance(raw_root, str) or not Path(raw_root).is_absolute():
            raise ValueError("根目录必须填写绝对路径。")
        path = Path(raw_root)
        if not path.is_dir():
            raise ValueError("目标 Android 项目目录不存在。")
        root = str(path.resolve())
        registered = design_config.load_android_projects()
        matches = [x["project_id"] for x in registered if x["exists"] and str(Path(x["root"]).resolve()) == root]
        opened_projects = snapshot.get("form_project_roots", {})
        selected_project_id = content.get("selected_project_id")
        if selected_project_id is not None:
            selected_project_id = design_config.validate_project_id(selected_project_id)
            if selected_project_id not in matches or opened_projects.get(selected_project_id) != root:
                raise ValueError("所选项目的登记已变化，请重新打开配置窗口。")
            project_id = selected_project_id
        else:
            previous = {key for key, value in opened_projects.items() if value == root}
            if previous and previous != set(matches):
                raise ValueError("此目录的项目登记在窗口打开后已变化，请重新打开配置窗口。")
            if len(matches) > 1:
                raise ValueError("该根目录有多个已登记项目，请从下拉列表中选择项目。")
            project_id = matches[0] if matches else None
        creating_project = project_id is None
        if creating_project:
            profiles = load_project_profiles()
            if any(profiles.get(item["project_id"], {}).get("project_name", item["project_id"]) == project_name for item in registered):
                raise ValueError("该项目名称已用于其他根目录，请换一个名称。")
            proposed = re.sub(r"[^a-z0-9_-]+", "_", path.name.lower()).strip("_")
            if not proposed:
                proposed = "android_" + hashlib.sha256(root.encode()).hexdigest()[:10]
            proposed = design_config.validate_project_id(proposed[:48])
            occupied = {item["project_id"] for item in registered}
            project_id, suffix = proposed, 2
            while project_id in occupied:
                project_id = proposed[:48 - len(str(suffix)) - 1] + "_" + str(suffix)
                suffix += 1
        absolute_output, subpath = output_path(root, content.get("02_image_output_path"))
        requirements_path = design_session.validate_requirements_path(content.get("08_requirements_path"))
        design_url = bridge._validate_form_design_url(content.get("05_design_url"))
        group_name, board_name = content.get("06_group_name"), content.get("07_board_name")
        if not isinstance(group_name, str) or not group_name.strip() or len(group_name.strip()) > 256:
            raise ValueError("分组名称不能为空且不能超过256个字符。")
        if not isinstance(board_name, str) or len(board_name.strip()) > 256:
            raise ValueError("页面图片名称不能超过256个字符。")
        quality = content.get("04_webp_quality")
        if isinstance(quality, str) and quality.strip().isdigit():
            quality = int(quality.strip())
        convert_to_webp, webp_quality = bridge._validate_webp_options({
            "convert_to_webp": content.get("03_convert_to_webp"), "webp_quality": quality})
        if creating_project:
            from scripts import install_codex
            install_codex._replace_mcp_allowed_roots(
                ROOT, [Path(root)],
                Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "config.toml", True, merge=True)
        else:
            bridge._allowed_project_root(root)
    except (OSError, RuntimeError, TypeError, ValueError, bridge.BridgeError) as exc:
        return {"status": "invalid_submission", "errors": [str(exc)]}
    result = {
        "status": "accepted", "account_id": account_id, "project_id": project_id,
        "project_root": root, "image_output_path": absolute_output, "save_dir": subpath.lstrip("/"),
        "image_output_subpath": subpath, "project_name": project_name, "design_url": design_url,
        "requirements_path": requirements_path, "group_name": group_name.strip(),
        "board_name": board_name.strip(), "convert_to_webp": convert_to_webp,
        "webp_quality": webp_quality, "scope": "board" if board_name.strip() else "group",
        "android_export_profile": dict(bridge.ANDROID_EXPORT_PROFILE),
    }
    if not preview:
        updates = {key: result[key] for key in design_session.TASK_INPUT_FIELDS}
        def before_confirm():
            if creating_project:
                for item in design_config.load_android_projects():
                    if item["project_id"] == project_id or str(Path(item["root"]).resolve()) == root:
                        raise ValueError("项目登记已变化，请重新提交以使用最新登记。")
                from scripts import install_codex
                config_path = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "config.toml"
                install_codex._replace_mcp_allowed_roots(ROOT, [Path(root)], config_path, False, merge=True)
                design_config.register_android_project(project_id, root)
            if cookies:
                if creating_account:
                    if design_config.load_lanhu_accounts():
                        raise ValueError("账号登记已变化，请重新提交以使用最新登记。")
                    import_cookie._save_cookie(cookies, account_id, label="蓝湖账号")
                else:
                    import_cookie.save_existing_account_cookie(cookies, account_id)
        try:
            confirmed = design_session.update_session(snapshot["session_id"], updates,
                confirm_inputs=True, expected_session=snapshot, expected_project_root=root,
                before_confirm=before_confirm if creating_project or cookies else None,
                creating_account=creating_account, creating_project=creating_project)
        except (OSError, RuntimeError, ValueError) as exc:
            return {"status": "invalid_submission", "errors": [str(exc)]}
        if confirmed.get("review_pages"):
            result["review_pages"] = True
        try:
            save_preferences(result)
        except (OSError, ValueError):
            result["preferences_saved"] = False
            result["warning"] = "本次任务已确认，但未能保存下次打开的默认配置。"
        else:
            result["preferences_saved"] = True
    result.update({"task_session_id": snapshot["session_id"], "preview": preview,
        "inputs_confirmed": not preview, "cookie_updated": bool(cookies) and not preview,
        "project_registered": creating_project and not preview})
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


def run_window(payload, validate, *, timeout=900, on_ready=None, on_remove_project=None):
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
                    elif response.get("action") == "remove_project":
                        result = (on_remove_project(response.get("project_id"), response.get("project_root"))
                                  if on_remove_project else
                                  {"status": "invalid_submission", "errors": ["无法删除项目：未启用项目管理。"]})
                        send({key: result[key] for key in ("status", "project_id", "warning", "errors") if key in result})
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
                          timeout=timeout, on_ready=on_ready,
                          on_remove_project=lambda project_id, root: remove_saved_project(
                              project_id, root, snapshot, preview=preview))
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
