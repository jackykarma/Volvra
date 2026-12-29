"""本需求的范围与授权摘要。"""
import re


CHECKLIST = {
    "product-scope": "明确本次交付范围、排除项和验收边界。可逆假设标明依据。",
    "local-commit": "核对已有本地提交约定与本次允许提交的内容。",
    "tools": "如需新增工具，区分安装、配置与实际运行的授权。",
}
# 保留旧键，以便读取、变更和撤回已有的设备限制，不把常规选机列为待答项。
KEYS = (*CHECKLIST, "emulator", "performance-device", "profile-activation")
DEVICE_POLICY = ("常规测试和性能测试在授权范围内自动选机，无需询问用户。测试真机优先，无可用真机且允许回退时，"
                 "默认共用一台已有隔离模拟器。质量团队不得新建、复制或重建模拟器。设备忙时排队，"
                 "缺少符合条件的设备时登记未验证，继续其他检查。")
RESERVED = [
    "仅核对本需求适用且尚未回答的问题。未答、拒绝或自动假设都不授予操作权限。",
    "画像生效须由负责人核对实测结果并明确确认当前版本，不能预批。",
    "不扩大到非测试设备、真实用户数据、清除数据、生产操作、推送、合入、发布或知识生效。",
]
# 仅作误贴拦截，录入前仍须人工脱敏。错误消息不回显原文。
PRIVATE = re.compile(
    r"@|://|[a-z]:[\\/]|(?:/home|/Users|/data|/storage)/|[\x00-\x1f]|\d{11,}|"
    r"bearer\s+\S|(?:password|secret|token|api[-_ ]?key|cookie|账号|口令|密码|密钥|令牌|手机号|序列号)\s*[:：=]",
    re.I,
)


def record(state, key, decision, actor, now):
    """在原需求中追加一条简述。重复执行同一条命令不会增加决定数量。"""
    if state.get("status") not in ("preparing", "running", "paused"):
        raise ValueError("只能在需求准备、执行或暂停期间记录决定")
    if key not in KEYS:
        raise ValueError("请选择本需求的范围或授权事项")
    if actor not in ("human", "auto"):
        raise ValueError("决定来源须为 human 或 auto")
    decision = decision.strip() if isinstance(decision, str) else ""
    if len(decision.splitlines()) != 1:
        raise ValueError("请用一行非空文字简述本次决定")
    if PRIVATE.search(decision):
        raise ValueError("请移除凭据、身份信息、链接或本机路径后再记录")
    previous = next((item for item in reversed(state.get("intake", [])) if item["key"] == key), {})
    if actor == "auto" and (key != "product-scope" or previous.get("actor") == "human"):
        raise ValueError("自动决定仅可记录可逆的产品假设，不能授权或覆盖人的决定")
    if previous.get("actor") == actor and previous.get("decision") == decision:
        return
    state.setdefault("intake", []).append({
        "key": key, "decision": decision, "actor": actor, "at": now,
        "revision": state["revision"], "stage": state["stage"], "status": state["status"],
    })


def brief(state):
    """仅返回本需求每项最新的记录，不推断许可或改变状态。"""
    effective = {item["key"]: item.copy() for item in state.get("intake", [])}
    preparing = state.get("mode") == "auto" and state.get("status") == "preparing"
    return {
        "requirement_id": state["requirement_id"],
        "effective": effective,
        "device_policy": DEVICE_POLICY,
        "checklist": {key: prompt for key, prompt in CHECKLIST.items() if preparing and key not in effective},
        "reserved": RESERVED.copy(),
        "guide": "docs/design/flow-intake.md",
    }
