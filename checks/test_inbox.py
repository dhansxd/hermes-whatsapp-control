import sqlite3
import unittest

from inbox import Inbox


class InboxTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.inbox = Inbox(self.db)
        self.key = ("shop", "101@lid", "")

    def record(self, stamp, body, role="guest", key=None, **options):
        self.inbox.record(*(key or self.key), str(stamp), stamp, role, body, **options)

    def test_inbox_preserves_the_first_wait_and_partial_topics(self):
        self.record(900, "Berapa harganya, ada foto dan bisa COD?")
        self.record(1000, "Mas?")
        self.record(1001, "Rp15 juta", "manual")
        ticket, = self.inbox.list("shop")
        self.assertEqual(ticket["waiting_since"], 900)
        self.assertEqual(ticket["open_topics"], ["photo", "cod"])
        self.assertEqual(ticket["state"], "waiting_owner")
        self.assertEqual(ticket["source_id"], "900")
        self.record(1002, "Bisa COD, ini fotonya", "assistant")
        self.assertEqual(self.inbox.list("shop")[0]["state"], "waiting_customer")
        self.record(1003, "Makasih 🙏")
        self.assertEqual(self.inbox.list("shop")[0]["state"], "done")
        self.record(1004, "Masih ada yang hitam?")
        self.assertEqual(self.inbox.list("shop")[0]["waiting_since"], 1004)

    def test_inbox_labels_private_notes_transcript_and_replay(self):
        self.record(1, "Berapa?", transcript=True)
        self.inbox.annotate(*self.key, {"labels":["nego"], "note":"owner only", "state":"done"})
        self.record(1, "Berapa?")
        self.record(2, "terima kasih")
        self.assertEqual(self.inbox.list("shop", state="waiting_owner"), [])
        self.assertEqual(self.inbox.list("shop")[0]["note"], "owner only")
        self.assertEqual(self.inbox.list("shop")[0]["labels"], ["nego"])
        self.assertEqual(self.inbox.search("other", "berapa"), [])
        hit, = self.inbox.search("shop", "BERAPA")
        self.assertTrue(hit["transcript"])
        self.assertEqual(hit["id"], "1")
        self.assertEqual(self.inbox.search("shop", "owner only"), [])
        self.inbox.forget("shop")
        self.assertFalse(self.inbox.search("shop", "berapa"))
        self.assertFalse(self.inbox.list("shop"))

    def test_inbox_limits_and_separates_accounts_chats_group_senders(self):
        for peer in ["1@lid", "2@lid"]:
            self.record(int(peer[0]), "Ready?", key=("shop", "999@g.us", peer))
        self.record(3, "yes", "manual", key=("shop", "999@g.us", "1@lid"))
        self.assertEqual([r["sender"] for r in self.inbox.list("shop", state="waiting_owner")], ["2@lid"])
        for i in range(20,25):
            self.record(i, "Pesan", "manual", limit=2)
        self.assertEqual(len(self.inbox.search("shop", "pesan")), 2)
        self.record(30, "private", limit=0)
        self.assertFalse(self.inbox.search("shop", "private"))
        self.assertEqual(len(self.inbox.manual("shop", {"101@lid"})), 2)
        self.assertEqual(self.inbox.list("other"), [])

    def test_inbox_same_second_and_deferral_are_not_resolutions(self):
        self.record(900.4, "18 juta", "assistant")
        self.record(900, "Ada foto? COD?")
        self.record(901, "Saya cek foto dan COD dulu ya", "assistant")
        self.assertEqual(self.inbox.list("shop")[0]["open_topics"], ["photo", "cod"])
