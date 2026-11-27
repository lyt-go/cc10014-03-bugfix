"""修缮方案领域服务：基于勘查记录编制方案，已通过方案作为材料核验的工艺基准。

评审结论与专家评审共用 ``review_workflow`` 的轮次账本：方案上的「评审轮次」
永远是当前审批实际采用的那一轮，汇总回执同步写入审批待办。
"""
from __future__ import annotations

from typing import Any

from app.services import review_workflow as wf
from app.services.base import BaseModuleService
from app.store import store


class RestorationPlanService(BaseModuleService):
    MODULE = "restoration_plan"
    ENTITY = "修缮方案"
    OPERATION_TERM = "提交审核"
    LIST_FIELDS = ["方案编号", "对应勘查", "修缮工艺", "材料清单", "工期预估", "编制人", "方案版本", "备注说明", "评审轮次", "审批结论", "汇总回执"]
    REQUIRED_FIELDS = ["方案编号", "对应勘查", "修缮工艺"]
    STATUS_ORDER = ["编制中", "待审核", "已通过", "已驳回"]
    ACTION_RULES = {"提交审核": "待审核", "审核通过": "已通过", "驳回方案": "已驳回"}
    NEGATIVE_ACTIONS = ["驳回方案"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is not None:
            wf.ensure_plan_state(entry)
        return entry, missing

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        """列表里的每行都补齐评审轮次/回执字段，前端看到的轮次与审批一致。"""
        rows, total = super().list_entries(**kwargs)
        for row in rows:
            wf.ensure_plan_state(row)
        return rows, total

    def prepare_action(self, entry: dict[str, Any], action: str) -> None:
        """提交审核视为开启新一轮：上一轮已汇总的旧资格不延续到本轮。"""
        wf.ensure_plan_state(entry)
        if action == "提交审核":
            round_no = wf.current_round(entry)
            if wf.receipt_for(entry["id"], round_no) is not None:
                entry["当前评审轮次"] = round_no + 1

    def idempotency_scope(self, entry: dict[str, Any], action: str) -> str | int | None:
        """方案的评审类动作按「轮次」幂等，新一轮仍可再次提交/通过。"""
        wf.ensure_plan_state(entry)
        if action in ("提交审核", "审核通过", "驳回方案"):
            return f"round-{wf.current_round(entry)}"
        return None

    def cross_module_verify(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> tuple[bool, str]:
        wf.ensure_plan_state(entry)
        if action == "提交审核":
            # 关联勘查必须是"已提交"或"已复核"
            survey_id = entry.get("对应勘查", "")
            if survey_id:
                survey = store.find("building_survey", int(survey_id)) if survey_id.isdigit() else None
                if survey and survey.get("status") not in ("已提交", "已复核"):
                    return False, f"关联勘查{survey_id}状态为「{survey.get('status', '')}」，需先提交勘查记录"
            # 重新提交若落在已汇总的轮次，顺延到下一轮。
            round_no = wf.current_round(entry)
            if wf.receipt_for(entry_id, round_no) is not None:
                entry["当前评审轮次"] = round_no + 1
        if action == "审核通过":
            # 没有专家评审的方案维持原有直达通过；有评审的方案才按轮次核对回执。
            reviews = store.query_by_field("expert_review", "评审方案", str(entry_id))
            if not reviews:
                return True, ""
            round_no = wf.current_round(entry)
            round_row = wf.get_round(entry_id, round_no)
            if round_row is not None and round_row.get("status") == "已撤回":
                return False, f"第{round_no}轮评审已被监理撤回，需发起复议后重新评审"
            if round_row is not None and round_row.get("status") == "已复议":
                return False, f"第{round_no}轮评审已发起复议，请先完成第{round_no + 1}轮评审"
            # 只有当前轮已汇总且没有缺专家时才允许通过，且必须与本轮回执一致。
            evaluation = wf.evaluate_round(entry_id, round_no)
            receipt = wf.receipt_for(entry_id, round_no)
            if receipt is None:
                if not evaluation["ready"]:
                    return False, wf._missing_message(round_no, evaluation)
                return False, f"第{round_no}轮专家评审尚未汇总，无法审核通过"
            if wf.published_round(entry) != round_no or entry.get("汇总回执") != receipt["回执编号"]:
                return False, (
                    f"方案审批结论停留在第{wf.published_round(entry)}轮，"
                    f"请先汇总第{round_no}轮评审"
                )
            if evaluation["缺失专家"]:
                return False, wf._missing_message(round_no, evaluation)
        return True, ""

    def cross_module_effect(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> list[dict]:
        wf.ensure_plan_state(entry)
        effects: list[dict] = []
        if action == "审核通过":
            # 方案确认时把当前轮回执按要求补登，保持清单与审批结论一致。
            round_no = wf.current_round(entry)
            receipt = wf.receipt_for(entry_id, round_no)
            if receipt is not None:
                entry["评审轮次"] = round_no
                entry["已发布轮次"] = round_no
                entry["汇总回执"] = receipt["回执编号"]
                entry["审批结论"] = "通过"
                entry["审批待办"] = (
                    f"第{round_no}轮专家评审已审核通过（回执{receipt['回执编号']}）"
                )
                effects.append(dict(entry))
        elif action == "驳回方案":
            # 驳回后原轮次意见保留，方案开启下一轮资格。
            effects.extend(wf.mark_plan_rejected(entry))
            entry["审批待办"] = entry.get("审批待办", "")
        return effects

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        for row in store.rows(self.MODULE):
            wf.ensure_plan_state(row)
        base["approved_plans"] = [
            {"id": r.get("id"), "工艺要求": r.get("方案编号"), "材料清单": r.get("材料清单")}
            for r in store.rows(self.MODULE) if r.get("status") == "已通过"
        ]
        base["review_rounds"] = {
            str(r.get("id")): wf.rounds_of(r.get("id")) for r in store.rows(self.MODULE)
        }
        base["review_receipts"] = {
            str(r.get("id")): wf.receipts_of(r.get("id")) for r in store.rows(self.MODULE)
        }
        return base
