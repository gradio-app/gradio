from collections.abc import Callable, Coroutine
from typing import Any, Optional, TypeVar

from . import CapacityLimiter

T = TypeVar("T")

def run_sync(
    func: Callable[..., T],
    *args: Any,
    cancellable: bool = False,
    limiter: Optional[CapacityLimiter] = None,
    **kwargs: Any,
) -> Coroutine[Any, Any, T]: ...
