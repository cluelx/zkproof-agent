import asyncio, sys
from src import store
from src.chat import ChatSession, pending_approvals


async def main():
    store.init_db()
    c = ChatSession()
    for prompt in sys.argv[1:]:
        cid = c.create("Demo · " + prompt[:22])["conv_id"]
        print(cid, flush=True)
        r = await c.send(cid, prompt)
        print(
            r.status,
            r.error,
            r.text[:300],
            [
                (e["event_type"], e["payload"]["tool"])
                for e in r.events
                if e["event_type"] in ("tool_completed", "tool_failed")
            ],
            flush=True,
        )
        print([a["approval_id"] for a in pending_approvals(cid)], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
