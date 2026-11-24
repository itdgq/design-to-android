#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Manage isolated, local Design to Android task sessions."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import design_config


SESSION_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
SESSION_STATUSES = ("active", "completed", "cancelled")
SESSION_STAGES = (
    "selecting",
    "inputs_confirmed",
    "design_inspected",
    "assets_exported",
    "implementation_in_progress",
    "validated",
)
EMPTY_DRAFT_TTL = timedelta(days=7)
SESSION_FIELDS = (
    "project_name",
    "account_id",
    "project_id",
    "design_url",
    "requirements_path",
    "group_name",
    "board_name",
    "convert_to_webp",
    "webp_quality",
    "image_output_subpath",
    "stage",
)
TASK_INPUT_FIELDS = frozenset((
    "project_name",
    "account_id",
    "project_id",
    "design_url",
    "requirements_path",
    "group_name",
    "board_name",
    "convert_to_webp",
    "webp_quality",
    "image_output_subpath",
))


SENSITIVE_QUERY_KEYS = {
    "accesskey",
    "accesstoken",
    "apikey",
    "auth",
    "authorization",
    "clientsecret",
    "cookie",
    "idtoken",
    "jwt",
    "key",
    "password",
    "passwd",
    "privatekey",
    "refreshtoken",
    "secret",
    "secretkey",
    "session",
    "sessionid",
    "sig",
    "signature",
    "token",
}


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sessions_dir():
    home = design_config.design_home()
    if home.is_symlink():
        raise ValueError("本机配置根目录是符号链接，拒绝创建任务会话目录。")
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    directory = home / "sessions"
    if directory.is_symlink():
        raise ValueError("任务会话目录是符号链接，拒绝访问目录外文件。")
    if directory.exists() and not directory.is_dir():
        raise ValueError("任务会话目录路径不是目录。")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(str(directory), 0o700)
    resolved_home = home.resolve()
    resolved_directory = directory.resolve()
    if os.path.commonpath([str(resolved_home), str(resolved_directory)]) != str(resolved_home):
        raise ValueError("任务会话目录越出了本机配置根目录。")
    return directory


@contextmanager
def _session_lock():
    directory = _sessions_dir()
    lock_path = directory / ".lock"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(lock_path), flags, 0o600)
    except OSError as exc:
        raise ValueError("无法安全打开任务会话锁文件。") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("任务会话锁文件不是普通文件。")
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield directory
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _session_path(directory, session_id):
    value = str(session_id or "")
    if not SESSION_ID_PATTERN.fullmatch(value):
        raise ValueError("任务会话 ID 格式无效。")
    path = directory / (value + ".json")
    if path.is_symlink():
        raise ValueError("任务会话文件是符号链接，拒绝读取或覆盖。")
    return path


def _validate_session(session, session_id):
    if not isinstance(session, dict):
        raise ValueError("任务会话文件格式无效。")
    if session.get("version") != 1 or session.get("session_id") != session_id:
        raise ValueError("任务会话版本或 ID 不匹配。")
    if session.get("platform") != "lanhu":
        raise ValueError("任务会话平台不受支持。")
    if session.get("status") not in SESSION_STATUSES:
        raise ValueError("任务会话状态无效。")
    if session.get("stage") not in SESSION_STAGES:
        raise ValueError("任务会话阶段无效。")
    account_id = session.get("account_id")
    if account_id is not None:
        if not isinstance(account_id, str):
            raise ValueError("任务会话账号字段无效。")
        if account_id != "legacy-default":
            design_config.validate_account_id(account_id)
    project_id = session.get("project_id")
    if project_id is not None:
        if not isinstance(project_id, str):
            raise ValueError("任务会话项目字段无效。")
        design_config.validate_project_id(project_id)
    if not isinstance(session.get("convert_to_webp"), bool):
        raise ValueError("任务会话 WebP 开关字段无效。")
    quality = session.get("webp_quality")
    if isinstance(quality, bool) or not isinstance(quality, int) or not 0 <= quality <= 100:
        raise ValueError("任务会话 WebP 质量必须是 0–100 的整数。")
    for field in ("design_url", "requirements_path", "group_name", "board_name"):
        value = session.get(field)
        if value is not None and not isinstance(value, str):
            raise ValueError("任务会话字段无效：%s" % field)
    if session.get("design_url") is not None:
        _validate_design_url(session["design_url"])
    if session.get("requirements_path") is not None:
        validate_requirements_path(session["requirements_path"], check_file=False)
    # 旧 HTTPS 地址不是本地文件；读取时忽略，待下次有效确认才写入新路径。
    session.pop("requirements_url", None)
    session.setdefault("requirements_path", None)
    for field in ("group_name", "board_name"):
        value = session.get(field)
        if value is not None and ((field == "group_name" and not value.strip()) or len(value) > 256):
            raise ValueError("任务会话字段无效：%s" % field)
    subpath = session.get("image_output_subpath")
    project_name = session.get("project_name")
    if project_name is not None and (not isinstance(project_name, str) or not project_name.strip() or len(project_name) > 80 or any(c in project_name for c in "\r\n\t")):
        raise ValueError("任务会话项目名称无效。")
    if subpath is not None and (
        not isinstance(subpath, str) or not subpath.startswith("/") or subpath.startswith("//")
        or ".." in subpath.split("/") or "\\" in subpath
    ):
        raise ValueError("任务会话图片目录无效。")
    if not isinstance(session.get("created_at"), str) or not isinstance(session.get("updated_at"), str):
        raise ValueError("任务会话时间字段无效。")
    return session


