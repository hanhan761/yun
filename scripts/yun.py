#!/usr/bin/env python3
"""One entrypoint for Yun machines, Endnote notifications and guarded Drive storage."""
from pathlib import Path
import json
import os
import runpy
import subprocess
import sys

TOOLS = {"quick": "yun_quick.py", "ready": "yun_ready.py", "machine": "yunctl.py", "workspace": "yun_workspace.py",
         "notify": "endnote.py", "recover": "run_control.py", "drive": "yun_drive.py"}
RUNTIME = Path.home() / ".config" / "yun" / "runtime.json"


def windows_runtime():
    """Process-local compatibility settings; never edit global PATH or SSH config."""
    if os.name != "nt":
        return {}
    settings = json.loads(RUNTIME.read_text(encoding="utf-8")) if RUNTIME.is_file() else {}
    if set(settings) - {"openssh_dir", "system_drive", "username", "user_domain"}:
        raise ValueError("Unsupported private runtime setting")
    updates = {}
    if settings.get("openssh_dir"):
        directory = Path(settings["openssh_dir"])
        if not directory.is_absolute() or not all(
                (directory / (name + ".exe")).is_file() for name in ("ssh", "ssh-keygen", "scp", "sftp")):
            raise ValueError("Verified OpenSSH tool directory is unavailable")
        updates["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
    if ".EXE" not in os.environ.get("PATHEXT", "").upper().split(";"):
        updates["PATHEXT"] = ".COM;.EXE;.BAT;.CMD;" + os.environ.get("PATHEXT", "")
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    updates["SystemDrive"] = settings.get("system_drive", os.environ.get("SystemDrive") or system_root.drive)
    for setting, environment in (("username", "USERNAME"), ("user_domain", "USERDOMAIN")):
        if settings.get(setting):
            updates[environment] = settings[setting]
    return updates


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments or arguments[0] in {"-h", "--help"}:
        print("Yun | 通用共享队列（已准备好的 JSON 清单）")
        print("  yun run                   一键交接已登记的 .yun-run.json")
        print("  yun submit a.json b.json  一次提交给 4090 自动调度")
        print("  --priority 1|2|3          紧急 / 常规 / 不着急（提交或检查）")
        print("  yun check [a.json ...]    仅预检；加 --save 登记明确清单")
        print("  yun receipt [批次号]      查回执；--history 查本地历史，--work-key 按任务查")
        print("  yun status                查双机负载与排队原因")
        print("已有项目台账或 Endnote 绑定：走原项目入口，不要双投。")
        print("高级：yun {machine|workspace|notify|recover|drive|queue} ...")
        return 0
    if arguments[0] in {"run", "submit", "check", "receipt", "status"}:
        arguments = ["quick", *arguments]
    elif arguments[:2] == ["queue", "ready"]:
        arguments = ["ready", *arguments[2:]]
    elif arguments[0] == "queue":
        # Preserve the existing yunctl dispatch path and remote adapter hashes.
        arguments = (["fleet"] if arguments[1:] == ["fleet"] else ["machine", *arguments])
    selected = "yun_pool_fleet.py" if arguments[0] == "fleet" else TOOLS.get(arguments[0])
    if selected is None:
        print("Unknown Yun capability", file=sys.stderr)
        return 2
    try:
        updates = windows_runtime()
    except (OSError, ValueError):
        print("Invalid private Windows runtime configuration", file=sys.stderr)
        return 2
    previous_environment = {k: os.environ.get(k) for k in updates}
    previous_argv, previous_path = sys.argv, list(sys.path)
    original_popen = subprocess.Popen

    def hidden_popen(*args, **kwargs):
        if os.name == "nt":
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
            if kwargs.get("stdout") is None:
                kwargs["stdout"] = sys.stdout
            if kwargs.get("stderr") is None:
                kwargs["stderr"] = sys.stderr
        return original_popen(*args, **kwargs)

    try:
        os.environ.update(updates)
        subprocess.Popen = hidden_popen
        script = Path(__file__).with_name(selected)
        sys.path.insert(0, str(script.parent))
        sys.argv = [str(script), *arguments[1:]]
        try:
            runpy.run_path(str(script), run_name="__main__")
            return 0
        except SystemExit as exit_status:
            return exit_status.code if isinstance(exit_status.code, int) else (0 if exit_status.code is None else 1)
    finally:
        subprocess.Popen = original_popen
        sys.argv, sys.path[:] = previous_argv, previous_path
        for key, value in previous_environment.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


if __name__ == "__main__":
    sys.exit(main())
