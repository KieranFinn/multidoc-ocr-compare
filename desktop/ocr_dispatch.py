"""In-memory desktop OCR queues. All mutations run under the owning Runner's lock."""
from collections import deque
from dataclasses import dataclass, field
import time
from typing import NamedTuple

from ocr_capacity import CHANNELS


class Activity(NamedTuple):
    waiting: int
    wait_seconds: int
    elapsed: int
    cloud: int
    downloads: int


@dataclass(eq=False)
class Pending:
    """A prepared document holds metadata, never a process or a provider lease."""
    args: tuple
    started: float
    first: dict
    queued_at: float = field(default_factory=time.monotonic)
    active: dict = field(default_factory=dict)
    phases: dict = field(default_factory=dict)
    retry_deadlines: dict = field(default_factory=dict)
    cancelled: bool = False

    def __post_init__(self):
        self.plan = self.first["ocr_pending"]
        self.waiting = set(self.plan["channels"])
        if not self.waiting or not self.waiting.issubset(CHANNELS):
            raise ValueError("无效的 OCR 渠道队列")

    @property
    def doc(self):
        return self.args[0]

    def request(self, channel):
        return dict(doc=self.doc, pdf=self.args[1], ids=["acquire"], workbench=True,
                    ocr_scheduling="independent", ocr_provider=channel,
                    lookup_only=channel in self.plan.get("receipts", {}),
                    n_pages=self.plan["n_pages"], pdf_stamp=self.plan["pdf_stamp"],
                    language=self.plan.get("language"))

    def resume(self, job):
        job["ids"] = self.plan["remaining"]
        job["ocr_resume"] = dict(sources=self.plan["sources"], pdf_stamp=self.plan["pdf_stamp"],
                                 elapsed=max(0, int(time.time() - self.plan["started"])))

    def combine(self, result):
        result["results"] = {**self.first["results"], **(result.get("results") or {})}
        for key in ("resumed", "incomplete"):
            result[key] = list(dict.fromkeys(self.first.get(key, []) + result.get(key, [])))

    def progress(self):
        labels = {"upload": "上传中", "cloud": "已上传，等待云端结果", "download": "正在下载",
                  "cloud_queue": "云端排队", "processing": "云端解析中"}
        details = {ch: "本轮未取得结果" for ch in self.plan["channels"]}
        details.update({ch: "已提交，待查询" if ch in self.plan.get("receipts", {}) else "本地排队"
                        for ch in self.waiting})
        details.update({ch: labels[phase] for ch, phase in self.phases.items()})
        details.update({ch: "已有产物" for ch in self.plan["sources"]})
        return details

    def remote_wait(self):
        """Only count documents whose active channels are all waiting on the service."""
        if not self.phases or any(p not in ("cloud", "cloud_queue") for p in self.phases.values()):
            return None
        return "已提交" if "cloud" in self.phases.values() else "云端排队"


class Lanes:
    """Receipt lookups must still start when the upload FIFO is paused."""
    def __init__(self):
        self.queues = {ch: deque() for ch in CHANNELS}
        self.claiming = {}
        self.lookups = {ch: deque() for ch in CHANNELS}
        self.resuming = {}
        self.jobs = {}
        self.ready = deque()

    def park(self, item):
        self.jobs[item.doc] = item
        for channel in item.waiting:
            queues = self.lookups if channel in item.plan.get("receipts", {}) else self.queues
            queues[channel].append(item)

    def claims(self):
        for queues, claims in ((self.lookups, self.resuming), (self.queues, self.claiming)):
            for channel, queue in queues.items():
                if queue and channel not in claims:
                    item = claims[channel] = queue.popleft()
                    yield channel, item

    def _unclaim(self, channel, item):
        for claims in (self.claiming, self.resuming):
            if claims.get(channel) is item:
                del claims[channel]

    def redirect_lookup(self, channel, item):
        """An expired or incompatible receipt must not block subsequent lookups."""
        if item.cancelled or self.resuming.get(channel) is not item:
            return False
        del self.resuming[channel]
        item.plan["receipts"].pop(channel, None)
        self.queues[channel].append(item)
        return True

    def start(self, channel, item):
        if item.cancelled:
            return False
        self._unclaim(channel, item)
        item.waiting.remove(channel)
        item.active[channel] = time.monotonic()
        item.phases[channel] = "upload"
        return True

    def finish(self, channel, item, source):
        # A second caller may already be claiming a ticket for the same provider.
        self._unclaim(channel, item)
        item.waiting.discard(channel)
        item.active.pop(channel, None)
        item.phases.pop(channel, None)
        if source:
            item.plan["sources"][channel] = source
        if item.active or item.waiting:
            return False
        if item.cancelled:
            del self.jobs[item.doc]
            return True
        # Keep channel details visible while this document is waiting for a local merge.
        self.ready.append(item)
        return False

    def retry(self, channel, item, timeout):
        """Only a proven refusal before acceptance can re-enter this queue."""
        now = time.monotonic()
        deadline = item.retry_deadlines.setdefault(channel, now + timeout)
        if item.cancelled or now >= deadline:
            return False
        item.active.pop(channel, None)
        item.phases.pop(channel, None)
        item.waiting.add(channel)
        self.queues[channel].appendleft(item)
        return True

    def cancel_waiting(self):
        """Let active requests finish. Withdraw only work that has not been sent."""
        for queue in (*self.queues.values(), *self.lookups.values()):
            queue.clear()
        for item in list(self.jobs.values()):
            if not item.waiting:
                continue
            item.cancelled = True
            item.waiting = {ch for ch in item.waiting if self.claiming.get(ch) is item
                            or self.resuming.get(ch) is item}
            drained = not item.waiting and not item.active
            if drained:
                del self.jobs[item.doc]
            yield item, drained

    def stats(self):
        """Separate unsent work from accepted jobs and result downloads."""
        now = time.monotonic()
        result = {}
        for channel, queue in self.queues.items():
            lookups = self.lookups[channel]
            claimed = [v for v in (self.claiming.get(channel), self.resuming.get(channel))
                       if v and not v.cancelled]
            count = len(queue) + len(lookups) + len(claimed)
            oldest = min([p.queued_at for p in claimed] +
                         [q[0].queued_at for q in (queue, lookups) if q], default=now)
            active = [p for p in self.jobs.values() if channel in p.active]
            start = min((p.active[channel] for p in active), default=now)
            result[channel] = Activity(count, int(now-oldest), int(now-start),
                                       sum(p.phases[channel] in ("cloud", "cloud_queue", "processing") for p in active),
                                       sum(p.phases[channel] == "download" for p in active))
        return result
