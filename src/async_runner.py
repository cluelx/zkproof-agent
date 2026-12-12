"""跨线程运行协程的入口。

Windows 上 Streamlit（tornado）会把全局事件循环策略设为 Selector，
而 SDK 需要用 asyncio 起 CLI 子进程，Selector 不支持子进程（NotImplementedError）。
所以在工作线程里必须显式切回 Proactor，并在结束后还原，避免影响 Streamlit 自身。
"""
from __future__ import annotations

import asyncio
import sys
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    if sys.platform != "win32":
        return asyncio.run(coro)

    original = asyncio.get_event_loop_policy()
    proactor = asyncio.WindowsProactorEventLoopPolicy()
    switched = not isinstance(original, asyncio.WindowsProactorEventLoopPolicy)
    if switched:
        asyncio.set_event_loop_policy(proactor)
    try:
        return asyncio.run(coro)
    finally:
        if switched:
            asyncio.set_event_loop_policy(original)
