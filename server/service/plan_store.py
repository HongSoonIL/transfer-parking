"""POST /plans 결과를 '자리 없어요'(F8, POST /plans/{id}/replan)까지 잠깐 들고 있는 메모리 보관소.

- 계획에는 TMAP(보조) 결과가 들어 있을 수 있어 약관(24시간 넘게 저장 금지)보다 짧게 둔다 (config.PLAN_STORE_TTL_H).
- 서버 하나로 돌리는 개인용이라 메모리에 둔다. 서버를 다시 켜면 사라지고, 앱은 처음 받은 플랜 B로 안내한다.
"""

import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Callable

import config


class PlanStore:
    def __init__(self, *, ttl: timedelta | None = None, max_items: int | None = None,
                 clock: Callable[[], datetime] = datetime.now):
        self.ttl = ttl or timedelta(hours=config.PLAN_STORE_TTL_H)
        self.max_items = max_items or config.PLAN_STORE_MAX
        self.clock = clock
        self._items: OrderedDict[str, tuple[datetime, object]] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, planner) -> str:
        plan_id = uuid.uuid4().hex
        with self._lock:
            self._purge()
            self._items[plan_id] = (self.clock() + self.ttl, planner)
            while len(self._items) > self.max_items:
                self._items.popitem(last=False)
        return plan_id

    def get(self, plan_id: str):
        with self._lock:
            self._purge()
            item = self._items.get(plan_id)
            return item[1] if item else None

    def _purge(self) -> None:
        now = self.clock()
        for k in [k for k, (exp, _) in self._items.items() if exp <= now]:
            del self._items[k]
