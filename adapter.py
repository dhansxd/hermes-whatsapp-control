"""Run the Control worker under the normal Hermes gateway lifecycle."""

import logging

from gateway.config import Platform
from gateway.platforms.base import BasePlatformAdapter, SendResult

from .service import start_worker


logger = logging.getLogger(__name__)


class ControlAdapter(BasePlatformAdapter):
    def __init__(self, config, root, llm, active):
        super().__init__(config, Platform("whatsapp_control"))
        self.root = root
        self.llm = llm
        self.active = active
        self.worker = None
        self.shutdown = None

    async def connect(self, *, is_reconnect=False):
        if self.worker is None or self.worker.done():
            self.worker, self.shutdown = await start_worker(self.root, self.llm, self.active)
            self._mark_connected()
            self.worker.add_done_callback(self.worker_stopped)
        return True

    def worker_stopped(self, worker):
        if self.worker is worker:
            self._mark_disconnected()
        if not worker.cancelled() and (error := worker.exception()) is not None:
            logger.error("WhatsApp Control worker stopped unexpectedly.", exc_info=error)

    async def disconnect(self):
        try:
            if self.shutdown is not None:
                await self.shutdown()
        finally:
            self.worker = self.shutdown = None
            self._mark_disconnected()

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        return SendResult(success=False, error="Use the WhatsApp Control owner tool to send messages.")

    async def get_chat_info(self, chat_id):
        return {}
