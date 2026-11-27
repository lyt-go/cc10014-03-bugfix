"""专家评审轮次流转：轮次状态、汇总回执、审批待办与撤回冲突。

专家评审不是一条记录改到底，而是按「方案 + 轮次」组织：

* 每条评审意见带 ``评审轮次``，上一轮的意见原样留在上一轮，不参与本轮汇总；
* 同一轮里同名专家重复提交只计一次，汇总回执只列出本轮去重后的意见；
* 每轮汇总成功生成一张回执，并把回执编号、轮次和结论同步到修缮方案的审批待办；
* 幂等键带上轮次，上一轮「开始评审 / 汇总意见」的旧请求不会占住新一轮的资格；
* 一轮汇总发布后，监理撤回与本轮结果冲突，只登记冲突、不再改写方案的审批结论。

账本放在 store 的 ``_review_*`` 表里（下划线开头，不算业务模块）。
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from app.store import store

START_ACTIONS = {"开始评审", "开始本轮评审"}
SUMMARY_ACTIONS = {"汇总意见", "汇总评审", "生成汇总回执"}
RECONSIDER_ACTIONS = {"发起复议", "复议", "申请复议"}
WITHDRAW_ACTIONS = {"撤回评审", "撤回意见", "撤回汇总", "撤回审核", "撤回", "监理撤回"}

RECEIPT_TABLE = "_review_receipts"
ROUND_TABLE = "_review_rounds"
WITHDRAWAL_TABLE = "_review_withdrawals"
OPINION_MODULE = "expert_review"
PLAN_MODULE = "restoration_plan"


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def today_text() -> str:
    return date.today().isoformat()


def as_int(value: Any, default: int = 0) -> int:
    """把「第2轮」「2」「 2 」这类值统一成整数，解析失败用默认值。"""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    match = re.search(r"\d+", str(value or ""))
    return int(match.group()) if match else default


def round_of(row: dict[str, Any], default: int = 1) -> int:
    return max(1, as_int(row.get("评审轮次"), default))


def plan_id_of(row: dict[str, Any]) -> str:
    return str(row.get("评审方案", "")).strip()


def find_plan(plan_id: Any) -> dict[str, Any] | None:
    key = str(plan_id or "").strip()
    if not key.isdigit():
        return None
    return store.find(PLAN_MODULE, int(key))


def ensure_plan_state(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    """补齐方案上的评审/审批字段，兼容历史数据。"""
    if plan is None:
        return None
    current = as_int(plan.get("当前评审轮次"), 0) or 1
    plan["当前评审轮次"] = max(1, current)
    plan["已发布轮次"] = max(0, as_int(plan.get("已发布轮次"), 0))
    # 「评审轮次」表示当前审批结论实际采用的那一轮，0 表示还没有发布过回执。
    plan["评审轮次"] = max(0, as_int(plan.get("评审轮次"), plan.get("已发布轮次", 0)))
    plan["审批结论"] = plan.get("审批结论") or ""
    plan["汇总回执"] = plan.get("汇总回执") or ""
    plan["审批待办"] = plan.get("审批待办") or ""
    plan["复议轮次"] = max(0, as_int(plan.get("复议轮次"), 0))
    return plan


def current_round(plan: dict[str, Any] | None) -> int:
    ensure_plan_state(plan)
    return int(plan.get("当前评审轮次", 1)) if plan else 1


def published_round(plan: dict[str, Any] | None) -> int:
    ensure_plan_state(plan)
    return int(plan.get("已发布轮次", 0)) if plan else 0


# ── 轮次 / 回执 / 撤回账本 ──

def get_round(plan_id: Any, round_no: int) -> dict[str, Any] | None:
    for row in store.rows(ROUND_TABLE):
        if str(row.get("评审方案")) == str(plan_id) and as_int(row.get("评审轮次")) == round_no:
            return row
    return None


def ensure_round(plan_id: Any, round_no: int) -> dict[str, Any]:
    row = get_round(plan_id, round_no)
    if row is not None:
        return row
    rows = store.rows(ROUND_TABLE)
    row = {
        "id": max((as_int(r.get("id")) for r in rows), default=0) + 1,
        "评审方案": str(plan_id),
        "评审轮次": round_no,
        "status": "进行中",
        "汇总回执": "",
        "开始时间": "",
        "结束时间": "",
    }
    rows.append(row)
    return row


def rounds_of(plan_id: Any) -> list[dict[str, Any]]:
    return sorted(
        (dict(r) for r in store.rows(ROUND_TABLE) if str(r.get("评审方案")) == str(plan_id)),
        key=lambda r: as_int(r.get("评审轮次")),
    )


def receipt_for(plan_id: Any, round_no: int) -> dict[str, Any] | None:
    for row in store.rows(RECEIPT_TABLE):
        if str(row.get("评审方案")) == str(plan_id) and as_int(row.get("评审轮次")) == round_no:
            return row
    return None


def receipts_of(plan_id: Any) -> list[dict[str, Any]]:
    return sorted(
        (dict(r) for r in store.rows(RECEIPT_TABLE) if str(r.get("评审方案")) == str(plan_id)),
        key=lambda r: as_int(r.get("评审轮次")),
    )


def withdrawal_for(plan_id: Any, round_no: int) -> dict[str, Any] | None:
    for row in store.rows(WITHDRAWAL_TABLE):
        if str(row.get("评审方案")) == str(plan_id) and as_int(row.get("评审轮次")) == round_no:
            return row
    return None


def withdrawals_of(plan_id: Any) -> list[dict[str, Any]]:
    return sorted(
        (dict(r) for r in store.rows(WITHDRAWAL_TABLE) if str(r.get("评审方案")) == str(plan_id)),
        key=lambda r: as_int(r.get("评审轮次")),
    )


# ── 本轮意见 ──

def opinions_of(plan_id: Any, round_no: int) -> list[dict[str, Any]]:
    """只取「本方案 + 本轮」的意见，上一轮同名专家不会混进来。"""
    return [
        row for row in store.rows(OPINION_MODULE)
        if plan_id_of(row) == str(plan_id) and round_of(row) == round_no
    ]


def dedupe_opinions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一轮同名专家只保留最后提交的一条。"""
    latest: dict[str, dict[str, Any]] = {}
    for row in sorted(rows, key=lambda r: as_int(r.get("id"))):
        name = str(row.get("专家姓名", "")).strip()
        if not name:
            continue
        latest[name] = row
    return list(latest.values())


