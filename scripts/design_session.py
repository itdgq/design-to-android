#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Manage isolated, local Design to Android task sessions."""

import argparse
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
import fcntl
from functools import lru_cache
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
MAX_SESSION_BYTES = 65536
# 旧版本按缩进前的大小校验，允许在有限范围内读回旧文件并按紧凑格式核对。
MAX_LEGACY_SESSION_BYTES = 8 * MAX_SESSION_BYTES
SESSION_STATUSES = ("active", "completed", "cancelled")
SESSION_STAGES = (
    "selecting",
    "inputs_confirmed",
    "design_inspected",
    "assets_exported",
    "implementation_in_progress",
    "validated",
)
SCOPE_INPUT_FIELDS = ("account_id", "project_id", "design_url", "requirements_path", "group_name", "board_name")
DRAFT_OPTION_FIELDS = ("project_id", "convert_to_webp", "webp_quality")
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
    root = session.get("confirmed_project_root")
    if root is not None and (not isinstance(root, str) or not Path(root).is_absolute()):
        raise ValueError("任务会话已确认的项目根目录无效。")
    if "account_explicit" in session and not isinstance(session["account_explicit"], bool):
        raise ValueError("任务会话账号选择标记无效。")
    if "explicit_draft_options" in session:
        fields = session["explicit_draft_options"]
        if not isinstance(fields, list) or any(field not in DRAFT_OPTION_FIELDS for field in fields):
            raise ValueError("任务会话的草稿选项记录无效。")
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
    snapshot = session.get("scope_snapshot")
    if snapshot is not None:
        screens = snapshot.get("screens") if isinstance(snapshot, dict) else None
        if not isinstance(screens, list) or any(
            not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in screens
        ):
            raise ValueError("任务会话的画板范围无效。")
    progress = session.get("page_progress", {})
    if not isinstance(progress, dict) or any(
        not isinstance(item, dict) or item.get("status") not in PAGE_STATUSES for item in progress.values()
    ):
        raise ValueError("任务会话的页面进度无效。")
    if not isinstance(session.get("created_at"), str) or not isinstance(session.get("updated_at"), str):
        raise ValueError("任务会话时间字段无效。")
    return session


def _session_bytes(session):
    data = json.dumps(session, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_SESSION_BYTES:
        raise ValueError("任务会话超过存储上限，请拆分开发范围。")
    return data


def _read_session(directory, session_id):
    path = _session_path(directory, session_id)
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags)
    except FileNotFoundError:
        raise ValueError("未找到任务会话：%s" % session_id)
    except OSError as exc:
        raise ValueError("无法安全读取任务会话文件。") from exc
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("任务会话文件不是普通文件。")
        raw = handle.read(MAX_LEGACY_SESSION_BYTES + 1)
    if len(raw) > MAX_LEGACY_SESSION_BYTES:
        raise ValueError("任务会话文件超过安全大小限制。")
    try:
        session = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("任务会话 JSON 格式无效。") from exc
    session = _validate_session(session, session_id)
    if len(raw) > MAX_SESSION_BYTES:
        _session_bytes(session)
    return session


def _readable_sessions(directory):
    for path in directory.glob("*.json"):
        try:
            session = _read_session(directory, path.stem)
        except (OSError, ValueError, RecursionError) as exc:
            print("已跳过异常任务文件 %s：%s" % (path.name, exc), file=sys.stderr)
            continue
        yield session


def _write_session(directory, session):
    path = _session_path(directory, session["session_id"])
    data = _session_bytes(session)
    fd, temporary = tempfile.mkstemp(prefix=".session-", dir=str(directory))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        design_config.replace_config_file(temporary, path)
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


def require_current_project_root(session):
    root = _registered_project(session["project_id"])
    if str(root) != session.get("confirmed_project_root"):
        raise ValueError("项目根目录已变化或旧任务缺少目录记录，请在配置窗口重新确认目标工程。")
    return root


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


