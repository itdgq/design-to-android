#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install Design to Android Codex skills and register the current Lanhu MCP server on macOS."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import design_config


SERVER_NAME = "lanhu_design"
SKILL_SPECS = ("design",)
DEFAULTS_FILENAME = "design-android-defaults.conf"
LEGACY_DEFAULTS_FILENAME = "lanhu-android-design-defaults.conf"
PILLOW_VERSION = "11.2.1"


def _toml_string(value):
    return json.dumps(str(value), ensure_ascii=False)


def _codex_home():
    configured = os.environ.get("CODEX_HOME")
    return Path(configured).expanduser() if configured else Path.home() / ".codex"


def _skill_frontmatter_name(path):
    skill_file = path / "SKILL.md"
    if not skill_file.is_file():
        return "", ""
    text = skill_file.read_text(encoding="utf-8")
    match = re.search(r"(?m)^name:\s*(.+?)\s*$", text)
    return (match.group(1).strip() if match else ""), text


def _is_managed_design_skill(path):
    name, text = _skill_frontmatter_name(path)
    return (
        name == "design"
        and "<!-- managed-by: design-to-android -->" in text
        and "lanhu_design" in text
    )


def _is_legacy_lanhu_alias(path):
    name, text = _skill_frontmatter_name(path)
    return (
        name == "lanhu"
        and "lanhu_design" in text
        and (
            "Lanhu Compatibility Alias" in text
            or "Lanhu Android Design" in text
            or "Backward-compatible alias" in text
        )
    )


def _is_legacy_lanhu_skill(path):
    name, text = _skill_frontmatter_name(path)
    return (
        name == "lanhu-android-design"
        and "lanhu_design" in text
        and ("Lanhu to Android XML" in text or "Lanhu Android Design" in text)
    )


def _remove_obsolete_skill_copies(dry_run):
    skills_root = Path.home() / ".agents" / "skills"
    if not skills_root.is_dir():
        return

    for path in sorted(skills_root.iterdir()):
        name = path.name
        if name.startswith("design.backup-"):
            recognize = _is_managed_design_skill
        elif name == "lanhu" or name.startswith("lanhu.backup-"):
            recognize = _is_legacy_lanhu_alias
        elif name == "lanhu-android-design" or name.startswith("lanhu-android-design.backup-"):
            recognize = _is_legacy_lanhu_skill
        else:
            continue

        if path.is_symlink():
            raise RuntimeError("Refusing to remove a symlink at obsolete Skill path: %s" % path)
        if not path.is_dir():
            raise RuntimeError("Refusing to remove a non-directory at obsolete Skill path: %s" % path)

        if not recognize(path):
            raise RuntimeError("Refusing to remove an unrecognized Skill or backup at %s" % path)
        if dry_run:
            print("DRY RUN: remove obsolete Skill/backup without retaining a copy: %s" % path)
        else:
            shutil.rmtree(path)
            print("Removed obsolete Skill/backup: %s" % path)


def _install_skill(repo_root, skill_name, dry_run):
    source = (repo_root / "skills" / skill_name).resolve()
    source_skill = source / "SKILL.md"
    source_agents = source / "AGENTS.md"
    if not source_skill.is_file() or not source_agents.is_file():
        raise RuntimeError("Skill source is incomplete: expected skills/%s/SKILL.md and AGENTS.md" % skill_name)

    source_text = source_skill.read_text(encoding="utf-8")
    if not re.search(r"(?m)^name:\s*%s\s*$" % re.escape(skill_name), source_text):
        raise RuntimeError("Skill frontmatter name does not match its directory: %s" % source)

    destination = Path.home() / ".agents" / "skills" / skill_name
    if destination.is_symlink():
        if destination.exists() and destination.samefile(source):
            print("$%s Skill is already linked: %s -> %s" % (skill_name, destination, source))
            return destination
        raise RuntimeError("Refusing to replace a skill link pointing elsewhere: %s -> %s" % (
            destination, destination.readlink(),
        ))

    migrating = destination.exists()
    if migrating:
        if not destination.is_dir():
            raise RuntimeError("Refusing to replace a non-directory at %s" % destination)
        resolved_destination = destination.resolve()
        if resolved_destination == source or resolved_destination in source.parents:
            raise RuntimeError("Refusing to replace the directory containing the skill source: %s" % destination)
        existing_skill = destination / "SKILL.md"
        existing_text = existing_skill.read_text(encoding="utf-8") if existing_skill.is_file() else ""
        managed = "<!-- managed-by: design-to-android -->" in existing_text
        if not managed:
            raise RuntimeError("Refusing to overwrite an unrelated skill at %s" % destination)

    if dry_run:
        action = "migrate the managed skill copy to a link" if migrating else "create the skill link"
        print("DRY RUN: %s: %s -> %s" % (action, destination, source))
        return destination

    if migrating:
        # Stage the old copy on the same filesystem so a failed link can be rolled back.
        staging = Path(tempfile.mkdtemp(prefix=".design-migration-", dir=destination.parent))
        old_copy = staging / skill_name
        try:
            destination.rename(old_copy)
        except OSError:
            staging.rmdir()
            raise
        try:
            destination.symlink_to(source, target_is_directory=True)
        except OSError:
            if not destination.exists() and not destination.is_symlink():
                old_copy.rename(destination)
                staging.rmdir()
            raise
        shutil.rmtree(staging)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.symlink_to(source, target_is_directory=True)
    return destination