def _submitted_names(rows: list[dict[str, Any]]) -> set[str]:
    names = set()
    for row in rows:
        if row.get("status") in ("评审中", "已汇总"):
            name = str(row.get("专家姓名", "")).strip()
            if name:
                names.add(name)
    return names


def roster_of(plan_id: Any, round_no: int) -> list[str]:
    """本轮应到专家：本轮已登记的人 + 前几轮出现过的人。"""
    names: list[str] = []
    for row in store.rows(OPINION_MODULE):
        if plan_id_of(row) != str(plan_id):
            continue
        if round_of(row) > round_no:
            continue
        name = str(row.get("专家姓名", "")).strip()
        if name and name not in names:
            names.append(name)
    return names


def evaluate_round(plan_id: Any, round_no: int) -> dict[str, Any]:
    """检查本轮是否具备汇总条件，并给出缺失的专家。"""
    rows = opinions_of(plan_id, round_no)
    deduped = dedupe_opinions(rows)
    submitted = _submitted_names(rows)
    roster = roster_of(plan_id, round_no)
    missing = [name for name in roster if name not in submitted]
    return {
        "评审方案": str(plan_id),
        "评审轮次": round_no,
        "意见": deduped,
        "原始意见数": len(rows),
        "去重意见数": len(deduped),
        "应到专家": roster,
        "已提交专家": [name for name in roster if name in submitted],
        "缺失专家": missing,
        "ready": bool(deduped) and not missing,
    }


def _missing_message(round_no: int, evaluation: dict[str, Any]) -> str:
    missing = evaluation["缺失专家"]
    if missing:
        return (
            f"第{round_no}轮评审尚缺{len(missing)}位专家意见："
            f"{'、'.join(missing)}，暂不能汇总"
        )
    if not evaluation["意见"]:
        return f"第{round_no}轮评审还没有任何专家登记意见，暂不能汇总"
    return f"第{round_no}轮评审暂不满足汇总条件"


# ── 与方案审批的同步 ──

