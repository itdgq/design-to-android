"""Local, per-user configuration for Design to Android.

Only non-secret account labels and Android project paths are stored in JSON.
Lanhu Cookie values are kept in separate permission-restricted files.
"""

from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import json
import os
import re
import stat
import tempfile
from pathlib import Path


DEFAULT_IMAGE_SUBPATH = "/app/src/main/res/drawable-xxhdpi"


def session_save_dir(session):
    subpath = session.get("image_output_subpath") or DEFAULT_IMAGE_SUBPATH
    return Path(subpath.lstrip("/")).as_posix()


def design_home():
    configured = os.environ.get("DESIGN_TO_ANDROID_HOME")
    return Path(configured).expanduser() if configured else Path.home() / ".design-to-android"


def preferences_path():
    home = design_home()
    path = home / "form-defaults.json"
    if home.is_symlink() or path.is_symlink():
        raise ValueError("表单默认配置路径是符号链接，拒绝读写。")
    return path


def accounts_file():
    return design_home() / "providers" / "lanhu" / "accounts.json"


def projects_file():
    return design_home() / "projects" / "projects.json"


def parse_codex_toml(text):
    try:
        import tomllib
    except ImportError:  # macOS 系统 Python 3.9
        try:
            import tomli as tomllib
        except ImportError:
            try:
                from pip._vendor import tomli as tomllib
            except ImportError as exc:
                raise ValueError("读取 Codex 配置需要 tomli 或 Python 3.11 及以上版本。") from exc
    try:
        return tomllib.loads(text)
    except ValueError as exc:
        raise ValueError("Codex 配置文件不是有效的 TOML。") from exc


def lanhu_mcp_entry(config, repo_root):
    servers = config.get("mcp_servers")
    entry = servers.get("lanhu_design") if isinstance(servers, dict) else None
    args = entry.get("args") if isinstance(entry, dict) else None
    if not isinstance(args, list) or str(repo_root / "providers" / "lanhu" / "bridge.py") not in args:
        raise ValueError("无法确认本机 lanhu_design MCP 属于当前工具。")
    if not isinstance(entry.get("env", {}), dict):
        raise ValueError("蓝湖 MCP 的环境变量配置无效。")
    return entry


def installed_lanhu_mcp_allowlist():
    home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config = parse_codex_toml((home / "config.toml").read_text(encoding="utf-8"))
    entry = lanhu_mcp_entry(config, Path(__file__).resolve().parent)
    roots = entry.get("env", {}).get("LANHU_ALLOWED_PROJECT_ROOTS")
    if not isinstance(roots, str):
        raise ValueError("无法读取蓝湖 MCP 的项目允许路径。")
    return roots


def legacy_cookie_file():
    configured = os.environ.get("LANHU_COOKIE_FILE")
    return Path(configured).expanduser() if configured else Path.home() / ".lanhu" / "cookie"


def _read_json(path, default):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        raise ValueError("无法读取本机 Design to Android 配置文件：%s" % path) from exc
    if not isinstance(value, dict):
        raise ValueError("本机 Design to Android 配置格式无效：%s" % path)
    return value


_confirmation_undo = ContextVar("confirmation_undo", default=None)


@contextmanager
def confirmation_transaction():
    """在任务锁内提交本机配置，写入失败时逆序恢复本次替换的文件。"""
    with ExitStack() as undo:
        token = _confirmation_undo.set(undo)
        try:
            yield
            undo.pop_all()
        finally:
            _confirmation_undo.reset(token)


