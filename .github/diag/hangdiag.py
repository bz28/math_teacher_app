"""DIAGNOSTIC ONLY (never merged): when a test runs past HANG_S seconds,
dump every asyncio task's stack, every thread, and pg_stat_activity to
/tmp/hangdiag, then kill the worker so the run ends."""
import asyncio, gc, os, sys, threading, time, traceback
import pytest

HANG_S = float(os.environ.get("HANG_S", "120"))
_state = {"node": None, "t": 0.0, "done": False}

def _dump():
    os.makedirs("/tmp/hangdiag", exist_ok=True)
    w = os.environ.get("PYTEST_XDIST_WORKER", "main")
    out = open(f"/tmp/hangdiag/{w}-{int(time.time())}.txt", "w")
    out.write(f"HUNG {HANG_S}s in: {_state['node']}\n")
    loops = [o for o in gc.get_objects() if isinstance(o, asyncio.AbstractEventLoop) and not o.is_closed()]
    for loop in loops:
        out.write(f"\n##### loop {loop!r} running={loop.is_running()}\n")
        try:
            tasks = list(asyncio.all_tasks(loop))
        except Exception as e:
            out.write(f"all_tasks err {e}\n"); tasks = []
        for t in tasks:
            out.write(f"\n--- task {t!r}\n")
            for f in t.get_stack(limit=60):
                out.write("".join(traceback.format_stack(f, limit=1)))
            cr = t.get_coro()
            # Walk the await chain for coroutines get_stack can't see past.
            depth = 0
            while cr is not None and depth < 80:
                fr = getattr(cr, "cr_frame", None) or getattr(cr, "ag_frame", None) or getattr(cr, "gi_frame", None)
                if fr is not None:
                    out.write(f"   await-chain: {fr.f_code.co_filename}:{fr.f_lineno} {fr.f_code.co_name}\n")
                cr = getattr(cr, "cr_await", None) or getattr(cr, "gi_yieldfrom", None)
                depth += 1
    for tid, fr in sys._current_frames().items():
        out.write(f"\n=== thread {tid}\n" + "".join(traceback.format_stack(fr)))
    async def pg():
        import asyncpg
        c = await asyncpg.connect("postgresql://mathapp:mathapp@localhost:5432/postgres")
        rows = await c.fetch(
            "select pid, datname, state, wait_event_type, wait_event, pg_blocking_pids(pid) b,"
            " now()-xact_start xage, now()-state_change sage, left(query,400) q from pg_stat_activity"
            " where datname like 'mathapp_test%'")
        for r in rows:
            out.write("\n" + repr(dict(r)))
        locks = await c.fetch("select l.pid, l.locktype, l.mode, l.granted, l.relation::regclass::text rel, d.datname from pg_locks l left join pg_database d on d.oid=l.database where d.datname like 'mathapp_test%' order by granted, pid")
        out.write("\n\nLOCKS\n")
        for r in locks:
            out.write(repr(dict(r)) + "\n")
        await c.close()
    try:
        asyncio.run(pg())
    except Exception as e:
        out.write(f"pg err {e!r}")
    out.close()

def _watch():
    while True:
        time.sleep(2)
        if _state["node"] and not _state["done"] and time.time() - _state["t"] > HANG_S:
            _state["done"] = True
            _dump()
            os._exit(3)

threading.Thread(target=_watch, daemon=True).start()

@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    _state.update(node=item.nodeid, t=time.time(), done=False)