def _sync_plan_after_summary(
    plan: dict[str, Any], round_no: int, receipt: dict[str, Any]
) -> None:
    ensure_plan_state(plan)
    plan["status"] = "已通过"
    plan["pending"] = False
    plan["abnormal"] = False
    plan["评审轮次"] = round_no
    plan["已发布轮次"] = round_no
    plan["汇总回执"] = receipt["回执编号"]
    plan["审批结论"] = "通过"
    plan["审批待办"] = (
        f"第{round_no}轮专家评审已汇总（回执{receipt['回执编号']}），结论：通过"
    )
    # 方案通过后，关联勘查同步为已复核（与原联动保持一致）。
    survey = find_survey(plan)
    if survey is not None:
        survey["status"] = "已复核"
        survey["pending"] = False


def find_survey(plan: dict[str, Any]) -> dict[str, Any] | None:
    survey_id = str(plan.get("对应勘查", "")).strip()
    if not survey_id.isdigit():
        return None
    return store.find("building_survey", int(survey_id))


def _new_receipt(
    plan: dict[str, Any], round_no: int, evaluation: dict[str, Any]
) -> dict[str, Any]:
    rows = store.rows(RECEIPT_TABLE)
    receipt_no = f"RCPT-{plan.get('id')}-R{round_no}"
    receipt = {
        "id": max((as_int(r.get("id")) for r in rows), default=0) + 1,
        "回执编号": receipt_no,
        "评审方案": str(plan.get("id")),
        "方案编号": plan.get("方案编号", ""),
        "评审轮次": round_no,
        "汇总结论": "通过",
        "结论说明": f"第{round_no}轮专家评审意见已汇总",
        "意见数": evaluation["去重意见数"],
        "原始意见数": evaluation["原始意见数"],
        "专家意见": [
            {
                "评审意见ID": row.get("id"),
                "专家姓名": row.get("专家姓名"),
                "专业领域": row.get("专业领域"),
                "评审结论": row.get("评审结论"),
                "评审轮次": round_no,
            }
            for row in evaluation["意见"]
        ],
        "缺失专家": [],
        "status": "已发布",
        "发布时间": now_text(),
        "生成日期": today_text(),
    }
    rows.append(receipt)
    return receipt


# ── 动作：开始评审 ──

def start_review(entry: dict[str, Any], action: str = "开始评审") -> tuple[dict[str, Any] | None, str]:
    plan = find_plan(plan_id_of(entry))
    if plan is None:
        return None, f"评审方案#{plan_id_of(entry)}在系统中不存在"
    ensure_plan_state(plan)
    plan_key = f"{PLAN_MODULE}:{plan.get('id')}"
    if not store.acquire_resource(plan_key):
        return None, "方案正在被其他评审操作处理，请稍后重试"
    try:
        round_no = current_round(plan)
        scope = f"round-{round_no}"
        if store.check_idempotent(OPINION_MODULE, as_int(entry.get("id")), action, scope):
            return entry, f"操作「{action}」已执行过，当前状态：{entry.get('status', '')}"

        if plan.get("status") not in ("待审核", "已通过", "已驳回"):
            return None, f"方案#{plan.get('id')}状态「{plan.get('status')}」不支持评审"

        round_row = get_round(plan.get("id"), round_no)
        if round_row is not None and round_row.get("status") == "已汇总":
            return None, f"第{round_no}轮评审已汇总，如需继续评审请先发起复议"
        if round_row is not None and round_row.get("status") == "已撤回":
            return None, f"第{round_no}轮评审已被监理撤回，请先发起复议后再开始下一轮"
        if plan.get("status") == "已驳回" and round_no <= published_round(plan):
            return None, "方案处于驳回状态，请先发起复议开启新一轮评审"

        entry_round = round_of(entry)
        if entry_round != round_no:
            _archive_opinion(entry, entry_round)
            entry["评审轮次"] = round_no
            entry["评审结论"] = ""
            entry["修改建议"] = ""
            entry["评审日期"] = ""

        entry["status"] = "评审中"
        entry["pending"] = True
        entry["abnormal"] = False
        round_row = ensure_round(plan.get("id"), round_no)
        round_row["status"] = "进行中"
        round_row["开始时间"] = round_row.get("开始时间") or now_text()

        store.mark_idempotent(OPINION_MODULE, as_int(entry.get("id")), action, scope)
        return entry, f"第{round_no}轮评审已开始（专家：{entry.get('专家姓名', '')}）"
    finally:
        store.release_resource(plan_key)


