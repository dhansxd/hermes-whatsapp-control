from control_fixture import ControlFixture


class OwnerCorrections(ControlFixture):
    async def test_owner_reaction_and_edit_use_original_chat_native_ids_and_receipts(self):
        for op, text in [("react", "👍"), ("edit_text", "Corrected")]:
            for _ in range(2):
                result = await self.call(op, turn="unique" + op, chat=self.group, source_id="post", text=text)
                self.assertEqual(result["results"][0]["state"], "done")
            self.assertEqual(self.sent[-1][0], op)
            self.assertEqual(self.sent[-1][2]["chat"], self.group)
            self.assertEqual(self.sent[-1][2]["source_id"], "post")
            self.assertEqual(self.sent[-1][2]["text"], text)
        self.assertEqual(len(self.sent), 2)