def _document_revision(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@lru_cache(maxsize=8)
def _hash_document(path, revision):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
        if _document_revision(os.fstat(handle.fileno())) != revision:
            raise ValueError("需求文件正在修改，请在保存后重试。")
    return digest.hexdigest()


def _requirements_digest(value):
    path = Path(validate_requirements_path(value))
    return _hash_document(path, _document_revision(path.stat()))


def requirements_status(session):
    try:
        current = _requirements_digest(session.get("requirements_path"))
    except (ValueError, OSError):
        return "unavailable"
    saved = session.get("requirements_sha256")
    if not saved:
        return "unverified"
    return "current" if current == saved else "changed"


def require_current_requirements(session):
    status = requirements_status(session)
    if status == "unavailable":
        raise ValueError("本地需求文档不可用，请在配置窗口重新选择文件并确认。")
    if status != "current":
        raise ValueError("需求文档已变化或旧任务缺少摘要，请在配置窗口重新确认并复核页面进度。")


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


def explicit_draft_options(session):
    # 旧草稿没有记录选项来源，优先保留它保存的工程和导出值。
    fields = session.get("explicit_draft_options", DRAFT_OPTION_FIELDS)
    return {key: session[key] for key in fields if session.get(key) is not None}


def create_session(
    account_id=None,
    project_id=None,
    reuse_empty=False,
    convert_to_webp=None,
    webp_quality=None,
):
    account_explicit = account_id is not None
    requested = {"project_id": project_id, "convert_to_webp": convert_to_webp, "webp_quality": webp_quality}
    explicit_options = {key for key, value in requested.items() if value is not None}
    if account_id is None:
        account_id = design_config.default_lanhu_account()
    if project_id is None:
        project_id = design_config.default_android_project()
    if convert_to_webp is None:
        convert_to_webp = True
    if webp_quality is None:
        webp_quality = 100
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
        "account_explicit": account_explicit,
        "explicit_draft_options": sorted(explicit_options),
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
        for existing in _readable_sessions(directory):
            if not _is_empty_draft(existing):
                continue
            updated_at = _parse_updated_at(existing)
            if updated_at is not None and now_datetime - updated_at > EMPTY_DRAFT_TTL:
                existing["status"] = "cancelled"
                existing["updated_at"] = now
                _write_session(directory, existing)
                continue
            if (
                reuse_empty
                and all(existing[key] == session[key] for key in ("account_id", *DRAFT_OPTION_FIELDS))
                and (account_id is None or existing.get("account_explicit", True) == account_explicit)
                and explicit_draft_options(existing).keys() == explicit_options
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


def update_session(session_id, updates, *, confirm_inputs=False, expected_session=None, expected_project_root=None,
                   before_confirm=None, creating_account=False, creating_project=False):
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
        if expected_session is not None:
            expected = dict(expected_session)
            if "stage_before_project_review" in expected:
                expected["stage"] = expected["stage_before_project_review"]
            if any(session.get(field) != expected.get(field)
                   for field in (*SESSION_FIELDS, "status", "created_at", "updated_at", "requirements_sha256",
                                 "confirmed_project_root", "account_explicit", "explicit_draft_options")):
                raise ValueError("当前任务已被其他操作修改，请关闭窗口并重新打开后确认。")
        changed_inputs = {field for field in TASK_INPUT_FIELDS
                          if field in changes and changes[field] != session.get(field)}
        if "account_id" in changes:
            changes["account_explicit"] = True
        specified = changes.keys() & DRAFT_OPTION_FIELDS
        if specified:
            changes["explicit_draft_options"] = sorted(specified.union(explicit_draft_options(session)))
        scope_changed = bool(changed_inputs.intersection(SCOPE_INPUT_FIELDS))
        if confirm_inputs:
            changes["stage"] = "inputs_confirmed"
        elif changed_inputs:
            changes["stage"] = "selecting"
        review_pages = False
        if changes.get("stage") == "inputs_confirmed":
            candidate = {**session, **changes}
            required = ("account_id", "project_id", "design_url", "requirements_path", "group_name")
            if any(not candidate.get(field) for field in required) or candidate.get("board_name") is None:
                raise ValueError("任务输入尚未完整，不能进入已确认阶段。")
            root = expected_project_root
            if root is None:
                if ("project_id" not in changed_inputs and
                        (session.get("confirmed_project_root") or session["stage"] != "selecting" or "scope_snapshot" in session)):
                    root = str(require_current_project_root(session))
                else:
                    root = str(_registered_project(candidate["project_id"]))
            changes["confirmed_project_root"] = root
            changes["requirements_path"] = validate_requirements_path(candidate["requirements_path"])
            digest = _requirements_digest(changes["requirements_path"])
            needs_review = root != session.get("confirmed_project_root") or digest != session.get("requirements_sha256")
            if needs_review and not scope_changed:
                for record in session.get("page_progress", {}).values():
                    record.setdefault("status_before_review", record["status"])
                    record["status"] = "pending"
                    review_pages = True
            changes["requirements_sha256"] = digest
        elif "stage" in changes and changes["stage"] != "selecting":
            require_current_project_root(session)
        if "project_id" in changed_inputs:
            session.pop("confirmed_project_root", None)
        if scope_changed:
            session.pop("scope_snapshot", None)
            session.pop("page_progress", None)
        session.update(changes)
        session["updated_at"] = _now()
        has_callback = confirm_inputs and before_confirm is not None
        with design_config.confirmation_transaction() if has_callback else nullcontext():
            if has_callback:
                before_confirm()
                _registered_account(session["account_id"])
            if changes.get("stage") == "inputs_confirmed":
                require_current_project_root(session)
            _write_session(directory, session)
    result = show_session(session_id, check_requirements=False)
    if review_pages:
        result["review_pages"] = True
    return result

PAGE_STATUSES = ("pending", "in_progress", "partial", "existing", "implemented", "validated", "blocked", "reference")


def _require_active_inputs(session):
    if session["status"] != "active" or session["stage"] == "selecting" or not session.get("requirements_path"):
        raise ValueError("请先在配置窗口选择本地需求文档并确认任务。")
    require_current_requirements(session)
    return require_current_project_root(session)


def pin_scope(session_id, scope, expected_session, *, accept_changes=False):
    """固化真实分组与画板版本，后续新增页面不能静默扩大范围。"""
    with _session_lock() as directory:
        session = _read_session(directory, session_id)
        _require_active_inputs(session)
        if any(session.get(key) != expected_session.get(key)
               for key in (*TASK_INPUT_FIELDS, "requirements_sha256", "confirmed_project_root")):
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
                _write_session(directory, session)
        return session


def record_page_progress(session_id, image_id, status, files=(), evidence=""):
    """记录人工核对结果及实际文件摘要，不按文件名推定已完成。"""
    if status not in PAGE_STATUSES or not isinstance(evidence, str) or len(evidence) > 2000:
        raise ValueError("页面进度或核验说明无效。")
    with _session_lock() as directory:
        session = _read_session(directory, session_id)
        root = _require_active_inputs(session)
        scope = session.get("scope_snapshot") or {}
        if image_id not in {item["id"] for item in scope.get("screens", [])}:
            raise ValueError("页面不在已核实开发范围内。")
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
        _write_session(directory, session)
    return progress[image_id]


def close_session(session_id, status="completed"):
    if status not in ("completed", "cancelled"):
        raise ValueError("结束状态只能是 completed 或 cancelled。")
    with _session_lock() as directory:
        session = _read_session(directory, session_id)
        if session["status"] != "active":
            raise ValueError("任务会话已经结束。")
        if status == "completed" and session.get("scope_snapshot") is not None:
            _require_active_inputs(session)
            finished = {"existing", "implemented", "validated", "reference"}
            labels = {"pending": "待处理", "partial": "部分完成", "in_progress": "开发中", "blocked": "阻塞"}
            progress = session.get("page_progress", {})
            remaining = []
            for screen in session["scope_snapshot"]["screens"]:
                record = progress.get(screen["id"], {})
                page_status = record.get("status")
                if page_status not in finished:
                    label = "待复核" if "status_before_review" in record else labels.get(page_status, "未记录")
                    remaining.append("%s（%s）" % (screen.get("name") or screen["id"], label))
            if remaining:
                raise ValueError("以下页面尚未完成或仍待复核：" + "、".join(remaining))
        elif status == "completed" and session["stage"] != "selecting" and session.get("requirements_path"):
            _require_active_inputs(session)
        session["status"] = status
        session["updated_at"] = _now()
        _write_session(directory, session)
    return session


def _display_project_root(project_id):
    if project_id:
        try:
            return _registered_project(project_id)
        except ValueError:
            pass
    return None


def _apply_project_review(session, root):
    """仅更新展示快照；目录未确认的活动任务须重新进入选择阶段。"""
    pinned = session.get("confirmed_project_root")
    if session["stage"] == "selecting" and not pinned:
        return
    if root is None:
        status = "unavailable"
    elif not pinned:
        status = "unverified"
    else:
        status = "current" if str(root) == pinned else "changed"
    session["project_root_status"] = status
    if status != "current" and session["status"] == "active" and session["stage"] != "selecting":
        session["stage_before_project_review"] = session["stage"]
        session["stage"] = "selecting"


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
        for session in _readable_sessions(directory):
            if status is None or session["status"] == status:
                sessions.append(session)
    sessions.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
    summaries = []
    roots = {}
    for item in sessions[:limit]:
        if item["status"] == "active" and item["stage"] != "selecting":
            project_id = item["project_id"]
            if project_id not in roots:
                roots[project_id] = _display_project_root(project_id)
            _apply_project_review(item, roots[project_id])
        summaries.append({key: item[key] for key in (
            "session_id", "status", "stage", "account_id", "project_id", "group_name", "board_name", "updated_at"
        )})
    return summaries


def show_session(session_id, *, check_requirements=True):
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

    if check_requirements and session["status"] == "active" and session["stage"] != "selecting":
        session["requirements_status"] = requirements_status(session)
    root = _display_project_root(session["project_id"])
    _apply_project_review(session, root)
    project = None
    if session["project_id"]:
        project = {"project_id": session["project_id"], "registered": root is not None}
        if root is not None:
            project["root"] = str(root)
            if session.get("project_root_status") in (None, "current"):
                project["image_output_dir"] = str(root / design_config.session_save_dir(session))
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
        help="复用账号、项目及 WebP 选项取值和指定方式都相同的空白草稿，并取消等价重复项。",
    )
    start_parser.add_argument("--convert-to-webp", choices=("true", "false"))
    start_parser.add_argument("--webp-quality", type=int)

    list_parser = subparsers.add_parser("list", help="列出任务会话，不显示设计稿链接。")
    list_parser.add_argument("--status", choices=SESSION_STATUSES)
    list_parser.add_argument("--limit", type=int, default=20)

    show_parser = subparsers.add_parser("show", help="读取指定任务会话及当前派生路径。")
    show_parser.add_argument("--session-id", required=True)
    show_parser.add_argument("--metadata-only", action="store_true", help="仅读取任务元数据，不计算需求文件摘要。")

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
                    convert_to_webp=None if args.convert_to_webp is None else args.convert_to_webp == "true",
                    webp_quality=args.webp_quality,
                )
            )
            return 0
        if args.action == "list":
            _emit({"sessions": list_sessions(args.status, args.limit)})
            return 0
        if args.action == "show":
            _emit(show_session(args.session_id, check_requirements=not args.metadata_only))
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