def _archive_opinion(entry: dict[str, Any], old_round: int) -> dict[str, Any]:
    """把上一轮意见复制成历史记录，原记录随后承接新一轮。

    历史记录保留原评审轮次和结论，因此本轮汇总不会把上一轮同名专家算进来。
    """
    plan_id = plan_id_of(entry)
    expert = str(entry.get("专家姓名", "")).strip()
    rows = store.rows(OPINION_MODULE)
    exists = any(
        plan_id_of(row) == plan_id
        and round_of(row) == old_round
        and str(row.get("专家姓名", "")).strip() == expert
        and row.get("归档原因")
        for row in rows
    )
    if exists:
        return entry
    snapshot = dict(entry)
    snapshot["id"] = max((as_int(r.get("id")) for r in rows), default=0) + 1
    snapshot["评审轮次"] = old_round
    # 原样保留上一轮的结论与状态，只标记为历史留存，不冒充本轮意见。
    snapshot["pending"] = False
    snapshot["归档原因"] = f"第{old_round}轮评审意见留存"
    rows.append(snapshot)
    return snapshot


def is_archived(entry: dict[str, Any]) -> bool:
    return bool(entry.get("归档原因"))


# ── 动作：汇总意见 ──

def summarize_review(
    entry: dict[str, Any], action: str = "汇总意见"
) -> tuple[dict[str, Any] | None, str]:
    plan = find_plan(plan_id_of(entry))
    if plan is None:
        return None, f"评审方案#{plan_id_of(entry)}在系统中不存在"
    ensure_plan_state(plan)
    plan_key = f"{PLAN_MODULE}:{plan.get('id')}"
    if not store.acquire_resource(plan_key):
        return None, "方案正在被其他评审操作处理，请稍后重试"
    try:
        round_no = current_round(plan)
        scope = f"round-{round_no}"

        existing = receipt_for(plan.get("id"), round_no)
        if existing is not None:
            store.mark_idempotent(OPINION_MODULE, as_int(entry.get("id")), action, scope)
            return entry, (
                f"第{round_no}轮评审已汇总（回执{existing['回执编号']}），未重复生成回执"
            )

        if store.check_idempotent(OPINION_MODULE, as_int(entry.get("id")), action, scope):
            return entry, f"操作「{action}」已执行过，当前状态：{entry.get('status', '')}"

        round_row = get_round(plan.get("id"), round_no)
        if round_row is not None and round_row.get("status") == "已撤回":
            return None, f"第{round_no}轮评审已被监理撤回，不能汇总，请先发起复议"
        if round_row is not None and round_row.get("status") == "已复议":
            return None, f"第{round_no}轮评审已发起复议，汇总清单停留在原轮次"

        evaluation = evaluate_round(plan.get("id"), round_no)
        if not evaluation["ready"]:
            return None, _missing_message(round_no, evaluation)

        receipt = _new_receipt(plan, round_no, evaluation)

        # 本轮所有启动过的意见都标记为已汇总；去重后的清单才进入回执。
        for row in opinions_of(plan.get("id"), round_no):
            if row.get("status") in ("评审中", "待评审"):
                row["status"] = "已汇总"
                row["pending"] = False
        for row in evaluation["意见"]:
            row["status"] = "已汇总"
            row["pending"] = False

        round_row = ensure_round(plan.get("id"), round_no)
        round_row["status"] = "已汇总"
        round_row["汇总回执"] = receipt["回执编号"]
        round_row["结束时间"] = now_text()

        _sync_plan_after_summary(plan, round_no, receipt)
        entry["status"] = "已汇总"
        entry["pending"] = False
        store.mark_idempotent(OPINION_MODULE, as_int(entry.get("id")), action, scope)
        return entry, (
            f"第{round_no}轮专家评审已汇总，回执{receipt['回执编号']}，"
            f"已同步到修缮方案审批待办"
        )
    finally:
        store.release_resource(plan_key)


# ── 动作：发起复议 ──