def _read_session(directory, session_id):
    path = _session_path(directory, session_id)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags)
    except FileNotFoundError:
        raise ValueError("未找到任务会话：%s" % session_id)
    except OSError as exc:
        raise ValueError("无法安全读取任务会话文件。") from exc
    with os.fdopen(fd, "r", encoding="utf-8") as handle:
        raw = handle.read(65537)
    if len(raw) > 65536:
        raise ValueError("任务会话文件超过安全大小限制。")
    try:
        session = json.loads(raw)
    except ValueError as exc:
        raise ValueError("任务会话 JSON 格式无效。") from exc
    return _validate_session(session, session_id)


def _write_session(directory, session):
    path = _session_path(directory, session["session_id"])
    fd, temporary = tempfile.mkstemp(prefix=".session-", dir=str(directory))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(session, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, str(path))
        os.chmod(str(path), 0o600)
        directory_fd = os.open(str(directory), os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _registered_account(account_id):
    accounts = {
        item["account_id"]: item
        for item in design_config.load_lanhu_accounts()
    }
    if account_id not in accounts:
        raise ValueError("未登记蓝湖账号：%s。" % account_id)
    return accounts[account_id]


def _registered_project(project_id):
    return design_config.resolve_android_project(project_id)


def _validate_design_url(value):
    url = str(value or "").strip()
    if not url or len(url) > 4096:
        raise ValueError("蓝湖设计稿链接不能为空，且长度不能超过 4096 个字符。")
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise ValueError("只接受不包含账号密码的 HTTPS 蓝湖链接。")
    if not any(host == suffix or host.endswith("." + suffix) for suffix in ("lanhuapp.com", "lanhu.com")):
        raise ValueError("当前产品仅支持 lanhuapp.com 或 lanhu.com 蓝湖链接。")
    query_values = [parsed.query]
    if parsed.fragment:
        fragment_query = parsed.fragment.split("?", 1)[1] if "?" in parsed.fragment else parsed.fragment
        query_values.append(fragment_query.split("#", 1)[0])
    for query in query_values:
        for key, _ in parse_qsl(query, keep_blank_values=True):
            normalized_key = re.sub(r"[^a-z0-9]", "", key.lower())
            if normalized_key in SENSITIVE_QUERY_KEYS or normalized_key.endswith(
                ("token", "secret", "cookie", "password", "key", "signature")
            ):
                raise ValueError("设计稿链接包含疑似凭据参数，请移除敏感参数后再保存。")
    return url


REQUIREMENTS_EXTENSIONS = frozenset((".pdf", ".doc", ".docx", ".md", ".markdown", ".txt"))


def validate_requirements_path(value, *, check_file=True):
    """验证本地需求文档路径；恢复历史任务时只验证格式，不提前读取正文。"""
    if not isinstance(value, str) or not value or len(value) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("请选择本地需求文档文件。")
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("需求文档必须是本地文件的绝对路径，不能使用网页链接。")
    if path.suffix.lower() not in REQUIREMENTS_EXTENSIONS:
        raise ValueError("需求文档仅支持 PDF、Word（.doc/.docx）、Markdown（.md/.markdown）或 TXT。")
    if not check_file:
        return str(path)
    try:
        path = path.resolve(strict=True)
        info = path.stat()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError("需求文档不存在或无法访问，请重新选择本地文件。") from exc
    if path.suffix.lower() not in REQUIREMENTS_EXTENSIONS or not stat.S_ISREG(info.st_mode):
        raise ValueError("请选择支持格式的普通文件，不能选择目录。")
    if not os.access(str(path), os.R_OK) or info.st_size == 0:
        raise ValueError("需求文档不可读或为空，请重新选择本地文件。")
    return str(path)


def _is_empty_draft(session):
    return (
        session.get("status") == "active"
        and session.get("stage") == "selecting"
        and not session.get("design_url")
        and not session.get("requirements_path")
        and not session.get("group_name")
        and not session.get("board_name")
    )


def _parse_updated_at(session):
    try:
        value = datetime.fromisoformat(session["updated_at"].replace("Z", "+00:00"))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def create_session(
    account_id=None,
    project_id=None,
    reuse_empty=False,
    convert_to_webp=True,
    webp_quality=100,
):
    if account_id is None:
        account_id = design_config.default_lanhu_account()
    if project_id is None:
        project_id = design_config.default_android_project()
    if account_id:
        _registered_account(account_id)
    if project_id:
        _registered_project(project_id)
    if not isinstance(reuse_empty, bool):
        raise ValueError("复用空白任务开关必须是布尔值。")
    if not isinstance(convert_to_webp, bool):
        raise ValueError("WebP 开关必须是布尔值。")
    if isinstance(webp_quality, bool) or not isinstance(webp_quality, int) or not 0 <= webp_quality <= 100:
        raise ValueError("WebP 质量必须是 0–100 的整数。")

    now = _now()
    now_datetime = datetime.now(timezone.utc)
    session_id = uuid4().hex
    session = {
        "version": 1,
        "session_id": session_id,
        "platform": "lanhu",
        "status": "active",
        "stage": "selecting",
        "account_id": account_id,
        "project_id": project_id,
        "design_url": None,
        "requirements_path": None,
        "group_name": None,
        "board_name": None,
        "convert_to_webp": convert_to_webp,
        "webp_quality": webp_quality,
        "created_at": now,
        "updated_at": now,
    }
    with _session_lock() as directory:
        reusable = []
        for path in directory.glob("*.json"):
            existing = _read_session(directory, path.stem)
            if not _is_empty_draft(existing):
                continue
            updated_at = _parse_updated_at(existing)
            if updated_at is not None and now_datetime - updated_at > EMPTY_DRAFT_TTL:
                existing["status"] = "cancelled"
                existing["updated_at"] = now
                _write_session(directory, existing)
                continue
            if existing["account_id"] != account_id or existing["project_id"] != project_id:
                continue
            if (
                reuse_empty
                and existing["convert_to_webp"] == convert_to_webp
                and existing["webp_quality"] == webp_quality
            ):
                reusable.append(existing)

        if reusable:
            reusable.sort(
                key=lambda item: (item["updated_at"], item["created_at"], item["session_id"]),
                reverse=True,
            )
            session_id = reusable[0]["session_id"]
            reusable[0]["updated_at"] = now
            _write_session(directory, reusable[0])
            for duplicate in reusable[1:]:
                duplicate["status"] = "cancelled"
                duplicate["updated_at"] = now
                _write_session(directory, duplicate)
        else:
            _write_session(directory, session)
    return show_session(session_id)


def update_session(session_id, updates, *, confirm_inputs=False, expected_session=None, before_confirm=None, creating_account=False, creating_project=False):
    changes = {}
    for field, value in updates.items():
        if field not in SESSION_FIELDS or value is None:
            continue
        if field == "account_id":
            if creating_account and confirm_inputs and before_confirm is not None:
                design_config.validate_account_id(value)
            else:
                _registered_account(value)
        elif field == "project_id":
            if creating_project and confirm_inputs and before_confirm is not None:
                design_config.validate_project_id(value)
            else:
                _registered_project(value)
        elif field == "project_name":
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 80 or any(c in value for c in "\r\n\t"):
                raise ValueError("Android 项目名称必须为不超过80字的单行文本。")
            value = value.strip()
        elif field == "requirements_path":
            value = validate_requirements_path(value)
        elif field == "design_url":
            value = _validate_design_url(value)
        elif field in ("group_name", "board_name"):
            value = str(value).strip()
            if (field == "group_name" and not value) or len(value) > 256:
                raise ValueError("%s 不能为空，且长度不能超过 256 个字符。" % field)
        elif field == "image_output_subpath":
            if not isinstance(value, str) or not value.startswith("/") or value.startswith("//") or ".." in value.split("/") or "\\" in value:
                raise ValueError("图片输出目录必须是项目内路径。")
        elif field == "convert_to_webp":
            if not isinstance(value, bool):
                raise ValueError("WebP 开关必须是布尔值。")
        elif field == "webp_quality":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
                raise ValueError("WebP 质量必须是 0–100 的整数。")
        elif field == "stage" and value not in SESSION_STAGES:
            raise ValueError("任务阶段无效。")
        changes[field] = value
    if not changes:
        raise ValueError("没有提供需要更新的任务会话字段。")

    with _session_lock() as directory:
        session = _read_session(directory, session_id)
        if session["status"] != "active":
            raise ValueError("任务会话已结束，不能继续修改。")
        if expected_session is not None and any(
            session.get(field) != expected_session.get(field)
            for field in (*SESSION_FIELDS, "status", "created_at", "updated_at")
        ):
            raise ValueError("当前任务已被其他操作修改，请关闭窗口并重新打开后确认。")
        input_fields_changed = any(
            field in changes and changes[field] != session.get(field)
            for field in TASK_INPUT_FIELDS
        )
        if confirm_inputs:
            candidate = {**session, **changes}
            required = ("account_id", "project_id", "design_url", "requirements_path", "group_name")
            if any(not candidate.get(field) for field in required) or candidate.get("board_name") is None:
                raise ValueError("任务输入尚未完整，不能进入已确认阶段。")
            changes["requirements_path"] = validate_requirements_path(candidate["requirements_path"])
            changes["stage"] = "inputs_confirmed"
        elif input_fields_changed:
            changes["stage"] = "selecting"
        elif changes.get("stage") == "inputs_confirmed":
            required = ("account_id", "project_id", "design_url", "requirements_path", "group_name")
            missing = [field for field in required if not session.get(field)]
            if session.get("board_name") is None:
                missing.append("board_name")
            if missing:
                raise ValueError("任务输入尚未完整，不能进入已确认阶段：%s。" % ", ".join(missing))
            validate_requirements_path(session["requirements_path"])
        if input_fields_changed:
            session.pop("scope_snapshot", None)
            session.pop("page_progress", None)
        session.update(changes)
        session["updated_at"] = _now()
        if confirm_inputs and before_confirm is not None:
            before_confirm()
            _registered_account(session["account_id"])
            _registered_project(session["project_id"])
        _write_session(directory, session)
    return show_session(session_id)

PAGE_STATUSES = ("pending", "in_progress", "partial", "existing", "implemented", "validated", "blocked", "reference")


def _require_active_inputs(session):
    if session["status"] != "active" or session["stage"] == "selecting" or not session.get("requirements_path"):
        raise ValueError("请先在配置窗口选择本地需求文档并确认任务。")
    validate_requirements_path(session["requirements_path"])


def pin_scope(session_id, scope, expected_session, *, accept_changes=False):
    """固化真实分组与画板版本，后续新增页面不能静默扩大范围。"""
    with _session_lock() as directory:
        session = _read_session(directory, session_id)
        _require_active_inputs(session)
        if any(session.get(key) != expected_session.get(key) for key in TASK_INPUT_FIELDS):
            raise ValueError("任务输入已变化，请重新读取范围。")
        if session.get("scope_snapshot") is None or accept_changes:
            previous = session.get("scope_snapshot")
            if previous != scope:
                progress = session.get("page_progress", {})
                old_screens = {item["id"]: item for item in (previous or {}).get("screens", [])}
                session["page_progress"] = {item["id"]: progress[item["id"]] for item in scope["screens"]
                                            if item["id"] in progress and old_screens.get(item["id"]) == item}
                session["scope_snapshot"] = scope
                session["updated_at"] = _now()
                if len(json.dumps(session, ensure_ascii=False).encode("utf-8")) > 60000:
                    raise ValueError("任务范围超过安全存储上限，请拆分开发范围。")
                _write_session(directory, session)
        return session


def record_page_progress(session_id, image_id, status, files=(), evidence=""):
    """记录人工核对结果及实际文件摘要，不按文件名推定已完成。"""
    if status not in PAGE_STATUSES or not isinstance(evidence, str) or len(evidence) > 2000:
        raise ValueError("页面进度或核验说明无效。")
    with _session_lock() as directory:
        session = _read_session(directory, session_id)
        _require_active_inputs(session)
        scope = session.get("scope_snapshot") or {}
        if image_id not in {item["id"] for item in scope.get("screens", [])}:
            raise ValueError("页面不在已核实开发范围内。")
        root = Path(_registered_project(session["project_id"])).resolve()
        records = []
        for value in files:
            path = Path(value)
            if path.is_absolute() or ".." in path.parts or not path.parts:
                raise ValueError("进度证据文件必须是项目内相对路径。")
            resolved = (root / path).resolve()
            if root not in resolved.parents or not resolved.is_file():
                raise ValueError("进度证据文件不存在或越出项目范围。")
            records.append({"path": path.as_posix(), "sha256": hashlib.sha256(resolved.read_bytes()).hexdigest()})
        if status in ("existing", "implemented", "validated") and (not records or not evidence.strip()):
            raise ValueError("完成状态必须提供实际源码文件及需求、入口、交互的核验说明。")
        if status == "reference" and not evidence.strip():
            raise ValueError("说明稿或状态变体必须说明对应的实际页面。")
        progress = session.setdefault("page_progress", {})
        progress[image_id] = {"status": status, "files": records, "evidence": evidence.strip(), "updated_at": _now()}
        session["updated_at"] = _now()
        if len(json.dumps(session, ensure_ascii=False).encode("utf-8")) > 60000:
            raise ValueError("任务进度超过安全存储上限。")
        _write_session(directory, session)
    return progress[image_id]


def close_session(session_id, status="completed"):
    if status not in ("completed", "cancelled"):
        raise ValueError("结束状态只能是 completed 或 cancelled。")
    with _session_lock() as directory:
        session = _read_session(directory, session_id)
        if session["status"] != "active":
            raise ValueError("任务会话已经结束。")
        session["status"] = status
        session["updated_at"] = _now()
        _write_session(directory, session)
    return session


def list_sessions(status=None, limit=20):
    if status is not None and status not in SESSION_STATUSES:
        raise ValueError("任务会话状态无效。")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("任务会话列表数量必须在 1–100 之间。")
    directory = design_config.design_home() / "sessions"
    if directory.is_symlink():
        raise ValueError("任务会话目录是符号链接，拒绝访问目录外文件。")
    if not directory.exists():
        return []
    with _session_lock() as directory:
        sessions = []
        for path in directory.glob("*.json"):
            session_id = path.stem
            session = _read_session(directory, session_id)
            if status is None or session["status"] == status:
                sessions.append(session)
    sessions.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
    return [
        {
            "session_id": item["session_id"],
            "status": item["status"],
            "stage": item["stage"],
            "account_id": item["account_id"],
            "project_id": item["project_id"],
            "group_name": item["group_name"],
            "board_name": item["board_name"],
            "updated_at": item["updated_at"],
        }
        for item in sessions[:limit]
    ]


def show_session(session_id):
    with _session_lock() as directory:
        session = dict(_read_session(directory, session_id))
    account = None
    if session["account_id"]:
        try:
            account = dict(_registered_account(session["account_id"]))
        except ValueError:
            account = {"account_id": session["account_id"], "registered": False}
        else:
            account["registered"] = True

    project = None
    if session["project_id"]:
        try:
            root = _registered_project(session["project_id"])
        except ValueError:
            project = {"project_id": session["project_id"], "registered": False}
        else:
            project = {
                "project_id": session["project_id"],
                "registered": True,
                "root": str(root),
                "image_output_dir": str(
                    root / "app" / "src" / "main" / "res" / "drawable-xxhdpi"
                ),
            }
    session["account"] = account
    session["project"] = project
    return session


def environment_status(limit=10):
    accounts = design_config.load_lanhu_accounts()
    projects = design_config.load_android_projects()
    return {
        "design_home": str(design_config.design_home()),
        "default_account": design_config.default_lanhu_account(),
        "accounts": accounts,
        "default_project": design_config.default_android_project(),
        "projects": [
            {
                **item,
                "image_output_dir": str(
                    Path(item["root"]) / "app" / "src" / "main" / "res" / "drawable-xxhdpi"
                ),
            }
            for item in projects
        ],
        "active_sessions": list_sessions(status="active", limit=limit),
    }


def _emit(value, stream=None):
    target = stream or sys.stdout
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True), file=target)


