"""Short-lived input for one account, conversation and sender."""

import asyncio
import time


class ReplyBatch:
    def __init__(self, event, options, generation):
        self.options = options
        self.generation = generation
        self.events = [event]
        self.sending = False
        self.interrupted = False
        self.changed = asyncio.Event()
        self.resolving = 0
        self.interval = options.get("batch_ms", 0) / 1000
        self.quiet_at = time.monotonic() + self.interval
        self.deadline = self.quiet_at + 2 * self.interval
        self.busy_until = 0

    def append(self, event):
        if self.interrupted:
            return False
        if self.sending:
            self.interrupt()
            return False
        # Longer streams form another batch under the sender's lock.
        if not (self.interval or self.options.get("presence_ms")) or len(self.events) >= 12:
            return False
        self.events.append(event)
        self.quiet_at = min(self.deadline, time.monotonic() + self.interval)
        self.changed.set()
        return True

    def presence(self, state):
        if state in {"composing", "recording"}:
            if not self.busy_until:
                self.busy_until = time.monotonic() + self.options.get("presence_ms", 0) / 1000
        else:
            self.busy_until = 0
        self.changed.set()

    def interrupt(self):
        self.interrupted = True
        self.changed.set()

    async def wait(self, delay_ms=0):
        paced_at = time.monotonic() + delay_ms / 1000
        while not self.interrupted:
            if self.resolving:
                self.changed.clear()
                await self.changed.wait()
                continue
            delay = max(self.quiet_at, self.busy_until, paced_at) - time.monotonic()
            if delay <= 0:
                return
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(), delay)
            except TimeoutError:
                pass
