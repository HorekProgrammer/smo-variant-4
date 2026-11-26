from dataclasses import dataclass, field
from typing import Optional

from common.entities import Request


@dataclass
class TimeSample:
    count: int = 0
    total: float = 0.0
    squares: float = 0.0

    def add(self, value: float) -> None:
        self.count += 1
        self.total += value
        self.squares += value * value

    @property
    def mean(self) -> Optional[float]:
        return self.total / self.count if self.count else None

    @property
    def variance(self) -> Optional[float]:
        if self.count < 2:
            return None
        centered = self.squares - self.total * self.total / self.count
        return max(0.0, centered / (self.count - 1))


@dataclass
class SourceStatistics:
    rejected: int = 0
    waiting: TimeSample = field(default_factory=TimeSample)
    service: TimeSample = field(default_factory=TimeSample)
    stay: TimeSample = field(default_factory=TimeSample)
    rejected_waiting: TimeSample = field(default_factory=TimeSample)

    def record_completion(self, request: Request) -> None:
        assert request.queued_at is not None and request.started_at is not None
        assert request.exited_at is not None
        self.waiting.add(request.started_at - request.queued_at)
        self.service.add(request.service_time)
        self.stay.add(request.exited_at - request.generated_at)

    def record_rejection(self, request: Request) -> None:
        assert request.queued_at is not None and request.exited_at is not None
        self.rejected += 1
        self.rejected_waiting.add(request.exited_at - request.queued_at)