def _install_skills(repo_root, dry_run):
    _remove_obsolete_skill_copies(dry_run)
    return [_install_skill(repo_root, skill_name, dry_run) for skill_name in SKILL_SPECS]


def _remove_config_backups(codex_home, dry_run):
    for path in sorted(codex_home.glob("config.toml.lanhu-backup-*")):
        if path.is_symlink() or not path.is_file():
            raise RuntimeError("Refusing to remove an unexpected MCP config backup path: %s" % path)
        if dry_run:
            print("DRY RUN: remove obsolete MCP config backup without retaining a copy: %s" % path)
        else:
            path.unlink()
            print("Removed obsolete MCP config backup: %s" % path)


def _install_defaults_template(codex_home, dry_run):
    target = codex_home / DEFAULTS_FILENAME
    legacy = codex_home / LEGACY_DEFAULTS_FILENAME
    if target.exists():
        print("Preserving existing defaults file for one-time project migration: %s" % target)
        return target

    if legacy.exists():
        if dry_run:
            print("DRY RUN: copy legacy defaults from %s to %s (keep the original)." % (legacy, target))
            return target
        codex_home.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy, target)
        try:
            target.chmod(0o600)
        except OSError:
            pass
        print("Migrated non-secret defaults from %s to %s; legacy file preserved." % (legacy, target))
        return target

    return None

def _legacy_default_project(codex_home):
    defaults = codex_home / DEFAULTS_FILENAME
    if not defaults.exists():
        defaults = codex_home / LEGACY_DEFAULTS_FILENAME
    if not defaults.is_file():
        return
    values = {}
    for line in defaults.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    raw_root = values.get("android_project_path", "")
    if values.get("android_project_path_default", "false").lower() != "true" or not raw_root:
        return
    root = Path(raw_root).expanduser()
    if not root.is_absolute() or not root.is_dir():
        print("Legacy default Android project is unavailable; it was not migrated.")
        return
    alias = re.sub(r"[^a-z0-9_-]+", "_", root.name.lower()).strip("_") or "android_project"
    root = root.resolve()
    if os.pathsep in str(root):
        print("Legacy default Android project path contains the allowlist separator; it was not migrated.")
        return
    return design_config.validate_project_id(alias), root


def _mcp_block(repo_root, python_executable, allowed_roots):
    roots = os.pathsep.join(str(path) for path in allowed_roots)
    lines = [
        "[mcp_servers.%s]" % SERVER_NAME,
        "command = %s" % _toml_string(python_executable),
        "args = [%s, %s, %s, %s]" % (
            _toml_string("-B"),
            _toml_string(str(repo_root / "providers" / "lanhu" / "bridge.py")),
            _toml_string("--mode"),
            _toml_string("mcp"),
        ),
        "cwd = %s" % _toml_string(str(repo_root)),
        "enabled = true",
        "startup_timeout_sec = 20",
        "tool_timeout_sec = 120",
        'default_tools_approval_mode = "writes"',
        "env = { LANHU_ALLOWED_PROJECT_ROOTS = %s }" % _toml_string(roots),
    ]
    return "\n".join(lines)


def _save_codex_config(path, original, updated):
    target = path.resolve()
    try:
        current = target.read_bytes()
        mode = target.stat().st_mode & 0o777
    except FileNotFoundError:
        current = b""
        mode = 0o600
    if current != original.encode("utf-8"):
        raise RuntimeError("Codex 配置在更新期间已变化，请重试。")
    target.parent.mkdir(parents=True, exist_ok=True)
    design_config.write_config_bytes(target, updated.encode("utf-8"), mode)