def main(argv=None):
    parser = argparse.ArgumentParser(description="管理 Design to Android 的本机任务会话，不修改 Codex 或 Android 项目配置。")
    subparsers = parser.add_subparsers(dest="action", required=True)

    subparsers.add_parser("status", help="只读查看账号、项目和活动任务会话。")

    start_parser = subparsers.add_parser("start", help="创建一个独立任务会话，默认读取本机默认账号和项目。")
    start_parser.add_argument("--account-id")
    start_parser.add_argument("--project-id")
    start_parser.add_argument(
        "--reuse-empty",
        action="store_true",
        help="复用同账号、项目和 WebP 设置的空白草稿，并取消重复草稿。",
    )
    start_parser.add_argument("--convert-to-webp", choices=("true", "false"), default="true")
    start_parser.add_argument("--webp-quality", type=int, default=100)

    list_parser = subparsers.add_parser("list", help="列出任务会话，不显示设计稿链接。")
    list_parser.add_argument("--status", choices=SESSION_STATUSES)
    list_parser.add_argument("--limit", type=int, default=20)

    show_parser = subparsers.add_parser("show", help="读取指定任务会话及当前派生路径。")
    show_parser.add_argument("--session-id", required=True)

    update_parser = subparsers.add_parser("update", help="只更新明确指定的任务会话字段。")
    update_parser.add_argument("--session-id", required=True)
    update_parser.add_argument("--account-id")
    update_parser.add_argument("--project-id")
    update_parser.add_argument("--design-url")
    update_parser.add_argument("--requirements-path")
    update_parser.add_argument("--group-name")
    update_parser.add_argument("--board-name")
    update_parser.add_argument("--convert-to-webp", choices=("true", "false"))
    update_parser.add_argument("--webp-quality", type=int)
    update_parser.add_argument("--stage", choices=SESSION_STAGES)

    progress_parser = subparsers.add_parser("progress", help="记录页面的实际实现与核验结果。")
    progress_parser.add_argument("--session-id", required=True)
    progress_parser.add_argument("--image-id", required=True)
    progress_parser.add_argument("--status", choices=PAGE_STATUSES, required=True)
    progress_parser.add_argument("--file", action="append", default=[])
    progress_parser.add_argument("--evidence", default="")

    close_parser = subparsers.add_parser("close", help="结束指定任务会话，不删除历史记录。")
    close_parser.add_argument("--session-id", required=True)
    close_parser.add_argument("--status", choices=("completed", "cancelled"), default="completed")

    args = parser.parse_args(argv)
    try:
        if args.action == "status":
            _emit(environment_status())
            return 0
        if args.action == "start":
            _emit(
                create_session(
                    args.account_id,
                    args.project_id,
                    reuse_empty=args.reuse_empty,
                    convert_to_webp=args.convert_to_webp == "true",
                    webp_quality=args.webp_quality,
                )
            )
            return 0
        if args.action == "list":
            _emit({"sessions": list_sessions(args.status, args.limit)})
            return 0
        if args.action == "show":
            _emit(show_session(args.session_id))
            return 0
        if args.action == "update":
            updates = {
                "account_id": args.account_id,
                "project_id": args.project_id,
                "design_url": args.design_url,
                "requirements_path": args.requirements_path,
                "group_name": args.group_name,
                "board_name": args.board_name,
                "convert_to_webp": (
                    None if args.convert_to_webp is None else args.convert_to_webp == "true"
                ),
                "webp_quality": args.webp_quality,
                "stage": args.stage,
            }
            _emit(update_session(args.session_id, updates))
            return 0
        if args.action == "progress":
            _emit(record_page_progress(args.session_id, args.image_id, args.status, args.file, args.evidence))
            return 0
        if args.action == "close":
            _emit(close_session(args.session_id, args.status))
            return 0
    except (OSError, RuntimeError, ValueError) as exc:
        _emit({"error": str(exc)}, sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
