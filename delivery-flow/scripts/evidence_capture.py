"""在调用者的工作目录执行测试，证据只写入本次运行目录。"""

import os
import subprocess
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from evidence_files import temporary_directory
from evidence_media import check_media


class CaptureError(ValueError):
    """测试已有退出码，后续采集异常仍需保留原判定依据。"""

    def __init__(self, message, exit_code):
        super().__init__(message)
        self.exit_code = exit_code


def _note(log, message):
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    log.write(f"\n[volvra {timestamp}] {message}\n".encode(errors="replace"))


def _adb(adb, *args, stdout=subprocess.PIPE, timeout=15):
    try:
        result = subprocess.run([*adb, *args], stdin=subprocess.DEVNULL, stdout=stdout,
                                stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"adb {' '.join(args)} 超时") from exc
    if result.returncode:
        reason = result.stderr.decode(errors="replace").strip()
        raise ValueError(f"adb {' '.join(args)} 失败（{result.returncode}）{reason}")
    return result.stdout


def _screenshot(adb, path, guard=None):
    if guard:
        guard()
    data = _adb(adb, "exec-out", "screencap", "-p")
    if guard:
        guard()
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or not data.endswith(b"IEND\xaeB\x60\x82"):
        raise ValueError(f"{path.name} 截图未返回完整的 PNG")
    with path.open("xb") as image:
        image.write(data)


def _download(adb, remote, path):
    # 关闭伪终端，直接写入独占打开的文件，避免整段视频进内存。
    with path.open("x+b") as video:
        _adb(adb, "shell", "-T", "cat", remote, stdout=video, timeout=120)
        video.seek(4)
        if video.read(4) != b"ftyp":
            raise ValueError("录屏未返回 MP4 文件")


def _stop(process):
    if process.poll() is not None:
        raise ValueError(f"录屏提前结束（{process.returncode}）")
    try:
        # 仅向此次 adb 会话的伪终端发送 Ctrl+C，让 screenrecord 写完 MP4。
        process.communicate(b"\x03", timeout=15)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("停止录屏超时") from exc
    finally:
        if process.poll() is None:
            process.kill()
    if process.returncode:
        raise ValueError(f"录屏失败（{process.returncode}）")


def _record(stack, adb, path, log):
    root = f"/data/local/tmp/volvra-{uuid4().hex}"
    remote = f"{root}/recording.mp4"
    _adb(adb, "shell", "mkdir", "-m", "700", root)
    # mkdir 成功后才登记清理。退出时逆序执行，即使某一步失败也继续。
    stack.callback(_adb, adb, "shell", "rmdir", root)
    stack.callback(_adb, adb, "shell", "rm", "-f", remote)
    process = stack.enter_context(subprocess.Popen(
        [*adb, "shell", "-tt", "screenrecord", remote], stdin=subprocess.PIPE,
        stdout=log, stderr=subprocess.STDOUT))
    try:
        deadline = monotonic() + 15
        while monotonic() < deadline:
            if _adb(adb, "shell", f"if [ -s {remote} ]; then echo ready; fi").strip() == b"ready":
                stack.callback(_download, adb, remote, path)
                if process.poll() is not None:
                    raise ValueError("录屏启动失败")
                return
            try:
                process.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                continue
            raise ValueError("录屏启动失败")
        raise ValueError("录屏启动超时")
    finally:
        stack.callback(_stop, process)


def probe_capture(device, record=False):
    """仅在调用方确认授权后试采。沿用正式取证的前台检查、采集和媒体校验。"""
    checks = {"device": "unverified", "screenshot": "unverified",
              "recording": "unverified" if record else "not-requested"}
    try:
        device.connect()
        checks["device"] = "available"
        if device.kind in ("physical", "emulator"):
            checks["device_kind"] = device.kind
        with temporary_directory(fallback=device.root) as tmp:
            image = tmp / "probe.png"
            _screenshot(device.adb, image, device.guard)
            check_media(image)
            checks["screenshot"] = "available"
            if record:
                video = tmp / "probe.mp4"
                with ExitStack() as stack:
                    device.guard()
                    _record(stack, device.adb, video, subprocess.DEVNULL)
                    sleep(2)
                    device.guard()
                check_media(video, min_frames=2)
                checks["recording"] = "available"
    except (OSError, ValueError):
        # 不转存 adb 的原始输出、设备标识或截图。
        checks["error"] = "试采未完成，请核对 ADB 连接、前台应用、采集能力和临时文件清理情况"
    return checks


def _run(command, directory, log, timeout, serial=None):
    env = dict(os.environ, VOLVRA_EVIDENCE_DIR=str(directory.resolve()))
    if serial:
        env["ANDROID_SERIAL"] = serial
    try:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"测试命令超时（{timeout} 秒）") from exc
    except OSError as exc:
        raise OSError(f"无法执行 {command[0]}：{exc}") from exc
    _note(log, f"退出码 {result.returncode}")
    return result.returncode


def capture(directory: Path, command: list[str] | None, *, android: str | None = None,
            record: bool = False, timeout: int = 300, ui=None, device=None) -> int:
    """返回测试进程的退出码。采集或执行异常写入日志后抛出。"""
    with (directory / "execution.log").open("xb", buffering=0) as log:
        code = None
        try:
            if (not command and not ui) or (command and not command[0]) or timeout <= 0:
                raise ValueError("需提供测试命令和正数超时时间")
            if (record and not android) or (android is not None and not android.strip()):
                raise ValueError("需指定 Android 设备序列号")
            if ui:
                device = ui.device
                try:
                    ui.prepare(bool(command))
                finally:
                    _note(log, f"Android UI {ui.report['backend']} {','.join(ui.report['reasons'])}")
            elif device:
                device.connect()
            if device:
                android = device.serial
            with ExitStack() as stack:
                if android:
                    adb = device.adb if device else ["adb", "-s", android]
                    guard = device.guard if device else None
                    _screenshot(adb, directory / "before.png", guard)
                    if record:
                        _record(stack, adb, directory / "recording.mp4", log)
                    stack.callback(_screenshot, adb, directory / "after.png", guard)
                _note(log, "开始执行测试")
                if ui:
                    started = monotonic()
                    code = ui.perform(timeout)
                    _note(log, f"UI 操作及控件断言退出码 {code}")
                    timeout = max(0, timeout - (monotonic() - started))
                if command and not code:
                    code = _run(command, directory, log, timeout, android)
                return code
        except (ValueError, OSError) as exc:
            # 收尾可能接连失败，保留最初的执行或采集错误。
            error = exc
            while isinstance(error, (ValueError, OSError)):
                _note(log, error)
                error = error.__context__ if not error.__suppress_context__ else None
            if code is not None:
                raise CaptureError(str(exc), code) from exc
            raise
