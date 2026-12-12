"""会话层：一个会话 = 一串消息 + 一个真实的 SDK session_id。

关键点：上下文继承由 SDK 的 `--resume <session_id>` 完成，本模块只负责
「记住 session_id、把每轮消息落库、把工具结果整理成卡片」，不重放历史文本。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from . import store, ui_cards
from .agent_backend import Budget, CodeBuddyBackend
from .config import MODEL


@dataclass
class ChatReply:
    conv_id: str
    task_id: str
    status: str
    text: str
    events: list[dict] = field(default_factory=list)
    cards: list[dict] = field(default_factory=list)
    session_id: str | None = None
    session_reused: bool = False
    budget: dict[str, Any] | None = None
    error: str | None = None


class ChatSession:
    def __init__(self, model: str = MODEL, backend_factory: Callable[..., Any] | None = None):
        self.model = model
        # 便于离线测试注入假 backend，不触达模型
        self._backend_factory = backend_factory or CodeBuddyBackend

    # ---------------- 会话管理 ----------------

    def create(self, title: str = "新会话") -> dict[str, Any]:
        return store.new_conversation(title, self.model)

    def conversations(self, limit: int = 30) -> list[dict[str, Any]]:
        return store.list_conversations(limit)

    def ensure(self, conv_id: str | None, first_message: str = "") -> dict[str, Any]:
        if conv_id:
            try:
                return store.get_conversation(conv_id)
            except KeyError:
                pass
        return self.create(first_message[:40] or "新会话")

    def messages(self, conv_id: str) -> list[dict[str, Any]]:
        return store.list_messages(conv_id)

    # ---------------- 一轮对话 ----------------

    async def send(
        self,
        conv_id: str,
        text: str,
        *,
        on_event: Callable[[dict], None] | None = None,
        allow_proof: bool = False,
        role: str = "main",
    ) -> ChatReply:
        conv = store.get_conversation(conv_id)
        history = store.list_messages(conv_id, limit=12)
        if not history:  # 首条消息用于会话标题
            store.update_conversation(conv_id, title=text[:40])

        store.add_message(conv_id, "user", text)
        collected: list[dict] = []

        def relay(event: dict) -> None:
            collected.append(event)
            if on_event:
                on_event(event)

        backend = self._backend_factory(model=self.model, on_event=relay, budget=Budget())
        if isinstance(backend, CodeBuddyBackend):
            backend.workspace_key = conv_id
        result = await backend.run(
            text,
            role=role,
            allow_proof=allow_proof,
            resume=conv.get("session_id"),
            history=history,
        )

        if result.session_id:
            store.update_conversation(conv_id, session_id=result.session_id)
        if result.text or collected:
            store.add_message(
                conv_id,
                "assistant",
                result.text or result.error or "本轮未返回正文，请查看工具记录。",
                task_id=result.task_id,
                meta={"session_id": result.session_id, "status": result.status},
            )

        return ChatReply(
            conv_id=conv_id,
            task_id=result.task_id,
            status=result.status,
            text=result.text,
            events=collected,
            cards=cards_from_events(collected),
            session_id=result.session_id,
            session_reused=result.session_reused,
            budget=result.budget,
            error=result.error,
        )

    # ---------------- 审批 ----------------

    def approve(self, conv_id: str, approval_id: str) -> dict[str, Any]:
        """用户点「批准」= 授权；执行仍由模型在下一轮调用 run_proof_demo 完成。"""
        before = store.get_approval(approval_id)
        if before["params"].get("workspace",conv_id) != conv_id:
            raise PermissionError("审批单不属于本会话")
        item = store.approve_approval(approval_id)
        store.add_message(
            conv_id,
            "system",
            f"用户已批准审批单 {approval_id}（模板 {item['template_id']}），实验尚未执行。",
            meta={"approval_id": approval_id, "event": "approved"},
        )
        return item

    def reject(self, conv_id: str, approval_id: str) -> None:
        if store.get_approval(approval_id)["params"].get("workspace",conv_id)!=conv_id:
            raise PermissionError("审批单不属于本会话")
        with store.connect() as con:
            con.execute("UPDATE approvals SET status='rejected' WHERE approval_id=? AND status='pending'", (approval_id,))
        store.add_message(
            conv_id,
            "system",
            f"用户拒绝审批单 {approval_id}，实验不执行。",
            meta={"approval_id": approval_id, "event": "rejected"},
        )


def cards_from_events(events: list[dict]) -> list[dict]:
    """把本轮工具返回压成界面卡片；只保留成功的真实结果。"""
    cards: list[dict] = []
    for event in events:
        if event.get("event_type") != "tool_completed":
            continue
        payload = event.get("payload") or {}
        card = payload.get("card")
        if not card:
            card = ui_cards.build(payload.get("tool", ""), None)
        if card:
            card["elapsed_ms"] = event.get("elapsed_ms")
            card["seq"] = event.get("seq")
            cards.append(card)
    return cards


def pending_approvals(conv_id: str) -> list[dict[str, Any]]:
    """从消息流里找出本会话尚未批准的审批单。"""
    out, seen = [], set()
    for msg in store.list_messages(conv_id):
        meta = msg.get("meta") or {}
        if meta.get("event") == "approved":
            seen.add(meta.get("approval_id"))
    for msg in store.list_messages(conv_id):
        if msg["role"] != "assistant" or not msg.get("task_id"):
            continue
        for event in store.task_events(msg["task_id"]):
            payload = event.get("payload") or {}
            if event.get("event_type") != "approval_requested":
                continue
            apv_id = payload.get("approval_id")
            if not apv_id or apv_id in seen:
                continue
            try:
                item = store.get_approval(apv_id)
            except KeyError:
                continue
            if item["status"] == "pending":
                out.append(item)
    return out
