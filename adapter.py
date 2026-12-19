"""Run the Control worker under the normal Hermes gateway lifecycle."""

import asyncio
import logging

from gateway.config import Platform
from gateway.platforms.base import BasePlatformAdapter, SendResult

from .service import start_worker


logger = logging.getLogger(__name__)


class ControlAdapter(BasePlatformAdapter):
    def __init__(self, config, root, llm, active, dispatch=None):
        super().__init__(config, Platform("whatsapp_control"))
        self.root = root
        self.llm = llm
        self.dispatch = dispatch
        self.active = active
        self.worker = None
        self.shutdown = None
        self.disconnecting = False
        self.recovery_notification = None

    def native_config(self):
        # The primary adapter table is usable only when it actually owns this Control instance.
        adapters = getattr(getattr(self, "gateway_runner", None), "adapters", {})
        if adapters.get(self.platform) is self:
            native = adapters.get(Platform("whatsapp"))
            if native is not None:
                return native.config
            config = getattr(self.gateway_runner, "config", None)
            return getattr(config, "platforms", {}).get(Platform("whatsapp"))

    async def connect(self, *, is_reconnect=False):
        if self.worker is None or self.worker.done():
            self.worker, self.shutdown = await start_worker(
                self.root, self.llm, self.active, dispatch=self.dispatch, native_config=self.native_config)
            self.disconnecting = False
            self._mark_connected()
            self.worker.add_done_callback(self.worker_stopped)
        return True

    def worker_stopped(self, worker):
        if self.worker is worker:
            self._mark_disconnected()
        if worker.cancelled():
            return
        if (error := worker.exception()) is not None:
            logger.error("WhatsApp Control worker stopped unexpectedly.", exc_info=error)
        elif self.worker is worker and worker.result():
            self.recovery_notification = asyncio.create_task(self.report_transport_loss(worker))

    async def report_transport_loss(self, worker):
        try:
            if self.worker is not worker or self.disconnecting or not self.active():
                return
            self._set_fatal_error(
                "whatsapp_control_transport_stopped", "WhatsApp Control transport stopped.", retryable=True,
            )
            await self._notify_fatal_error()
        except Exception:
            logger.exception("Could not report the WhatsApp Control transport failure to Hermes.")
        finally:
            if self.recovery_notification is asyncio.current_task():
                self.recovery_notification = None

    async def disconnect(self):
        self.disconnecting = True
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
