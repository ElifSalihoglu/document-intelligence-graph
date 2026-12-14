"""Module-level targets for child-process tests (a spawned child imports them by name)."""

import os
import time


def double(value: int) -> int:
    return value * 2


def sleep_forever(*args) -> None:
    time.sleep(60)


def raise_error(*args) -> None:
    raise RuntimeError("boom")


def die(*args) -> None:
    os._exit(1)