def reconsider_review(
    entry: dict[str, Any], action: str = "发起复议"
) -> tuple[dict[str, Any] | None, str]:
    plan = find_plan(plan_id_of(entry))
    if plan is None:
        return None, f"评审方案#{plan_id_of(entry)}在系统中不存在"
    ensure_plan_state(plan)
    plan_key = f"{PLAN_MODULE}:{plan.get('id')}"
    if not store.acquire_resource(plan_key):
        return None, "方案正在被其他评审操作处理，请稍后重试"
    try:
        # 复议针对「这条意见所在的轮次」，而不是方案可能已顺延的当前轮次。
        round_no = round_of(entry)
        plan_round = current_round(plan)
        if round_no > plan_round:
            round_no = plan_round
        scope = f"round-{round_no}"
        if as_int(plan.get("复议轮次")) == round_no:
            return entry, f"第{round_no}轮评审已发起复议，当前等待第{round_no + 1}轮评审"
        if store.check_idempotent(OPINION_MODULE, as_int(entry.get("id")), action, scope):
            return entry, f"操作「{action}」已执行过，当前状态：{entry.get('status', '')}"

        if not opinions_of(plan.get("id"), round_no):
            return None, f"第{round_no}轮评审尚无专家意见，无法发起复议"

        # 原轮次意见原样保留，只把状态改为需复议。
        for row in opinions_of(plan.get("id"), round_no):
            if row.get("status") in ("评审中", "已汇总", "待评审"):
                row["status"] = "需复议"
                row["pending"] = True

        round_row = ensure_round(plan.get("id"), round_no)
        round_row["status"] = "已复议"
        round_row["结束时间"] = now_text()

        plan["status"] = "已驳回"
        plan["pending"] = True
        plan["abnormal"] = True
        plan["复议轮次"] = round_no
        plan["当前评审轮次"] = round_no + 1
        plan["审批结论"] = "需复议"
        plan["审批待办"] = (
            f"第{round_no}轮评审已发起复议，等待第{round_no + 1}轮专家评审"
        )

        entry["status"] = "需复议"
        entry["pending"] = True
        store.mark_idempotent(OPINION_MODULE, as_int(entry.get("id")), action, scope)
        return entry, f"第{round_no}轮评审已发起复议，下一轮为第{round_no + 1}轮"
    finally:
        store.release_resource(plan_key)


# ── 动作：监理撤回 ──

