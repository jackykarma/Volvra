"""为本机回归创建独立 Web 项目，不调用模型，不在 Volvra 仓库提交。"""
import argparse
import datetime as dt
from pathlib import Path
import re
import shutil
import subprocess
import sys

WORKSPACE = Path(__file__).resolve().parent
RUNS = WORKSPACE / "runs"
SERVICE = ("-m", "unittest", "-v", "test_server")
BROWSER = ("smoke.py", "--screenshots", "../baseline")


def run_browser(project):
    subprocess.run([sys.executable, "-B", *BROWSER], cwd=project, check=True)


def profile_body(project):
    """保留项目说明和预期，分别在第二、八节末尾登记实际执行的检查。"""
    sections = re.split(r"(?m)(?=^## )", (project / "PROJECT.md").read_text(encoding="utf-8"))
    for number, item, args in (("二", "服务与静态资源", SERVICE), ("八", "本机 Chrome 与 Playwright", BROWSER)):
        indexes = [i for i, section in enumerate(sections) if re.match(rf"## {number}[.、]", section)]
        if len(indexes) != 1:
            raise ValueError(f"PROJECT.md 应有且仅有一个第{number}节")
        index = indexes[0]
        sections[index] = sections[index].rstrip() + (
            "\n\n| 机器实测 | 命令 | 类别 |\n"
            "| --- | --- | --- |\n"
            f"| {item} | `python -B {' '.join(args)}` | 已验证 |\n\n"
        )
    return "".join(sections).rstrip()


def create(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name):
        raise ValueError("运行名以英文字母或数字开头，只能包含字母、数字、下划线和短横线")
    folder = RUNS / name
    project = folder / "project"
    folder.mkdir(parents=True, exist_ok=False)
    shutil.copytree(WORKSPACE / "projects/order-app", project,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", "*.sqlite3", "workspace", ".volvra"))

    def git(*args):
        return subprocess.check_output(["git", "-C", project, *args], text=True).strip()

    git("init", "--quiet", "--template=", "--initial-branch=main")
    git("config", "user.name", "Web Flow Test")
    git("config", "user.email", "web-flow-test@example.invalid")
    git("config", "core.autocrlf", "false")
    git("add", ".")
    git("commit", "-qm", "test: 建立花店订单基线\n\n修改点：\n- 固定只读订单服务、页面、合成样本和基线检查")
    base = git("rev-parse", "HEAD")
    subprocess.run([sys.executable, "-B", *SERVICE], cwd=project, check=True)
    run_browser(project)
    body = profile_body(project)
    profile = project / ".volvra/knowledge/profile.md"
    profile.parent.mkdir(parents=True)
    profile.write_text(f"""---
status: active
profile_version: 1
confirmed_by: web-flow-fixture
confirmed_at: {dt.date.today()}
base_commit: {base}
---

本地回归专用。web-flow-fixture 仅记录脚本实测，不代表人工确认或授权。

{body}
""", encoding="utf-8")
    git("add", ".volvra/knowledge/profile.md")
    git("commit", "-qm", "test: 登记本地测试画像\n\n修改点：\n- 记录基线提交和服务、浏览器实测范围")
    return project


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="workspace/runs 下的运行名")
    print(create(parser.parse_args().name))
