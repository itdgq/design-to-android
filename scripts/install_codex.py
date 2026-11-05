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
        if name == "design":
            continue

        if path.is_symlink():
            raise RuntimeError("Refusing to remove a symlink at obsolete Skill path: %s" % path)
        if not path.is_dir():
            raise RuntimeError("Refusing to remove a non-directory at obsolete Skill path: %s" % path)

        if name.startswith("design.backup-"):
            recognized = _is_managed_design_skill(path)
        elif name == "lanhu" or name.startswith("lanhu.backup-"):
            recognized = _is_legacy_lanhu_alias(path)
        elif name == "lanhu-android-design" or name.startswith("lanhu-android-design.backup-"):
            recognized = _is_legacy_lanhu_skill(path)
        else:
            continue

        if not recognized:
            raise RuntimeError("Refusing to remove an unrecognized Skill or backup at %s" % path)
        if dry_run:
            print("DRY RUN: remove obsolete Skill/backup without retaining a copy: %s" % path)
        else:
            shutil.rmtree(path)
            print("Removed obsolete Skill/backup: %s" % path)


def _install_skill(repo_root, skill_name, dry_run):
    source = repo_root / "skills" / skill_name
    source_skill = source / "SKILL.md"
    source_agents = source / "AGENTS.md"
    if not source_skill.is_file() or not source_agents.is_file():
        raise RuntimeError("Skill source is incomplete: expected skills/%s/SKILL.md and AGENTS.md" % skill_name)

    source_text = source_skill.read_text(encoding="utf-8")
    if not re.search(r"(?m)^name:\s*%s\s*$" % re.escape(skill_name), source_text):
        raise RuntimeError("Skill frontmatter name does not match its directory: %s" % source)

    destination = Path.home() / ".agents" / "skills" / skill_name
    if destination.is_symlink():
        raise RuntimeError("Refusing to replace a symlink at %s" % destination)
    if destination.exists():
        if not destination.is_dir():
            raise RuntimeError("Refusing to replace a non-directory at %s" % destination)
        existing_skill = destination / "SKILL.md"
        existing_text = existing_skill.read_text(encoding="utf-8") if existing_skill.is_file() else ""
        managed = "<!-- managed-by: design-to-android -->" in existing_text
        if not managed:
            raise RuntimeError("Refusing to overwrite an unrelated skill at %s" % destination)

        source_files = sorted(path.relative_to(source) for path in source.rglob("*") if path.is_file())
        destination_files = sorted(path.relative_to(destination) for path in destination.rglob("*") if path.is_file())
        identical = source_files == destination_files and all(
            (source / relative).read_bytes() == (destination / relative).read_bytes()
            for relative in source_files
        )
        if identical:
            print("$%s Skill is already up to date: %s" % (skill_name, destination))
            return destination

        if dry_run:
            print("DRY RUN: replace the managed $%s Skill in place without creating a backup: %s" % (skill_name, destination))
            return destination
        shutil.rmtree(destination)

    if dry_run:
        print("DRY RUN: install the single $%s Skill at %s" % (skill_name, destination))
        return destination

    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination)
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

def _migrate_default_project(codex_home, dry_run):
    defaults = codex_home / DEFAULTS_FILENAME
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
    existing = {item["project_id"] for item in design_config.load_android_projects()}
    if alias in existing:
        return
    if dry_run:
        print("DRY RUN: register legacy default Android project %s -> %s." % (alias, root.resolve()))
        return alias, root.resolve()
    design_config.register_android_project(alias, root, set_default=True)
    print("Migrated the saved Android project default into the local project registry: %s." % alias)
    return alias, root.resolve()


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