def withdraw_review(
    plan: dict[str, Any], entry: dict[str, Any] | None = None
) -> tuple[dict[str, Any] | None, str]:
    """撤回当前轮评审。

    同一（方案, 轮次）的撤回请求只处理一次；断线重发只登记重复次数。
    若本轮汇总回执已经发布，撤回与本轮结论冲突：只登记冲突，不改写方案结论。
    """
    ensure_plan_state(plan)
    plan_key = f"{PLAN_MODULE}:{plan.get('id')}"
    if not store.acquire_resource(plan_key):
        return None, "方案正在被其他评审操作处理，请稍后重试"
    try:
        round_no = current_round(plan)
        req_round = as_int((entry or {}).get("评审轮次"), 0)
        if req_round and req_round != round_no:
            # 撤回请求是上一轮发出的；那一轮的结论已发布，不能回头改写当前轮。
            receipt = receipt_for(plan.get("id"), req_round)
            published = published_round(plan)
            if receipt is not None or published >= req_round:
                return None, (
                    f"撤回请求针对第{req_round}轮，该轮回执"
                    f"{receipt['回执编号'] if receipt else plan.get('汇总回执', '')}已发布，"
                    f"不能继续处理；方案采用第{published}轮结论"
                )
            return None, f"撤回请求针对第{req_round}轮，当前已进入第{round_no}轮，原请求已失效"

        existing = withdrawal_for(plan.get("id"), round_no)
        if existing is not None:
            existing["重复次数"] = as_int(existing.get("重复次数")) + 1
            existing["最近重复时间"] = now_text()
            if existing.get("status") == "冲突未生效":
                return None, (
                    f"第{round_no}轮撤回请求已记录为与本轮汇总结果冲突，不能继续处理；"
                    f"方案采用第{existing.get('采用轮次')}轮结论"
                )
            return None, f"第{round_no}轮撤回已处理，重复请求不再生效"

        receipt = receipt_for(plan.get("id"), round_no)
        round_row = get_round(plan.get("id"), round_no)
        published = published_round(plan)
        # 本轮结果（回执/已汇总）一旦发布，撤回就与本轮结论冲突。
        conflict = (
            receipt is not None
            or (round_row is not None and round_row.get("status") == "已汇总")
        )

        rows = store.rows(WITHDRAWAL_TABLE)
        record = {
            "id": max((as_int(r.get("id")) for r in rows), default=0) + 1,
            "评审方案": str(plan.get("id")),
            "方案编号": plan.get("方案编号", ""),
            "评审轮次": round_no,
            "监理": (entry or {}).get("监理", "") or "监理",
            "原因": (entry or {}).get("备注说明", "") or "监理撤回",
            "首次请求时间": now_text(),
            "最近重复时间": "",
            "重复次数": 0,
        }
        rows.append(record)

        if conflict:
            receipt_no = receipt.get("回执编号") if receipt else plan.get("汇总回执", "")
            record["status"] = "冲突未生效"
            record["采用轮次"] = published if published else round_no
            record["现结论"] = plan.get("审批结论", "通过")
            record["采用回执"] = receipt_no
            # 方案只保留一个能说明当前评审资格的结论：已发布结论不被撤回覆盖。
            return None, (
                f"第{round_no}轮汇总回执{receipt_no or ''}已发布，监理撤回与本轮结果冲突，"
                f"未生效；方案仍采用第{record['采用轮次']}轮结论"
            )

        record["status"] = "已处理"
        record["采用轮次"] = 0
        record["现结论"] = "已撤回"
        record["采用回执"] = ""

        for row in opinions_of(plan.get("id"), round_no):
            if row.get("status") in ("评审中", "已汇总", "待评审"):
                row["status"] = "需复议"
                row["pending"] = True
        if round_row is not None:
            round_row["status"] = "已撤回"
            round_row["结束时间"] = now_text()

        plan["status"] = "已驳回"
        plan["pending"] = True
        plan["abnormal"] = True
        plan["审批结论"] = "已撤回"
        plan["审批待办"] = f"第{round_no}轮评审已被监理撤回，等待发起复议"
        return (entry if entry is not None else plan), f"第{round_no}轮评审已撤回，方案退回待复议"
    finally:
        store.release_resource(plan_key)


# ── 方案驳回后的轮次推进 ──

def mark_plan_rejected(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """方案被驳回时，把当前轮意见标为需复议，并开启下一轮资格。"""
    ensure_plan_state(plan)
    round_no = current_round(plan)
    rows = opinions_of(plan.get("id"), round_no)
    if not rows:
        return []
    effects: list[dict[str, Any]] = []
    for row in rows:
        if row.get("status") in ("评审中", "已汇总", "待评审"):
            row["status"] = "需复议"
            row["pending"] = True
            effects.append(dict(row))
    plan["复议轮次"] = round_no
    plan["当前评审轮次"] = round_no + 1
    plan["审批结论"] = "需复议"
    plan["审批待办"] = f"方案已驳回，等待第{round_no + 1}轮专家评审"
    round_row = ensure_round(plan.get("id"), round_no)
    round_row["status"] = "已复议"
    round_row["结束时间"] = now_text()
    return effects


def approval_view(plan: dict[str, Any] | None) -> dict[str, Any]:
    """修缮方案审核入口看到的唯一结论。"""
    if plan is None:
        return {}
    ensure_plan_state(plan)
    round_no = int(plan.get("评审轮次", 0) or 0)
    receipt = receipt_for(plan.get("id"), round_no) if round_no else None
    return {
        "方案ID": plan.get("id"),
        "方案编号": plan.get("方案编号", ""),
        "方案状态": plan.get("status", ""),
        "采用轮次": round_no,
        "评审轮次": round_no,
        "当前评审轮次": int(plan.get("当前评审轮次", 1) or 1),
        "已发布轮次": int(plan.get("已发布轮次", 0) or 0),
        "审批结论": plan.get("审批结论", ""),
        "汇总回执": plan.get("汇总回执", ""),
        "审批待办": plan.get("审批待办", ""),
        "回执": dict(receipt) if receipt else None,
        "结论说明": (
            f"采用第{round_no}轮汇总回执{plan.get('汇总回执', '')}"
            if receipt else (plan.get("审批待办") or "尚无已发布的评审结论")
        ),
    }
