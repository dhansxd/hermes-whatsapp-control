import json

from control_fixture import ControlFixture


class ReplyFlowTest(ControlFixture):
    def messages(self):
        return [json.loads(call.kwargs["input"][0]["text"]) for call in self.model.await_args_list]

    async def test_flow_conflicting_directory_contact_never_sees_old_dm_history(self):
        self.service.accounts["shop"].update(dm_mode="all")
        await self.call("set_handoff", handoff_scope="dm", seconds=30)
        await self.receive("first", "Private agreement", self.lid, sender_alt=self.a)

        async def moved(op, account, args=None):
            if op == "contacts":
                return [{"id": self.lid, "phone": self.b}]
            return await self.transport(op, account, args)

        self.service.bridge.call = moved
        await self.receive("new", "Hello", self.lid)
        self.assertEqual(len(self.messages()), 1)
        self.assertEqual(len(self.sent), 1)

    async def test_flow_manual_agreement_survives_an_inflight_send(self):
        self.service.accounts["shop"].update(dm_mode="all", history_limit=2)
        await self.call("set_handoff", handoff_scope="dm", seconds=30)

        async def interrupt(op, account, args=None):
            if op == "send_text" and not self.sent:
                self.service.on_event(self.event("human", "Deal 14,5", from_me=True, manual_outbound=True))
            return await self.transport(op, account, args)

        self.service.bridge.call = interrupt
        await self.receive("first", "Harga?")
        await self.call("resume", chat=self.a)
        await self.receive("new", "Jadi berapa?")
        self.assertEqual(self.messages()[-1]["prior_turns"][-1], {"role": "human", "text": "Deal 14,5"})