def _register_mcp(repo_root, python_executable, allowed_roots, config_path, dry_run):
    config_text = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    header = re.compile(r"(?m)^[ \t]*\[mcp_servers\.%s\][ \t]*$" % re.escape(SERVER_NAME))
    match = header.search(config_text)
    if match:
        nested_table = re.search(
            r"(?m)^\[\[mcp_servers\.%s(?:\.|\])|^\[mcp_servers\.%s\." % (re.escape(SERVER_NAME), re.escape(SERVER_NAME)),
            config_text,
        )
        if nested_table:
            raise RuntimeError("Found nested %s MCP settings; refusing to replace them automatically." % SERVER_NAME)
        next_header = re.search(r"(?m)^[ \t]*\[", config_text[match.end():])
        end = match.end() + next_header.start() if next_header else len(config_text)
        existing_block = config_text[match.start():end]
        expected_script = str(repo_root / "providers" / "lanhu" / "bridge.py")
        legacy_root = repo_root.parent / "lanhu-design-bridge"
        legacy_script = str(legacy_root / "lanhu_bridge.py")
        legacy_provider_script = str(legacy_root / "providers" / "lanhu" / "bridge.py")
        entrypoint_updated = False
        if expected_script not in existing_block and (legacy_script in existing_block or legacy_provider_script in existing_block):
            previous_block = existing_block
            existing_block = existing_block.replace(legacy_script, expected_script).replace(legacy_provider_script, expected_script).replace(str(legacy_root), str(repo_root))
            entrypoint_updated = existing_block != previous_block
            config_text = config_text[:match.start()] + existing_block + config_text[end:]
        if expected_script in existing_block:
            env_match = re.search(r"(?m)^[ \t]*env[ \t]*=[ \t]*\{([^{}\n]*)\}[ \t]*$", existing_block)
            if env_match is None:
                if re.search(r"(?m)^[ \t]*env[ \t]*=", existing_block):
                    raise RuntimeError("Existing %s env table is multiline or nested; refusing to rewrite it automatically." % SERVER_NAME)
                env_content = " LANHU_ALLOWED_PROJECT_ROOTS = %s " % _toml_string(os.pathsep.join(str(path) for path in allowed_roots))
                replacement = "env = {%s}" % env_content
                new_block = existing_block.rstrip() + "\n" + replacement + "\n"
            else:
                env_content = env_match.group(1)
                roots_key = r'(?:"LANHU_ALLOWED_PROJECT_ROOTS"|LANHU_ALLOWED_PROJECT_ROOTS)'
                roots_match = re.search(roots_key + r'[ \t]*=[ \t]*(\"(?:\\.|[^\"])*\")', env_content)
                requested_roots = [str(path) for path in allowed_roots]
                if roots_match:
                    try:
                        existing_roots = json.loads(roots_match.group(1)).split(os.pathsep)
                    except (TypeError, ValueError) as exc:
                        raise RuntimeError("Could not parse existing LANHU_ALLOWED_PROJECT_ROOTS safely.") from exc
                    merged_roots = [root for root in existing_roots if root]
                    for root in requested_roots:
                        if root not in merged_roots:
                            merged_roots.append(root)
                    new_value = _toml_string(os.pathsep.join(merged_roots))
                    new_env_content = env_content[:roots_match.start(1)] + new_value + env_content[roots_match.end(1):]
                else:
                    if re.search(roots_key + r"[ \t]*=", env_content):
                        raise RuntimeError("Existing LANHU_ALLOWED_PROJECT_ROOTS value uses an unsupported TOML format; refusing to duplicate or rewrite it.")
                    new_env_content = env_content.rstrip() + ', "LANHU_ALLOWED_PROJECT_ROOTS" = ' + _toml_string(os.pathsep.join(requested_roots))
                replacement = "env = {%s}" % new_env_content
                new_block = existing_block[:env_match.start()] + replacement + existing_block[env_match.end():]

            if new_block == existing_block:
                if entrypoint_updated:
                    if dry_run:
                        print("DRY RUN: would update the existing %s MCP entrypoint." % SERVER_NAME)
                    else:
                        config_path.write_text(config_text, encoding="utf-8")
                        print("Updated the existing %s MCP entrypoint." % SERVER_NAME)
                else:
                    print("Existing %s MCP entry already authorizes all requested project roots; preserving it." % SERVER_NAME)
                return config_path
            updated = config_text[:match.start()] + new_block + config_text[end:]
            if dry_run:
                if entrypoint_updated:
                    print("DRY RUN: would update the existing %s MCP entrypoint." % SERVER_NAME)
                print("DRY RUN: would merge requested paths into LANHU_ALLOWED_PROJECT_ROOTS in %s." % config_path)
                return config_path
            config_path.write_text(updated, encoding="utf-8")
            print("Merged authorized project roots into existing %s MCP entry without creating a backup." % SERVER_NAME)
            return config_path
        raise RuntimeError(
            "An existing [mcp_servers.%s] entry points elsewhere. It was not changed. "
            "Review %s manually before retrying." % (SERVER_NAME, config_path)
        )

    block = _mcp_block(repo_root, python_executable, allowed_roots)
    updated = config_text
    if updated and not updated.endswith("\n"):
        updated += "\n"
    if updated and not updated.endswith("\n\n"):
        updated += "\n"
    updated += block + "\n"
    if dry_run:
        print("DRY RUN: would append the following MCP entry to %s:\n%s" % (config_path, block))
        return config_path

    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(updated, encoding="utf-8")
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