def write_config_bytes(path, data, mode):
    fd, temporary = tempfile.mkstemp(prefix=".config-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        replace_config_file(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def replace_config_file(temporary, path):
    undo = _confirmation_undo.get()
    if undo is None:
        os.replace(temporary, path)
        return
    path = Path(path)
    if path.is_symlink():
        raise ValueError("确认配置文件是符号链接，拒绝覆盖。")
    try:
        with path.open("rb") as handle:
            original = handle.read()
            mode = stat.S_IMODE(os.fstat(handle.fileno()).st_mode)
    except FileNotFoundError:
        original = None
    installed = os.stat(temporary)

    def restore():
        # 其他程序可能已更新同一配置，不能用旧快照覆盖它的写入。
        current = path.lstat()
        if (not os.path.samestat(current, installed) or current.st_size != installed.st_size
                or current.st_mtime_ns != installed.st_mtime_ns):
            raise RuntimeError("配置已被其他操作修改，无法自动恢复：" + str(path))
        if original is None:
            path.unlink()
        else:
            write_config_bytes(path, original, mode)

    os.replace(temporary, path)
    undo.callback(restore)


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(str(path.parent), 0o700)
    except OSError:
        pass
    fd, temporary = tempfile.mkstemp(prefix=".%s-" % path.name, dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        replace_config_file(temporary, path)
        os.chmod(str(path), 0o600)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def validate_account_id(value):
    account_id = str(value or "").strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", account_id):
        raise ValueError("账号 ID 只能使用小写字母、数字、下划线和连字符，且必须以字母或数字开头。")
    if account_id == "legacy-default":
        raise ValueError("legacy-default 是旧版 Cookie 兼容账号名，不能用于新账号。")
    return account_id


def validate_project_id(value):
    project_id = str(value or "").strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", project_id):
        raise ValueError("项目别名只能使用小写字母、数字、下划线和连字符，且必须以字母或数字开头。")
    return project_id


def load_lanhu_accounts():
    data = _read_json(accounts_file(), {"version": 1, "default_account": None, "accounts": {}})
    raw_accounts = data.get("accounts", {})
    if not isinstance(raw_accounts, dict):
        raise ValueError("蓝湖账号注册表格式无效。")
    effective_default = default_lanhu_account()
    result = []
    for account_id, item in sorted(raw_accounts.items()):
        try:
            account_id = validate_account_id(account_id)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        account_dir = design_home() / "providers" / "lanhu" / "accounts" / account_id
        cookie_path = account_dir / "cookie"
        result.append({
            "account_id": account_id,
            "label": str(item.get("label") or account_id),
            "is_default": account_id == effective_default,
            "cookie_configured": cookie_path.is_file(),
            "legacy": False,
        })
    legacy_path = legacy_cookie_file()
    if legacy_path.is_file() and not any(item["account_id"] == "legacy-default" for item in result):
        result.append({
            "account_id": "legacy-default",
            "label": "旧版默认账号",
            "is_default": effective_default == "legacy-default",
            "cookie_configured": True,
            "legacy": True,
        })
    return result


def default_lanhu_account():
    data = _read_json(accounts_file(), {"version": 1, "default_account": None, "accounts": {}})
    selected = data.get("default_account")
    accounts = data.get("accounts", {})
    if isinstance(selected, str) and isinstance(accounts, dict) and selected in accounts:
        return selected
    if isinstance(accounts, dict) and len(accounts) == 1:
        return next(iter(accounts))
    if legacy_cookie_file().is_file():
        return "legacy-default"
    return None


def lanhu_cookie_path(account_id=None):
    selected = account_id or default_lanhu_account()
    if not selected:
        raise ValueError("尚未选择蓝湖账号。请先使用 scripts/import_cookie.py 添加账号。")
    if selected == "legacy-default":
        path = legacy_cookie_file()
        if not path.is_file():
            raise ValueError("旧版蓝湖 Cookie 不存在，请重新导入账号凭据。")
        return path
    selected = validate_account_id(selected)
    data = _read_json(accounts_file(), {"version": 1, "default_account": None, "accounts": {}})
    accounts = data.get("accounts", {})
    if not isinstance(accounts, dict) or selected not in accounts:
        raise ValueError("未登记蓝湖账号：%s。请先在本机导入该账号。" % selected)
    accounts_root = design_home() / "providers" / "lanhu" / "accounts"
    account_dir = accounts_root / selected
    if account_dir.is_symlink():
        raise ValueError("蓝湖账号目录是符号链接，拒绝读取目录外凭据。")
    resolved_dir = account_dir.resolve()
    if os.path.commonpath([str(accounts_root.resolve()), str(resolved_dir)]) != str(accounts_root.resolve()):
        raise ValueError("蓝湖账号目录越出了本机凭据目录。")
    return account_dir / "cookie"


def register_lanhu_account(account_id, label=None, set_default=False):
    account_id = validate_account_id(account_id)
    path = accounts_file()
    data = _read_json(path, {"version": 1, "default_account": None, "accounts": {}})
    accounts = data.setdefault("accounts", {})
    if not isinstance(accounts, dict):
        raise ValueError("蓝湖账号注册表格式无效。")
    account_dir = design_home() / "providers" / "lanhu" / "accounts" / account_id
    if account_dir.is_symlink():
        raise ValueError("蓝湖账号目录是符号链接，拒绝写入目录外凭据。")
    clean_label = re.sub(r"[\r\n\t]+", " ", str(label or account_id)).strip()[:80] or account_id
    accounts[account_id] = {"label": clean_label}
    if set_default or not data.get("default_account"):
        data["default_account"] = account_id
    _write_json(path, data)
    cookie_dir = account_dir
    cookie_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(str(cookie_dir), 0o700)
    except OSError:
        pass
    return cookie_dir / "cookie"


def set_default_lanhu_account(account_id):
    account_id = str(account_id or "").strip()
    if account_id == "legacy-default":
        if not legacy_cookie_file().is_file():
            raise ValueError("旧版蓝湖 Cookie 不存在。")
        data = _read_json(accounts_file(), {"version": 1, "default_account": None, "accounts": {}})
    else:
        account_id = validate_account_id(account_id)
        data = _read_json(accounts_file(), {"version": 1, "default_account": None, "accounts": {}})
        if account_id not in data.get("accounts", {}):
            raise ValueError("未登记蓝湖账号：%s" % account_id)
    data["default_account"] = account_id
    _write_json(accounts_file(), data)


def remove_lanhu_account(account_id):
    account_id = validate_account_id(account_id)
    path = accounts_file()
    data = _read_json(path, {"version": 1, "default_account": None, "accounts": {}})
    accounts = data.get("accounts", {})
    if account_id not in accounts:
        raise ValueError("未登记蓝湖账号：%s" % account_id)
    if data.get("default_account") == account_id:
        raise ValueError("当前默认账号不能直接删除，请先切换默认账号。")
    cookie_dir = design_home() / "providers" / "lanhu" / "accounts" / account_id
    if cookie_dir.is_symlink():
        raise ValueError("蓝湖账号目录是符号链接，拒绝删除目录外内容。")
    del accounts[account_id]
    _write_json(path, data)
    return cookie_dir


def load_android_projects():
    data = _read_json(projects_file(), {"version": 1, "default_project": None, "projects": {}})
    projects = data.get("projects", {})
    if not isinstance(projects, dict):
        raise ValueError("Android 项目注册表格式无效。")
    effective_default = default_android_project()
    result = []
    for project_id, item in sorted(projects.items()):
        try:
            project_id = validate_project_id(project_id)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        root = str(item.get("root") or "")
        result.append({
            "project_id": project_id,
            "root": root,
            "is_default": project_id == effective_default,
            "exists": bool(root and Path(root).is_dir()),
        })
    return result


def default_android_project():
    data = _read_json(projects_file(), {"version": 1, "default_project": None, "projects": {}})
    selected = data.get("default_project")
    projects = data.get("projects", {})
    if isinstance(selected, str) and isinstance(projects, dict) and selected in projects:
        return selected
    if isinstance(projects, dict) and len(projects) == 1:
        only_project = next(iter(projects))
        item = projects.get(only_project)
        if isinstance(item, dict) and Path(str(item.get("root") or "")).is_dir():
            return only_project
    return None


def resolve_android_project(project_id):
    project_id = validate_project_id(project_id)
    data = _read_json(projects_file(), {"version": 1, "default_project": None, "projects": {}})
    item = data.get("projects", {}).get(project_id)
    if not isinstance(item, dict):
        raise ValueError("未登记 Android 项目：%s。请先使用 scripts/manage_projects.py 添加项目。" % project_id)
    root = Path(str(item.get("root") or "")).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("Android 项目目录不存在或不是绝对路径：%s" % root)
    return root.resolve()


def register_android_project(project_id, root, set_default=False):
    project_id = validate_project_id(project_id)
    path = Path(root).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("Android 项目根目录必须是已存在的绝对路径：%s" % root)
    resolved = path.resolve()
    registry = projects_file()
    data = _read_json(registry, {"version": 1, "default_project": None, "projects": {}})
    projects = data.setdefault("projects", {})
    if not isinstance(projects, dict):
        raise ValueError("Android 项目注册表格式无效。")
    projects[project_id] = {"root": str(resolved)}
    if set_default or not data.get("default_project"):
        data["default_project"] = project_id
    _write_json(registry, data)
    return resolved


def set_default_android_project(project_id):
    project_id = validate_project_id(project_id)
    data = _read_json(projects_file(), {"version": 1, "default_project": None, "projects": {}})
    if project_id not in data.get("projects", {}):
        raise ValueError("未登记 Android 项目：%s" % project_id)
    data["default_project"] = project_id
    _write_json(projects_file(), data)


def remove_project_preferences(project_id):
    """只清理该项目的表单记录；保留其他项目资料和 Android 目录。"""
    import fcntl

    path = preferences_path()
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(str(path.parent / ".form-defaults.lock"), flags, 0o600), "w") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        saved = _read_json(path, {})
        old_profiles = saved.get("project_profiles", {})
        profiles = dict(old_profiles) if isinstance(old_profiles, dict) else {}
        if project_id not in profiles and saved.get("project_id") != project_id:
            return
        profiles.pop(project_id, None)
        if saved.get("project_id") == project_id:
            fallback = default_android_project()
            current = profiles.get(fallback, {})
            saved = dict(current) if isinstance(current, dict) else {}
        saved["project_profiles"] = profiles
        _write_json(path, saved)


def remove_android_project(project_id, *, allow_default=False):
    project_id = validate_project_id(project_id)
    path = projects_file()
    data = _read_json(path, {"version": 1, "default_project": None, "projects": {}})
    projects = data.get("projects", {})
    if project_id not in projects:
        raise ValueError("未登记 Android 项目：%s" % project_id)
    if data.get("default_project") == project_id:
        if not allow_default:
            raise ValueError("当前默认项目不能直接删除，请先切换默认项目。")
        data["default_project"] = next((key for key in sorted(projects) if key != project_id), None)
    removed = projects.pop(project_id)
    _write_json(path, data)
    return str(removed.get("root") or "")