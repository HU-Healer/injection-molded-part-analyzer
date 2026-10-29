"""Qt-independent, stage-based import progress; never predicts remaining time."""
from dataclasses import asdict, dataclass
from ima.domain.errors import TaskCancelled


@dataclass(frozen=True)
class ImportProgress:
    stage: str
    percent: int
    message: str
    current: int = 0
    total: int = 0

    def to_dict(self):
        return asdict(self)


class Reporter:
    def __init__(self, callback=None, cancel=lambda: False):
        self.callback = callback
        self.cancel = cancel
        self.last = 0

    def emit(self, stage, percent, message, current=0, total=0):
        if self.cancel():
            raise TaskCancelled("导入已取消")
        if not 0 <= percent <= 99 or percent < self.last:
            raise ValueError("原生导入阶段必须单调且不得提前报告100%")
        self.last = percent
        if self.callback:
            self.callback(ImportProgress(stage, percent, message, current, total))