def _replace_mcp_allowed_roots(repo_root, allowed_roots, config_path, dry_run):
    if not config_path.is_file():
        raise RuntimeError("Codex MCP configuration does not exist. Run install_codex.py first.")
    config_text = config_path.read_text(encoding="utf-8")
    header = re.compile(r"(?m)^[ \t]*\[mcp_servers\.%s\][ \t]*$" % re.escape(SERVER_NAME))
    match = header.search(config_text)
    if not match:
        raise RuntimeError("The %s MCP entry is missing. Run install_codex.py first." % SERVER_NAME)
    next_header = re.search(r"(?m)^[ \t]*\[", config_text[match.end():])
    end = match.end() + next_header.start() if next_header else len(config_text)
    block = config_text[match.start():end]
    expected_script = str(repo_root / "providers" / "lanhu" / "bridge.py")
    if expected_script not in block:
        raise RuntimeError("The existing %s MCP entry points to another installation; refusing to change its allowlist." % SERVER_NAME)

    env_match = re.search(r"(?m)^[ \t]*env[ \t]*=[ \t]*\{([^{}\n]*)\}[ \t]*$", block)
    roots_value = _toml_string(os.pathsep.join(str(path) for path in allowed_roots))
    if env_match:
        env_content = env_match.group(1)
        roots_key = r'(?:"LANHU_ALLOWED_PROJECT_ROOTS"|LANHU_ALLOWED_PROJECT_ROOTS)'
        roots_match = re.search(roots_key + r'[ \t]*=[ \t]*(\"(?:\\.|[^\"])*\")', env_content)
        if roots_match:
            new_env = env_content[:roots_match.start(1)] + roots_value + env_content[roots_match.end(1):]
        else:
            if re.search(roots_key + r"[ \t]*=", env_content):
                raise RuntimeError("Unsupported LANHU_ALLOWED_PROJECT_ROOTS value; refusing to rewrite it.")
            new_env = env_content.rstrip() + ', "LANHU_ALLOWED_PROJECT_ROOTS" = ' + roots_value
        replacement = "env = {%s}" % new_env
        new_block = block[:env_match.start()] + replacement + block[env_match.end():]
    else:
        if re.search(r"(?m)^[ \t]*env[ \t]*=", block):
            raise RuntimeError("The existing MCP env table is multiline or nested; refusing to rewrite it.")
        new_block = block.rstrip() + "\nenv = { LANHU_ALLOWED_PROJECT_ROOTS = %s }\n" % roots_value

    if new_block == block:
        print("MCP project allowlist is already up to date.")
        return config_path
    updated = config_text[:match.start()] + new_block + config_text[end:]
    if dry_run:
        print("DRY RUN: replace the %s project allowlist with %s." % (SERVER_NAME, os.pathsep.join(str(path) for path in allowed_roots)))
        return config_path
    config_path.write_text(updated, encoding="utf-8")
    print("Updated the %s Android project allowlist." % SERVER_NAME)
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

    requested_projects = list(args.project)
    for raw_root in args.allow_root:
        path = Path(raw_root).expanduser()
        if not path.is_absolute() or not path.is_dir():
            raise SystemExit("Allowed project root must be an existing absolute directory: %s" % raw_root)
        alias = re.sub(r"[^a-z0-9_-]+", "_", path.name.lower()).strip("_") or "android_project"
        requested_projects.append((design_config.validate_project_id(alias), path.resolve()))

    if args.project or args.allow_root:
        for project_id, root in requested_projects:
            if args.dry_run:
                print("DRY RUN: register Android project %s -> %s." % (project_id, root))
            else:
                design_config.register_android_project(project_id, root)

    codex_home = _codex_home()
    _install_defaults_template(codex_home, args.dry_run)
    migrated_default = _migrate_default_project(codex_home, args.dry_run)
    if args.dry_run:
        project_map = {item["project_id"]: item for item in design_config.load_android_projects()}
        default_project = design_config.default_android_project()
        if migrated_default:
            project_id, root = migrated_default
            project_map[project_id] = {
                "project_id": project_id,
                "root": str(root),
                "is_default": True,
                "exists": root.is_dir(),
            }
            default_project = project_id
        for project_id, root in requested_projects:
            if default_project is None:
                default_project = project_id
            project_map[project_id] = {
                "project_id": project_id,
                "root": str(root),
                "is_default": project_id == default_project,
                "exists": root.is_dir(),
            }
        projects = [project_map[key] for key in sorted(project_map)]
    else:
        projects = design_config.load_android_projects()

    allowed_roots = []
    for item in projects:
        if item["exists"]:
            root = Path(item["root"]).resolve()
            if root not in allowed_roots:
                allowed_roots.append(root)
    python_executable = str(Path(sys.executable).resolve())
    config_path = codex_home / "config.toml"
    print("Bridge root: %s" % repo_root)
    print("Lanhu provider: %s" % bridge_path)
    print("Python: %s (%s)" % (python_executable, sys.version.split()[0]))
    print("Codex config: %s" % config_path)
    print("Registered Android projects:")
    if projects:
        for item in projects:
            print("  - %s: %s%s" % (item["project_id"], item["root"], " [default]" if item["is_default"] else ""))
    else:
        print("  (none; add one with scripts/manage_projects.py add)")
    print("Authorized project roots:")
    for root in allowed_roots:
        print("  - %s" % root)

    if not args.skip_webp:
        _ensure_pillow(python_executable, args.dry_run)
    else:
        print("Pillow installation skipped by request; PNG export and WebP require Pillow to be available.")

    skill_paths = _install_skills(repo_root, args.dry_run)
    _remove_config_backups(codex_home, args.dry_run)
    _register_mcp(repo_root, python_executable, allowed_roots, config_path, args.dry_run)

    print("\nSetup %s." % ("planned" if args.dry_run else "completed"))
    for skill_name, skill_path in zip(SKILL_SPECS, skill_paths):
        print("Skill $%s: %s" % (skill_name, skill_path))
    print("Project registry: %s" % design_config.projects_file())
    print("Lanhu account management: python3 scripts/import_cookie.py --list-accounts")
    print('Lanhu Cookie import: python3 scripts/import_cookie.py --account-id work --label "工作账号" --clipboard')
    print("Restart Codex or start a fresh session, then invoke $design.")

if __name__ == "__main__":
    raise SystemExit(main())