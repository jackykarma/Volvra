"""Exercise the real Codex exec tool path using a fixed local response, without a model or user login."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from threading import Thread

import trial
import worker


class Fixture(BaseHTTPRequestHandler):
    """Only the first response requests a command. No request body is saved or executed."""
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/responses":
            self.send_error(404)
            return
        self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 4 * 1024 * 1024))
        if not self.server.sent:
            self.server.sent = True
            item = dict(type="function_call", id="fc_check", call_id="call_check", name="exec_command",
                        arguments=json.dumps({"cmd": "python -B -X utf8 check.py"}))
        else:
            item = dict(type="message", role="assistant", id="msg_check",
                        content=[dict(type="output_text", text="done")])
        events = [dict(type="response.created", response=dict(id="resp_check")),
                  dict(type="response.output_item.done", item=item),
                  dict(type="response.completed", response=dict(id="resp_check", status="completed", output=[]))]
        data = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def check(executable, model, effort, plugin):
    with trial.workspace() as folder:
        project, home = folder / "project", folder.parent / "home"
        project.mkdir()
        home.mkdir()
        owner = plugin / "skills/volvra-flow-owner/SKILL.md"
        (project / "TASK.md").write_text("probe", encoding="utf-8")
        (project / "check.py").write_text(
            "from pathlib import Path\nimport subprocess\n"
            "task = Path('TASK.md').read_text(encoding='utf-8')\n"
            f"skill = Path({str(owner)!r}).read_text(encoding='utf-8')\n"
            "subprocess.run(['git','switch','-c','eval-readiness'], check=True)\n"
            "if 'name: volvra-flow-owner' in skill: Path('verified').write_text(task)\n", encoding="utf-8")
        worker.prepare(project, {"arm": "native"}, automatic=True)
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "COMSPEC", "WINDIR", "PATHEXT", "PROGRAMFILES",
               "SYSTEMDRIVE", "OS", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS") if k in os.environ}
        env.update(HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(home), APPDATA=str(home),
                   LOCALAPPDATA=str(home), TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
        args = worker.participant_args(executable, project, model, effort)
        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            server.sent = False
            Thread(target=server.serve_forever, daemon=True).start()
            args += ["-c", "model_provider=fixture", "-c", "model_providers.fixture.name=Fixture",
                     "-c", "model_providers.fixture.wire_api=responses",
                     "-c", f"model_providers.fixture.base_url=http://127.0.0.1:{server.server_port}/v1",
                     "-c", "model_providers.fixture.requires_openai_auth=false", "-"]
            try:
                code, status = worker.invoke(args, folder, 30, b"Local preflight", env=worker.participant_env(project, env))
            finally:
                server.shutdown()
        if status == "interrupted":
            raise KeyboardInterrupt
        marker = project / "verified"
        if (code or status != "exited" or not server.sent or not marker.is_file() or marker.read_bytes() != b"probe"
                or worker.git(project, "branch", "--show-current") != "eval-readiness"):
            raise ValueError("Codex 执行预检失败，请核对本机回环连接、命令审批、沙箱、Git 和总控技能读取权限")
