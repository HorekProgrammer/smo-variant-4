import random
from typing import Optional

from common.entities import Request


class Device:
    """Service device with an exponentially distributed service time (ПЗ1)."""

    def __init__(self, device_id: int, mu: float, rng=None):
        if mu <= 0:
            raise ValueError("Service rate mu must be positive")
        self.id = device_id
        self.mu = mu
        self.rng = rng or random.Random()
        self.current_request: Optional[Request] = None
        self.finish_time: Optional[float] = None
        self.completed_count = 0
        self.completed_busy_time = 0.0

    @property
    def is_free(self) -> bool:
        return self.current_request is None

    def start_processing(self, request: Request, current_time: float) -> float:
        if not self.is_free:
            raise RuntimeError(f"Device {self.id} is busy")
        request.mark_processing(current_time)
        self.current_request = request
        self.finish_time = current_time + self.rng.expovariate(self.mu)
        return self.finish_time

    def finish_processing(self, current_time: float) -> Request:
        if self.current_request is None:
            raise RuntimeError(f"Device {self.id} is already free")
        request = self.current_request
        request.mark_completed(current_time)
        self.completed_count += 1
        self.completed_busy_time += request.service_time
        self.current_request = None
        self.finish_time = None
        return request

    def busy_time_at(self, horizon: float) -> float:
        if self.current_request is None:
            return self.completed_busy_time
        started_at = self.current_request.started_at
        assert started_at is not None and self.finish_time is not None
        return self.completed_busy_time + min(horizon, self.finish_time) - started_at

    def state(self) -> str:
        if self.is_free:
            return f"П{self.id}(свободен)"
        return f"П{self.id}({self.current_request}, до {self.finish_time:.3f})"

