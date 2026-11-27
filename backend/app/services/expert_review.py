"""专家评审领域服务：按轮次汇总意见，生成回执并联动修缮方案审批待办。

轮次、回执、撤回等账本逻辑放在 ``app.services.review_workflow``，本服务负责
把评审意见的动作接到那套轮次流程上，并保持原有列表/登记行为不变。
"""
from __future__ import annotations

from typing import Any

from app.services import review_workflow as wf
from app.services.base import BaseModuleService
from app.store import store


class ExpertReviewService(BaseModuleService):
    MODULE = "expert_review"
    ENTITY = "评审意见"
    OPERATION_TERM = "开始评审"
    LIST_FIELDS = ["评审方案", "专家姓名", "专业领域", "评审结论", "修改建议", "评审日期", "评审轮次", "备注说明"]
    REQUIRED_FIELDS = ["评审方案", "专家姓名", "专业领域"]
    STATUS_ORDER = ["待评审", "评审中", "已汇总", "需复议"]
    ACTION_RULES = {
        "开始评审": "评审中",
        "汇总意见": "已汇总",
        "发起复议": "需复议",
        "撤回评审": "需复议",
    }
    NEGATIVE_ACTIONS = ["撤回评审"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """登记意见时落定本轮轮次；同轮同专家的重复提交只保留一条待评审记录。"""
        plan = wf.find_plan(values.get("评审方案"))
        round_no = wf.as_int(values.get("评审轮次"), 0)
        if round_no <= 0:
            round_no = wf.current_round(plan)
        values = {**values, "评审轮次": round_no}

        expert = str(values.get("专家姓名", "")).strip()
        if expert:
            for row in store.rows(self.MODULE):
                if (
                    wf.plan_id_of(row) == str(values.get("评审方案", "")).strip()
                    and wf.round_of(row) == round_no
                    and str(row.get("专家姓名", "")).strip() == expert
                    and row.get("status") in ("待评审", "评审中")
                    and not row.get("归档原因")
                ):
                    # 同一轮同一专家已有在途意见，直接复用，不再新增计数。
                    return row, []

        entry, missing = super().create_entry(values)
        if entry is not None:
            entry["评审轮次"] = round_no
            entry.setdefault("归档原因", "")
        return entry, missing

    def prepare_action(self, entry: dict[str, Any], action: str) -> None:
        """轮次动作不预设上下文，由 run_action 按方案当前轮次处理。"""
        return None

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """评审动作按「方案 + 轮次」执行，幂等键带轮次，避免旧请求占本轮资格。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if wf.is_archived(entry) and action in (
            wf.START_ACTIONS | wf.SUMMARY_ACTIONS | wf.RECONSIDER_ACTIONS
        ):
            return None, f"评审意见#{entry_id}是第{wf.round_of(entry)}轮的历史留存，不能参与本轮评审"

        if action in wf.START_ACTIONS:
            return wf.start_review(entry, "开始评审")
        if action in wf.SUMMARY_ACTIONS:
            return wf.summarize_review(entry, "汇总意见")
        if action in wf.RECONSIDER_ACTIONS:
            return wf.reconsider_review(entry, "发起复议")
        if action in wf.WITHDRAW_ACTIONS:
            plan = wf.find_plan(wf.plan_id_of(entry))
            if plan is None:
                return None, f"评审方案#{wf.plan_id_of(entry)}在系统中不存在"
            updated, message = wf.withdraw_review(plan, entry)
            if updated is None:
                return None, message
            return entry, message

        return super().run_action(entry_id, action)

    def cross_module_verify(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> tuple[bool, str]:
        # 轮次动作已由 review_workflow 自行校验，这里保留兜底校验供其他入口复用。
        plan_id = entry.get("评审方案", "")
        plan = wf.find_plan(plan_id)
        if plan is None:
            return False, f"评审方案#{plan_id}在系统中不存在"
        if action == "开始评审" and plan.get("status") not in ("待审核", "已通过", "已驳回"):
            return False, f"方案#{plan_id}状态「{plan.get('status')}」不支持评审"
        return True, ""

    def cross_module_effect(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> list[dict]:
        return []

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        plans: dict[str, dict[str, Any]] = {}
        for row in store.rows(self.MODULE):
            plan_id = wf.plan_id_of(row)
            if not plan_id:
                continue
            info = plans.setdefault(plan_id, {"轮次": {}, "回执": [], "撤回": []})
            round_no = wf.round_of(row)
            info["轮次"].setdefault(round_no, []).append(row.get("专家姓名"))
        for plan_id, info in plans.items():
            info["回执"] = wf.receipts_of(plan_id)
            info["撤回"] = wf.withdrawals_of(plan_id)
        base["pending_reviews"] = [
            {"方案": r.get("评审方案"), "专家": r.get("专家姓名"), "领域": r.get("专业领域"),
             "轮次": wf.round_of(r)}
            for r in store.rows(self.MODULE)
            if r.get("status") in ("待评审", "评审中")
        ]
        base["by_plan"] = plans
        base["rounds"] = [dict(r) for r in store.rows(wf.ROUND_TABLE)]
        base["receipts"] = [dict(r) for r in store.rows(wf.RECEIPT_TABLE)]
        base["withdrawals"] = [dict(r) for r in store.rows(wf.WITHDRAWAL_TABLE)]
        return base