def _register_mcp(repo_root, python_executable, allowed_roots, config_path, dry_run):
    original = config_path.read_bytes().decode("utf-8") if config_path.exists() else ""
    config_text = original
    config = design_config.parse_codex_toml(original)
    servers = config.get("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError("Codex MCP 服务配置无效。")
    service = servers.get(SERVER_NAME)
    if service is not None:
        expected_script = str(repo_root / "providers" / "lanhu" / "bridge.py")
        args = service.get("args") if isinstance(service, dict) else None
        if not isinstance(args, list):
            raise RuntimeError("The existing lanhu_design MCP entry has no managed script.")
        entrypoint_updated = expected_script not in args
        if entrypoint_updated:
            legacy_root = repo_root.parent / "lanhu-design-bridge"
            candidates = (str(legacy_root / "lanhu_bridge.py"), str(legacy_root / "providers/lanhu/bridge.py"))
            legacy = next((value for value in candidates if value in args), None)
            section = _table_body(original, "mcp_servers." + SERVER_NAME)
            if legacy is None or section is None:
                raise RuntimeError("The existing lanhu_design MCP entry points to another installation.")
            start, end = section
            body = original[start:end].replace(legacy, expected_script).replace(str(legacy_root), str(repo_root))
            config_text = original[:start] + body + original[end:]
            service["args"] = [expected_script if arg == legacy else arg for arg in args]
            if service.get("cwd") == str(legacy_root):
                service["cwd"] = str(repo_root)
            if design_config.parse_codex_toml(config_text) != config:
                raise RuntimeError("Migrating the MCP entrypoint would change unrelated settings.")
        updated = _updated_allowlist(config_text, repo_root, allowed_roots, merge=True) if allowed_roots else config_text
        if dry_run:
            if entrypoint_updated:
                print("DRY RUN: would update the existing %s MCP entrypoint." % SERVER_NAME)
            if updated != config_text:
                print("DRY RUN: would merge requested paths into LANHU_ALLOWED_PROJECT_ROOTS in %s." % config_path)
        if updated == original:
            print("Existing %s MCP entry already authorizes all requested project roots; preserving it." % SERVER_NAME)
        elif not dry_run:
            _save_codex_config(config_path, original, updated)
            print("Updated the existing %s MCP entry." % SERVER_NAME)
        return config_path

    block = _mcp_block(repo_root, python_executable, allowed_roots)
    updated = config_text
    if updated and not updated.endswith("\n"):
        updated += "\n"
    if updated and not updated.endswith("\n\n"):
        updated += "\n"
    updated += block + "\n"
    design_config.parse_codex_toml(updated)
    if dry_run:
        print("DRY RUN: would append the following MCP entry to %s:\n%s" % (config_path, block))
        return config_path

    _save_codex_config(config_path, original, updated)
    return config_path


def _ensure_pillow(python_executable, dry_run):
    probe = (
        "from PIL import Image, features; import PIL; "
        "assert PIL.__version__ == %r, PIL.__version__; "
        "assert features.check('webp'), 'Pillow has no WebP encoder'; "
        "print(PIL.__version__)" % PILLOW_VERSION
    )
    current = subprocess.run(
        [python_executable, "-c", probe],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    if current.returncode == 0:
        print("Pillow %s with WebP support is already installed." % current.stdout.strip())
        return
    command = [
        python_executable,
        "-m",
        "pip",
        "install",
        "--user",
        "--index-url",
        "https://pypi.org/simple",
        "--only-binary=:all:",
        "Pillow==%s" % PILLOW_VERSION,
    ]
    if dry_run:
        print("DRY RUN: %s" % " ".join(command))
        return
    subprocess.run(command, check=True)
    subprocess.run([python_executable, "-c", probe], check=True)


def _table_body(text, table_name):
    header = re.search(r"(?m)^[ \t]*\[" + re.escape(table_name) + r"\][ \t]*(?:#[^\r\n]*)?(?:\r?\n|\Z)", text)
    if header is None:
        return None
    following = re.search(r"(?m)^[ \t]*\[", text[header.end():])
    end = header.end() + following.start() if following else len(text)
    return header.end(), end


def _updated_allowlist(text, repo_root, allowed_roots, *, merge=False, remove_root=None):
    config = design_config.parse_codex_toml(text)
    entry = design_config.lanhu_mcp_entry(config, repo_root)
    env = entry.setdefault("env", {})
    key = "LANHU_ALLOWED_PROJECT_ROOTS"
    old = env.get(key, "")
    if not isinstance(old, str):
        raise ValueError("蓝湖 MCP 项目授权必须是路径字符串。")
    roots = [value for value in old.split(os.pathsep) if value] if merge else []
    if remove_root is not None:
        roots = [value for value in roots if Path(os.path.realpath(os.path.expanduser(value))) != remove_root]
    for path in allowed_roots:
        root = str(path)
        if os.pathsep in root:
            raise ValueError("项目根目录包含路径列表分隔符，无法准确登记 MCP 授权。")
        if root not in roots:
            roots.append(root)
    value = os.pathsep.join(roots)
    if env.get(key) == value:
        return text
    table = "mcp_servers." + SERVER_NAME
    subtable = _table_body(text, table + ".env")
    section = subtable or _table_body(text, table)
    if section is None:
        raise ValueError("无法定位蓝湖 MCP 配置表。")
    start, end = section
    body = text[start:end]
    newline = "\r\n" if "\r\n" in text else "\n"
    assignment = key + " = " + _toml_string(value)
    # 只编辑目标字符串；整份 TOML 回读比对还会检查其他字段是否被改变。
    key_pattern = r"""(?:LANHU_ALLOWED_PROJECT_ROOTS|"LANHU_ALLOWED_PROJECT_ROOTS"|'LANHU_ALLOWED_PROJECT_ROOTS')"""
    literal = r"""("(?:\\.|[^"\\])*"|'[^'\r\n]*')"""
    pattern = key_pattern + r"[ \t]*=[ \t]*" + literal
    if subtable:
        match = re.search(r"(?m)^[ \t]*" + pattern + r"[ \t]*(?:#[^\r\n]*)?\r?$", body)
        if match:
            body = body[:match.start(1)] + _toml_string(value) + body[match.end(1):]
        else:
            body = assignment + newline + body
    else:
        inline = re.search(r"(?m)^[ \t]*env[ \t]*=[ \t]*\{([^\r\n]*)\}[ \t]*(?:#[^\r\n]*)?\r?$", body)
        if inline:
            entries = inline.group(1)
            match = re.search(r"(?:^|,)[ \t]*" + pattern, entries)
            if match:
                entries = entries[:match.start(1)] + _toml_string(value) + entries[match.end(1):]
            else:
                entries = entries.rstrip() + (", " if entries.strip() else " ") + assignment + " "
            body = body[:inline.start(1)] + entries + body[inline.end(1):]
        else:
            body = "env = { " + assignment + " }" + newline + body
    if start and text[start - 1] != "\n":
        body = newline + body
    updated = text[:start] + body + text[end:]
    env[key] = value
    if design_config.parse_codex_toml(updated) != config:
        raise ValueError("更新会改变其他 Codex 配置，已保留原文件。")
    return updated


def _replace_mcp_allowed_roots(repo_root, allowed_roots, config_path, dry_run, *, merge=False, remove_root=None):
    if not config_path.is_file():
        raise RuntimeError("Codex MCP configuration does not exist. Run install_codex.py first.")
    text = config_path.read_bytes().decode("utf-8")
    updated = _updated_allowlist(text, repo_root, allowed_roots, merge=merge, remove_root=remove_root)
    if updated == text:
        print("MCP project allowlist is already up to date.", file=sys.stderr)
    elif dry_run:
        entry = design_config.lanhu_mcp_entry(design_config.parse_codex_toml(updated), repo_root)
        print("DRY RUN: replace the %s project allowlist with %s." %
              (SERVER_NAME, entry["env"]["LANHU_ALLOWED_PROJECT_ROOTS"]), file=sys.stderr)
    else:
        _save_codex_config(config_path, text, updated)
        print("Updated the %s Android project allowlist." % SERVER_NAME, file=sys.stderr)
    return config_path


def _parse_project_argument(value):
    project_id, separator, raw_root = value.partition("=")
    if not separator or not project_id or not raw_root:
        raise argparse.ArgumentTypeError("项目参数格式必须为别名=/绝对路径。")
    try:
        project_id = design_config.validate_project_id(project_id)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc))
    root = Path(raw_root).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise argparse.ArgumentTypeError("Android 项目路径必须是已存在的绝对目录：%s" % raw_root)
    return project_id, root.resolve()


