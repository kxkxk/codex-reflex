"""Shared plugin lifecycle. Only compact reason codes enter the journal."""

from time import perf_counter_ns
from metrics import record, state


class Stop(Exception):
    def __init__(self, reason, status="blocked"):
        super().__init__(reason)
        self.reason = reason
        self.status = status


def require(ok, reason):
    if not ok:
        raise Stop(reason, "failed")


def execute(db, manifest, driver, policy, verify):
    start = perf_counter_ns()
    status, reason, result = "ok", "verified", {}
    rollback = None
    try:
        if state(db, manifest)[1] and driver.mode == "apply":
            raise Stop("paused")
        context = driver.prepare()
        plan = policy(context)
        observed = driver.act(context, plan)
        verify(context, plan, observed)
        result = driver.commit(context, plan, observed)
    except Stop as e:
        status, reason = e.status, e.reason
    except (OSError, ValueError, KeyError, TypeError):
        status, reason = "failed", "invalid_input_or_io"
    except KeyboardInterrupt:
        status, reason = "cancelled", "interrupted"
    except Exception:
        status, reason = "failed", "plugin_error"
    finally:
        if status != "ok":
            try:
                rollback = driver.abort()
                if status == "unsafe" and rollback is None:
                    rollback = "manual_check_required"
            except Exception:
                status, reason, rollback = "unsafe", "rollback_failed", "manual_check_required"
    elapsed = (perf_counter_ns() - start) // 1000
    rid = record(db, manifest, driver.mode, status, reason, elapsed)
    return dict(
        id=rid,
        plugin=manifest["name"],
        version=manifest["version"],
        mode=driver.mode,
        status=status,
        reason=reason,
        elapsed_us=elapsed,
        rollback=rollback,
        result=result,
    ), (0 if status == "ok" else 1)
