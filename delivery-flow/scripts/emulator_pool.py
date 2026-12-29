"""登记已有专用 Android 模拟器。仅显式命令可保存或恢复快照。"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import uuid

import android_ui
import capture_pool
import project_tools

REGISTRY = Path.home() / ".volvra" / "emulators.json"
SNAPSHOTS = ("empty", "authorized", "upgrade")


def _now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _read():
    return json.loads(REGISTRY.read_text(encoding="utf-8")) if REGISTRY.exists() else {}


def _write(rows):
    pending = REGISTRY.with_suffix(".tmp")
    pending.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    pending.replace(REGISTRY)


def _console(root, serial, name=None):
    adb = project_tools.find_external(root, "adb")
    if not adb:
        raise ValueError("找不到可信的 ADB")
    command = [adb, "-s", serial]
    lines = android_ui._adb(command, "emu", "avd", "name").decode("utf-8").strip().splitlines()
    if len(lines) != 2 or lines[1] != "OK" or not lines[0] or name and lines[0] != name:
        raise ValueError("模拟器名称与登记不符，请核对端口及 AVD")
    return command, lines[0]


def check(root, req, serial, *, touch=False):
    """选机时只读。取得设备租约后重查，拒绝旁路、串用或覆盖故障现场。"""
    if not REGISTRY.is_file():
        return
    with capture_pool.lock(REGISTRY.with_suffix(".lock"), wait=5):
        rows = _read()
        owner = str(req.resolve()) if req else None
        own = [s for s, r in rows.items() if r.get("owner") == owner and owner]
        row = rows.get(serial, {})
        if ((own and serial not in own) or row.get("owner") and row["owner"] != owner
                or row.get("hold")):
            raise capture_pool.Busy("模拟器已分配或保留现场")
        if row.get("owner"):
            _console(root, serial, row["avd"])
            if touch:
                row["last_used"] = _now()
                _write(rows)
        elif any(r.get("owner") for r in rows.values()):
            _, name = _console(root, serial)
            if any(r.get("owner") and r["avd"] == name for r in rows.values()):
                raise capture_pool.Busy("已有登记的 AVD 改用了其他端口，请先核对归属")


def _idle(req, idle):
    if not idle:
        raise ValueError("请先核实设备空闲，且无在途写入、待核验现场或未归档证据，再传 --idle")
    import qa_evidence
    state = req / "flow/state.json"
    if state.exists():
        runs = json.loads(state.read_text(encoding="utf-8-sig")).get("evidence", {}).get("runs", {})
        if qa_evidence.interrupted(req / qa_evidence.ROOT, runs):
            raise ValueError("存在在途或中断取证，请先核对原件")


def _target(resources, serial, avd):
    req = resources.resolve().parent.parent
    policy = capture_pool.load(resources)
    if (not re.fullmatch("emulator-[0-9]+", serial or "") or not avd or not avd.strip()
            or policy.get("devices", "auto") not in ("auto", "emulator")
            or serial not in policy.get("serials", [])):
        raise ValueError("须指定白名单内的专用模拟器序列号和 AVD 名称")
    return req, policy


def _check_new(rows, req, policy, serial, avd):
    active = [r for r in rows.values() if r.get("owner")]
    if rows.get(serial, {}).get("owner") or any(r["avd"] == avd for r in active):
        raise ValueError("模拟器已登记，先核对归属")
    if sum(r["owner"] == str(req) for r in active) >= policy.get("emulator_limit", 1):
        raise ValueError("本需求的模拟器名额已用完，请复用已有环境")


def preflight(resources, serial, avd, memory_mib):
    """只核对启动前的本地条件。既不启动 ADB，也不创建、占用或启动 AVD。"""
    req, policy = _target(resources, serial, avd)
    if memory_mib <= 0:
        raise ValueError("--memory-mib 须为正整数")
    rows = _read()
    row = rows.get(serial, {})
    if row.get("hold"):
        raise ValueError("模拟器正在保留现场，不能重启")
    if row.get("owner") != str(req) or row.get("avd") != avd:
        _check_new(rows, req, policy, serial, avd)
    limits = capture_pool.capacity()
    free = limits["headroom_mib"]
    need = memory_mib + capture_pool.RESERVE_MIB
    if free is None:
        raise ValueError("无法读取宿主内存，先复用已启动的隔离设备，或核实可用余量后再启动")
    if free < need:
        raise ValueError(f"宿主可用内存余量 {free} MiB，启动并保留系统余量需要 {need} MiB。"
                         "请复用现有设备或等资源恢复后重新预检")
    return {**limits, "required_mib": need, "avd": avd, "serial": serial, "registered": bool(row.get("owner"))}


def update(resources, action, serial, avd, *, purpose="", reason="", idle=False, snapshot=None):
    req, policy = _target(resources, serial, avd)
    with capture_pool.device_lock(serial), capture_pool.lock(REGISTRY.with_suffix(".lock"), wait=5):
        rows = _read()
        row = rows.get(serial, {})
        if action == "bind":
            if not purpose.strip():
                raise ValueError("请登记用途")
            _check_new(rows, req, policy, serial, avd)
        elif row.get("owner") != str(req) or row.get("avd") != avd:
            raise ValueError("只能管理本需求登记的专用模拟器")
        if row.get("hold") and action != "resume":
            raise ValueError("正在保留现场，请先完成核验再解除保留")
        if action in ("save", "restore", "release"):
            _idle(req, idle)
        if action in ("hold", "resume"):
            if not reason.strip():
                raise ValueError("须注明保留或解除原因")
            row.update(hold=reason if action == "hold" else None, reason=reason)
            if action == "resume" and row.get("pending_snapshot"):
                row.setdefault("unconfirmed", []).append(row.pop("pending_snapshot"))
        elif action == "release":
            # 名额随交还释放。保留原快照名和归属，同一需求再次登记时无需重新保存。
            row.update(previous_owner=row["owner"], owner=None, serial=serial)
            del rows[serial]
        elif action == "bind":
            _console(req.parents[1], serial, avd)
            previous = next((k for k, r in rows.items() if k.startswith("released/")
                             and r["previous_owner"] == str(req) and r["avd"] == avd), None)
            row = rows.pop(previous) if previous else {"avd": avd, "snapshots": {}}
            row.update(owner=str(req), purpose=purpose, serial=serial)
            row.pop("previous_owner", None)
        elif action in ("save", "restore"):
            if snapshot not in SNAPSHOTS:
                raise ValueError("只支持空库、已授权和升级前快照")
            tags = row["snapshots"]
            if action == "save" and snapshot in tags:
                raise ValueError("已有同类快照，不覆盖")
            if action == "restore" and snapshot not in tags:
                raise ValueError("当前登记没有该快照")
            tag = tags.get(snapshot) or f"volvra_{snapshot}_{uuid.uuid4().hex}"
            command, _ = _console(req.parents[1], serial, avd)
            op = "save" if action == "save" else "load"
            row.update(hold="快照操作待核实", pending_snapshot={"op": op, "tag": tag}, last_used=_now())
            _write(rows)
            output = android_ui._adb(command, "emu", "avd", "snapshot", op, tag)
            if output.strip().splitlines()[-1:] != [b"OK"] or b"KO:" in output:
                raise ValueError("快照操作未确认完成，请核对设备，不自动重试")
            del row["pending_snapshot"], row["hold"]
            tags[snapshot] = tag
        else:
            raise ValueError("未知操作")
        row.update(last_used=_now(), last_action=action)
        key = f"released/{uuid.uuid4().hex}" if action == "release" else serial
        rows[key] = row
        _write(rows)
        return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("list", "capacity", "preflight", "bind", "hold", "resume",
                                           "save", "restore", "release"))
    parser.add_argument("--resources", type=Path, help="本需求的 flow/capture.json")
    parser.add_argument("--android")
    parser.add_argument("--avd")
    parser.add_argument("--memory-mib", type=int, default=4096, help="预检预计新增的宿主内存，默认 4096 MiB")
    parser.add_argument("--purpose", default="")
    parser.add_argument("--reason", default="")
    parser.add_argument("--snapshot", choices=SNAPSHOTS)
    parser.add_argument("--idle", action="store_true", help="已核实无在途操作、待核验现场和未归档原件")
    args = parser.parse_args(argv)
    try:
        if args.action == "list":
            data = _read()
        elif args.action == "capacity":
            data = capture_pool.capacity()
        elif not args.resources or not args.resources.is_file() or args.resources.name != "capture.json" \
                or args.resources.parent.name != "flow":
            parser.error("请用 --resources 指定本需求的 flow/capture.json")
        elif args.action == "preflight":
            data = preflight(args.resources, args.android, args.avd, args.memory_mib)
        else:
            data = update(args.resources, args.action, args.android, args.avd, purpose=args.purpose,
                          reason=args.reason, idle=args.idle, snapshot=args.snapshot)
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