def main():
    parser = argparse.ArgumentParser(description="Install the Design to Android Skill and register its Lanhu provider.")
    parser.add_argument(
        "--project",
        action="append",
        type=_parse_project_argument,
        default=[],
        metavar="ID=ANDROID_PROJECT_ROOT",
        help="Register an Android project and authorize its exact root; repeat for multiple projects.",
    )
    parser.add_argument(
        "--allow-root",
        action="append",
        default=[],
        metavar="ANDROID_PROJECT_ROOT",
        help="Legacy alias for --project using the directory name as the project ID.",
    )
    parser.add_argument(
        "--skip-webp",
        action="store_true",
        help="Skip installing Pillow. Both standardized PNG export and WebP conversion require an existing Pillow installation.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Show planned changes without writing files or installing packages.")
    args = parser.parse_args()

    if sys.platform != "darwin":
        raise SystemExit("This provider setup currently targets macOS (pbpaste and sips are used).")
    if sys.version_info < (3, 9):
        raise SystemExit("Python 3.9 or newer is required; current interpreter is %s." % sys.version.split()[0])

    repo_root = Path(__file__).resolve().parents[1]
    bridge_path = repo_root / "providers" / "lanhu" / "bridge.py"
    if not bridge_path.is_file():
        raise SystemExit("Could not locate providers/lanhu/bridge.py.")

    requested_projects = dict(args.project)
    for raw_root in args.allow_root:
        path = Path(raw_root).expanduser()
        if not path.is_absolute() or not path.is_dir():
            raise SystemExit("Allowed project root must be an existing absolute directory: %s" % raw_root)
        alias = re.sub(r"[^a-z0-9_-]+", "_", path.name.lower()).strip("_") or "android_project"
        requested_projects[design_config.validate_project_id(alias)] = path.resolve()

    for root in requested_projects.values():
        if os.pathsep in str(root):
            parser.error("项目根目录包含路径列表分隔符，无法准确登记 MCP 授权。")
    for project_id, root in requested_projects.items():
        if args.dry_run:
            print("DRY RUN: register Android project %s -> %s." % (project_id, root))
        else:
            design_config.register_android_project(project_id, root)

    codex_home = _codex_home()
    legacy_default = None
    if not requested_projects and not design_config.projects_file().exists():
        _install_defaults_template(codex_home, args.dry_run)
        legacy_default = _legacy_default_project(codex_home)

    project_map = {item["project_id"]: item["root"] for item in design_config.load_android_projects()}
    project_map.update({project_id: str(root) for project_id, root in requested_projects.items()})
    allowed_roots = list(dict.fromkeys(requested_projects.values()))
    if legacy_default:
        project_id, root = legacy_default
        project_map[project_id] = str(root)
        allowed_roots.append(root)
        if args.dry_run:
            print("DRY RUN: register legacy default Android project %s -> %s." % (project_id, root))
    python_executable = str(Path(sys.executable).resolve())
    config_path = codex_home / "config.toml"
    print("Bridge root: %s" % repo_root)
    print("Lanhu provider: %s" % bridge_path)
    print("Python: %s (%s)" % (python_executable, sys.version.split()[0]))
    print("Codex config: %s" % config_path)
    print("Registered Android projects:")
    default_project = design_config.default_android_project()
    if legacy_default:
        default_project = legacy_default[0]
    elif not default_project and requested_projects:
        default_project = next(iter(requested_projects))
    if project_map:
        for project_id, root in sorted(project_map.items()):
            print("  - %s: %s%s" % (project_id, root, " [default]" if project_id == default_project else ""))
    else:
        print("  (none; add one with scripts/manage_projects.py add)")
    print("Project roots to authorize for this installation:")
    for root in allowed_roots:
        print("  - %s" % root)

    if not args.skip_webp:
        _ensure_pillow(python_executable, args.dry_run)
    else:
        print("Pillow installation skipped by request; PNG export and WebP require Pillow to be available.")

    skill_paths = _install_skills(repo_root, args.dry_run)
    _remove_config_backups(codex_home, args.dry_run)
    with design_config.confirmation_transaction():
        _register_mcp(repo_root, python_executable, allowed_roots, config_path, args.dry_run)
        if legacy_default and not args.dry_run:
            project_id, root = legacy_default
            if design_config.projects_file().exists():
                raise RuntimeError("Android 项目登记在安装期间已变化，请重新运行安装器。")
            design_config.register_android_project(project_id, root, set_default=True)
            print("Migrated the saved Android project default into the local project registry: %s." % project_id)

    print("\nSetup %s." % ("planned" if args.dry_run else "completed"))
    for skill_name, skill_path in zip(SKILL_SPECS, skill_paths):
        print("Skill $%s: %s" % (skill_name, skill_path))
    print("Project registry: %s" % design_config.projects_file())
    print("Lanhu account management: python3 scripts/import_cookie.py --list-accounts")
    print('Lanhu Cookie import: python3 scripts/import_cookie.py --account-id work --label "工作账号" --clipboard')
    print("Restart Codex or start a fresh session, then invoke $design.")

if __name__ == "__main__":
    raise SystemExit(main())