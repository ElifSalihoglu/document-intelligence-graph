"""Run a function in a child process that is killed after a deadline.

Parsing an untrusted PDF can take many seconds and hundreds of MB inside the parser, and
nothing in-process can interrupt it. A child process can be killed, and its memory goes back
to the OS with it. The target must be a module-level function with picklable arguments, and
must return plain picklable data; an exception inside it is reported as ``ChildFailed``.
(Windows has no portable per-process memory cap without a new dependency, so memory is bounded
by the callers' size limits and the deadline, not by a quota.)
"""

import multiprocessing
from collections.abc import Callable
from multiprocessing.connection import Connection
from typing import Any


class ChildTimeout(Exception):
    """The child did not answer in time and was killed."""


class ChildFailed(Exception):
    """The child raised, or died (for example killed for memory) without answering."""


def _child(conn: Connection, target: Callable[..., Any], args: tuple[Any, ...]) -> None:
    try:
        message: tuple[str, Any] = ("ok", target(*args))
    except BaseException:  # includes MemoryError
        message = ("error", None)
    try:
        conn.send(message)
    finally:
        conn.close()


def run_in_child(target: Callable[..., Any], args: tuple[Any, ...], timeout: float) -> Any:
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=_child, args=(sender, target, args), daemon=True)
    process.start()
    sender.close()
    try:
        if not receiver.poll(timeout):
            raise ChildTimeout
        kind, payload = receiver.recv()
    except EOFError:
        raise ChildFailed from None
    finally:
        receiver.close()
        if process.is_alive():
            process.kill()
        process.join()
        process.close()
    if kind != "ok":
        raise ChildFailed
    return payload
