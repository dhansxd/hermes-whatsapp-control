import asyncio
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "whatsapp_control_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PLUGIN = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PLUGIN
SPEC.loader.exec_module(PLUGIN)
from whatsapp_control_test.service import Service, file_digest
from whatsapp_control_test.owner_request import OwnerRequests, verify_request
from whatsapp_control_test.runtime import BridgeError
from whatsapp_control_test.settings import write_json


class RegisteredToolTest(unittest.IsolatedAsyncioTestCase):
    async def test_control_setup_is_independent_of_owner_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            root = home / "plugin-data" / "hermes-whatsapp-control"
            root.mkdir(parents=True)
            session = {"PLATFORM": "whatsapp", "CHAT_TYPE": "dm", "CHAT_ID": OwnerTest.sender,
                       "USER_ID": OwnerTest.sender, "ACTOR_ID": OwnerTest.sender}
            modules = {
                "gateway.session_context": SimpleNamespace(get_session_env=lambda key: session.get(key.removeprefix("HERMES_SESSION_"), "")),
                "hermes_constants": SimpleNamespace(get_hermes_home=lambda: home),
            }
            ctx = MagicMock(profile_name="default", plugin_id="hermes-whatsapp-control")
            with patch.dict(sys.modules, modules), patch("whatsapp_control_test.runtime.request_worker", new_callable=AsyncMock) as rpc:
                PLUGIN.register(ctx)
                ctx.register_auxiliary_task.assert_called_once()
                self.assertEqual(ctx.register_auxiliary_task.call_args.args, ("whatsapp_control_chatbot",))
                configured = ctx.register_platform.call_args.kwargs["is_connected"]
                hook = ctx.register_hook.call_args.args[1]
                tool = ctx.register_tool.call_args.args[3]
                self.assertFalse(configured(None))
                write_json(root / "accounts.json", {"shop": {}})
                self.assertTrue(configured(None))
                (root / "accounts.json").unlink()
                write_json(root / "setup.json", {})
                self.assertTrue(configured(None))
                self.assertIn("error", json.loads(await tool({"action": "status"})))
                (root / "setup.json").write_text("{", encoding="utf-8")
                self.assertIsNone(hook(turn_id="stock-turn", user_message="hello"))
                self.assertIn("error", json.loads(await tool({"action": "status"})))
                write_json(root / "setup.json", {"owner": [OwnerTest.owner]})
                self.assertIsNone(hook(turn_id="stock-turn", user_message="hello"))
                self.assertIn("error", json.loads(await tool({"action": "status"})))
                session["PLATFORM"] = "telegram"
                with patch.object(PLUGIN, "read_json", side_effect=AssertionError("unrelated chat read Control setup")):
                    self.assertIsNone(hook(turn_id="other-turn", user_message="hello"))
                rpc.assert_not_awaited()

    async def test_timed_permission_uses_only_the_original_owner_message_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            root = home / "plugin-data" / "hermes-whatsapp-control"
            root.mkdir(parents=True)
            write_json(root / "setup.json", {"owner": OwnerTest.owner})
            session = {"PLATFORM": "whatsapp", "CHAT_TYPE": "dm", "CHAT_ID": OwnerTest.sender,
                       "USER_ID": OwnerTest.sender, "ACTOR_ID": OwnerTest.sender, "MESSAGE_ID": "first"}
            modules = {
                "gateway.session_context": SimpleNamespace(get_session_env=lambda key: session.get(key.removeprefix("HERMES_SESSION_"), "")),
                "hermes_constants": SimpleNamespace(get_hermes_home=lambda: home),
            }
            ctx = MagicMock(profile_name="default", plugin_id="hermes-whatsapp-control")
            ctx.llm.acomplete_structured = AsyncMock(return_value=SimpleNamespace(
                parsed={"decision": "execute", "field": "none"}))
            rpc = AsyncMock(return_value={"operation_id": "frozen", "action": "set_dm_reply"})
            with patch.dict(sys.modules, modules), patch("whatsapp_control_test.runtime.request_worker", rpc), \
                    patch("whatsapp_control_test.runtime.active_install", return_value=True):
                PLUGIN.register(ctx)
                hooks = dict(call.args for call in ctx.register_hook.call_args_list)
                self.assertIn("pre_gateway_dispatch", hooks)
                tool = ctx.register_tool.call_args.args[3]
                middleware = ctx.register_middleware.call_args.args[1]
                text = "Mulai besok balas otomatis selama 3 jam"

                def inbound(message_id, stamp, *, platform="whatsapp", chat=OwnerTest.sender, **raw_overrides):
                    source = SimpleNamespace(platform=SimpleNamespace(value=platform), chat_type="dm",
                                             chat_id=chat, user_id=chat)
                    raw = {"messageId": message_id, "chatId": chat, "senderId": chat,
                           "timestamp": stamp, **raw_overrides}
                    event = SimpleNamespace(source=source, message_id=message_id, raw_message=raw)
                    self.assertIsNone(hooks["pre_gateway_dispatch"](event=event))

                def stage(message_id):
                    hooks["pre_llm_call"](user_message=text, task_id="owner", turn_id=message_id,
                                          conversation_history=[{"platform_message_id": message_id, "role": "user",
                                                                 "content": text, "timestamp": 444}])

                async def dispatch(turn, **fields):
                    rpc.reset_mock()
                    args = {"action": "set_dm_reply", "enabled": True, "chat": "15550100101",
                            "_command_sent_at": 555, **fields}
                    def next_call(payload):
                        return asyncio.create_task(tool(payload, task_id="owner"))
                    return json.loads(await middleware("whatsapp_control", args, next_call, turn_id=turn))

                inbound("first", 1700000000)
                inbound("queued", {"low": 1750000000, "high": 0, "unsigned": True})
                for message_id, expected in [("first", 1700000000), ("queued", 1750000000)]:
                    stage(message_id)
                    self.assertNotIn("error", await dispatch(message_id, start_after_seconds=86400, duration_seconds=10800))
                    prepared = rpc.await_args_list[0].args[2]
                    self.assertEqual(prepared["action"], "prepare")
                    self.assertEqual(prepared["args"]["_command_sent_at"], expected)

                inbound("other-account", 1700000000, chat="15550100199@s.whatsapp.net")
                inbound("other-platform", 1700000000, platform="telegram")
                inbound("mismatched", 1700000000, messageId="other-id")
                inbound("malformed", {"low": True, "high": 0, "unsigned": True})
                for message_id in ("unobserved", "other-account", "other-platform", "mismatched", "malformed"):
                    with self.subTest(message_id=message_id):
                        stage(message_id)
                        self.assertIn("error", await dispatch(message_id, duration_seconds=10800))
                        rpc.assert_not_awaited()

                stage("untimed")
                self.assertNotIn("error", await dispatch("untimed"))
                self.assertNotIn("_command_sent_at", rpc.await_args_list[0].args[2]["args"])

                # A busy owner DM can enqueue another burst before the pending turn runs.
                inbound("oldest-pending", 1750000500)
                for offset in range(33):
                    inbound(f"later-{offset}", 1750000600 + offset)
                stage("oldest-pending")
                self.assertNotIn("error", await dispatch("oldest-pending", duration_seconds=10800))
                self.assertEqual(rpc.await_args_list[0].args[2]["args"]["_command_sent_at"], 1750000500)

                # Hermes can admit a message, restart its gateway, then execute the queued turn.
                inbound("before-restart", 1750000800)
                ctx.reset_mock()
                PLUGIN.register(ctx)
                hooks = dict(call.args for call in ctx.register_hook.call_args_list)
                tool = ctx.register_tool.call_args.args[3]
                middleware = ctx.register_middleware.call_args.args[1]
                stage("before-restart")
                self.assertNotIn("error", await dispatch("before-restart", duration_seconds=10800))
                self.assertEqual(rpc.await_args_list[0].args[2]["args"]["_command_sent_at"], 1750000800)

    async def test_only_the_current_host_turn_can_execute_an_authorized_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            root = home / "plugin-data" / "hermes-whatsapp-control"
            root.mkdir(parents=True)
            write_json(root / "setup.json", {"owner": OwnerTest.owner})
            session = {"PLATFORM": "whatsapp", "CHAT_TYPE": "dm", "CHAT_ID": OwnerTest.sender,
                       "USER_ID": OwnerTest.sender, "ACTOR_ID": OwnerTest.sender,
                       "PROFILE": "default", "MESSAGE_ID": "message-1"}
            registered = {}
            llm = AsyncMock()
            ctx = SimpleNamespace(
                profile_name="default", plugin_id="hermes-whatsapp-control", llm=llm,
                register_tool=lambda name, toolset, schema, handler, **kw: registered.update(tool=handler),
                register_hook=lambda name, handler: registered.update(hook=handler),
                register_middleware=lambda name, handler: registered.update(middleware=handler),
                register_cli_command=lambda *args: None,
                register_platform=lambda **kwargs: None,
                register_auxiliary_task=lambda *args, **kwargs: None,
            )
            async def worker(root, verb, request):
                if request["action"] == "prepare":
                    return {"operation_id": "frozen-op", "action": "send_text", "accounts": {"shop": []}}
                if request["action"] == "operation_status":
                    return {"operation": None, "results": []}
                return {"operation_id": "frozen-op"}

            fake_rpc = AsyncMock(side_effect=worker)
            modules = {
                "gateway.session_context": SimpleNamespace(get_session_env=lambda key: session.get(key.removeprefix("HERMES_SESSION_"), "")),
                "hermes_constants": SimpleNamespace(get_hermes_home=lambda: home),
            }
            with patch.dict(sys.modules, modules), patch("whatsapp_control_test.runtime.request_worker", fake_rpc), \
                    patch("whatsapp_control_test.runtime.active_install", return_value=True):
                PLUGIN.register(ctx)
                hook, tool, middleware = (registered[key] for key in ("hook", "tool", "middleware"))
                args = {"action": "send_text", "text": "Synthetic"}

                async def dispatch(turn_id, task_id="task-1", action="send_text", **kwargs):
                    def next_call(payload):
                        return asyncio.create_task(tool(payload, task_id=task_id, **kwargs))

                    return json.loads(await middleware("whatsapp_control", {**args, "action": action}, next_call,
                                                       turn_id=turn_id))

                def record(turn_id, text, message_id=None, *, history=(), **metadata):
                    row = {"role": "user", "content": text, **metadata}
                    if message_id is not None:
                        row["platform_message_id"] = message_id
                    return hook(user_message=text, task_id="task-1", turn_id=turn_id, conversation_history=[
                        *history, row,
                    ])

                approval = SimpleNamespace(parsed={"decision": "execute", "field": "none"})
                llm.acomplete_structured.return_value = approval
                # The stock gateway can reuse the opener's DM context for internal queued events.
                for turn, message_id, metadata in (
                    ("wake", "message-1", {"display_kind": "internal_notification"}),
                    ("context-only", None, {}),
                    ("wrong-tail", "message-1", {"role": "assistant"}),
                ):
                    with self.subTest(turn=turn):
                        self.assertIsNone(record(turn, "Kirim pesan ini ke Toko", message_id, **metadata))
                        self.assertIn("error", await dispatch(turn, action="contacts"))
                        self.assertIn("error", await dispatch(turn))
                        fake_rpc.assert_not_awaited()

                early_context = record("turn-1", "Kirim pesan ini ke Toko", "message-1")
                self.assertIn("complete", early_context["context"])
                self.assertIn("confirmation", early_context["context"])
                await dispatch("turn-1", "wrong-task")
                await dispatch("unrecorded-turn")
                await dispatch(None)
                await dispatch("turn-1", turn_origin="plugin_fork:example")
                await tool(args, task_id="task-1", turn_id="turn-1")
                fake_rpc.assert_not_awaited()
                session["ACTOR_ID"] = "15550100199@s.whatsapp.net"
                await dispatch("turn-1", action="contacts")
                fake_rpc.assert_not_awaited()
                session["ACTOR_ID"] = OwnerTest.sender
                for decision, field, code in (
                        ("mismatch", "target", "operation_mismatch"),
                        ("missing_detail", "audience", "missing_detail"),
                        ("no_request", "none", "no_owner_action")):
                    fake_rpc.reset_mock()
                    llm.acomplete_structured.return_value = SimpleNamespace(
                        parsed={"decision": decision, "field": field, "reason": "Ask for confirmation again"})
                    result = await dispatch("turn-1")
                    self.assertEqual(result["code"], code)
                    self.assertEqual(result["field"], field)
                    self.assertNotIn("Ask for confirmation again", result["error"])
                    self.assertEqual([call.args[2]["action"] for call in fake_rpc.await_args_list], ["prepare"])
                fake_rpc.reset_mock()
                llm.acomplete_structured.side_effect = TimeoutError("Synthetic provider error")
                self.assertEqual((await dispatch("turn-1"))["code"], "review_unavailable")
                self.assertEqual([call.args[2]["action"] for call in fake_rpc.await_args_list], ["prepare"])
                llm.acomplete_structured.side_effect = None
                llm.acomplete_structured.return_value = approval
                self.assertEqual(await dispatch("turn-1"), {"operation_id": "frozen-op"})
                self.assertEqual(fake_rpc.await_args.args[2], {"turn": "turn-1", "action": "execute",
                                                              "args": {"operation_id": "frozen-op", "retry": False}})

                async def record_queued_owner_request(**kwargs):
                    record("turn-2", '"Kirim ulang"', "message-2")
                    return approval

                # A queued turn retains the previous transport message ID and task ID.
                fake_rpc.reset_mock()
                llm.acomplete_structured.side_effect = record_queued_owner_request
                self.assertIn("changed before execution", (await dispatch("turn-1"))["error"])
                self.assertEqual([call.args[2]["action"] for call in fake_rpc.await_args_list], ["prepare"])
                fake_rpc.reset_mock()
                await dispatch("turn-1")
                fake_rpc.assert_not_awaited()
                llm.acomplete_structured.side_effect = None
                self.assertEqual(await dispatch("turn-2"), {"operation_id": "frozen-op"})
                self.assertEqual(fake_rpc.await_args.args[2]["turn"], "turn-2")
                evidence = json.loads(llm.acomplete_structured.await_args.kwargs["input"][0]["text"])
                self.assertEqual(evidence["current_owner_request"], '"Kirim ulang"')
                self.assertEqual(await dispatch("turn-2", action="contacts"), {"operation_id": "frozen-op"})
                self.assertEqual(fake_rpc.await_args.args[2]["turn"], "turn-2")

                record("turn-3", "", "photo-3")
                self.assertEqual(await dispatch("turn-3", action="contacts"), {"operation_id": "frozen-op"})
                fake_rpc.reset_mock()
                self.assertIn("error", await dispatch("turn-3"))
                fake_rpc.assert_not_awaited()

                async def record_internal_turn(**kwargs):
                    record("later-internal", "Kirim ulang", display_kind="internal_notification")
                    return approval

                record("turn-4", "Kirim ulang", "message-4")
                llm.acomplete_structured.side_effect = record_internal_turn
                self.assertIn("changed before execution", (await dispatch("turn-4"))["error"])
                self.assertEqual([call.args[2]["action"] for call in fake_rpc.await_args_list], ["prepare"])

                record("turn-5", "Coba ulang operasi tadi", "message-5")
                llm.reset_mock()
                fake_rpc.reset_mock()
                error = await dispatch("turn-5", action="retry_operation")
                self.assertIn("Only receipt status can be checked", error["error"])
                self.assertEqual([call.args[2]["action"] for call in fake_rpc.await_args_list], ["operation_status"])
                llm.acomplete_structured.assert_not_awaited()

                group = "12000000000@g.us"
                policy = {"group_mode": "allowlist", "group_allowlist": [group],
                          "require_mention": {group: False}}
                prepared = {"operation_id": "group-change", "action": "configure",
                            "accounts": {"shop": [{"policy": policy}]},
                            "lookup": {"shop": {"targets": {group: "Grup Proyek"}}}}
                fake_rpc.side_effect = None
                fake_rpc.return_value = prepared
                llm.acomplete_structured.side_effect = None
                context = [{"role": "user", "content": "Cek Grup Proyek", "message_id": "persisted-owner-1"}]
                context += [{"role": "user", "content": f"Pesan pemilik {i}", "message_id": f"owner-{i}"}
                            for i in range(6)]
                context += [
                    {"role": "assistant", "content": "Grup yang lain", "message_id": "assistant"},
                    {"role": "tool", "content": "Isi dari luar", "message_id": "tool"},
                    {"role": "user", "content": "Konteks", "message_id": "internal", "display_kind": "internal_notification"},
                    {"role": "user", "content": "Ringkasan", "message_id": "summary", "_compressed_summary": True},
                ]
                command = "Aktifkan balasan tanpa mention di grup itu saja"
                record("group-turn", command, "group-request", history=context)
                self.assertNotIn("error", await dispatch("group-turn", action="configure"))
                evidence = json.loads(llm.acomplete_structured.await_args.kwargs["input"][0]["text"])
                self.assertEqual(evidence["current_owner_request"], command)
                self.assertEqual(evidence["earlier_owner_requests"], [row["content"] for row in context[:7]])
                self.assertEqual(evidence["operation"], prepared)
                record("new-session", command, "new-request")
                await dispatch("new-session", action="configure")
                evidence = json.loads(llm.acomplete_structured.await_args.kwargs["input"][0]["text"])
                self.assertEqual(evidence["earlier_owner_requests"], [])


class OwnerTest(unittest.TestCase):
    owner = "15550100100"
    sender = owner + "@s.whatsapp.net"

    def test_attachment_changed_after_path_validation_is_rejected_before_hashing(self):
        with tempfile.TemporaryDirectory() as directory:
            attachment = Path(directory) / "selected.pdf"
            outside = Path(directory) / "other.pdf"
            outside.write_bytes(b"fixture")
            attachment.symlink_to(outside)
            with self.assertRaises(OSError), patch("hashlib.file_digest") as digest:
                file_digest(attachment)
            digest.assert_not_called()
            attachment.unlink()
            os.mkfifo(attachment)
            with self.assertRaisesRegex(ValueError, "regular attachment"), patch("hashlib.file_digest") as digest:
                file_digest(attachment)
            digest.assert_not_called()

    def check(self, changes=None, *, fixed_chat=None):
        values = {
            "PLATFORM": "whatsapp", "CHAT_TYPE": "dm", "CHAT_ID": self.sender,
            "USER_ID": self.sender, "ACTOR_ID": self.sender,
            "PROFILE": "default", "MESSAGE_ID": "test-message",
        }
        values.update(changes or {})
        with tempfile.TemporaryDirectory() as directory:
            setup = Path(directory) / "setup.json"
            write_json(setup, {"owner": self.owner, "owner_chat": fixed_chat})
            return PLUGIN.owner_turn(setup, lambda key: values.get(key.removeprefix("HERMES_SESSION_"), ""), "default")

    def test_live_owner_dm_and_lid_route(self):
        self.assertTrue(self.check())
        lid = "20404100@lid"
        self.assertTrue(self.check({"CHAT_ID": lid, "PROFILE": ""}, fixed_chat=lid))
        self.assertFalse(self.check({"CHAT_ID": lid}, fixed_chat=self.sender))
        lid_only = {"CHAT_ID": lid, "USER_ID": lid, "ACTOR_ID": lid}
        self.assertFalse(self.check(lid_only))
        self.assertTrue(self.check(lid_only, fixed_chat=lid))
        self.assertFalse(self.check({**lid_only, "USER_ID_ALT": "15550100199"}, fixed_chat=lid))

    def test_missing_untrusted_or_wrong_origin(self):
        for changes in (
            {"ACTOR_ID": ""}, {"ACTOR_ID": "15550100199@s.whatsapp.net"},
            {"PLATFORM": "api_server"}, {"CHAT_TYPE": "group"},
            {"PROFILE": "other"},
            {"CHAT_ID": "15550100199@s.whatsapp.net"}, {"CHAT_ID": ""},
            {"CHAT_ID": None}, {"USER_ID": "15550100199@s.whatsapp.net"},
            {"USER_ID_ALT": "15550100199@s.whatsapp.net", "ACTOR_ID": "15550100199@s.whatsapp.net"},
        ):
            with self.subTest(changes=changes):
                self.assertFalse(self.check(changes))
        with patch.dict(os.environ, {"HERMES_SESSION_ACTOR_ID": self.sender}):
            self.assertFalse(self.check())

    def test_other_profiles_settings_cannot_authorize_a_dm_through_a_directory_link(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "one" / "plugin-data" / PLUGIN.PLUGIN
            second = Path(directory) / "two" / "plugin-data" / PLUGIN.PLUGIN
            first.mkdir(parents=True)
            write_json(first / "setup.json", {"owner": self.owner})
            second.parent.parent.mkdir()
            second.parent.symlink_to(first.parent, target_is_directory=True)
            values = {"PLATFORM": "whatsapp", "CHAT_TYPE": "dm", "ACTOR_ID": self.sender,
                      "USER_ID": self.sender, "CHAT_ID": self.sender}
            self.assertFalse(PLUGIN.owner_turn(second / "setup.json",
                             lambda key: values.get(key.removeprefix("HERMES_SESSION_"), ""), "default"))

    def test_attachment_uses_hermes_policy_and_fails_when_it_is_absent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            attachment = path / "file.pdf"
            attachment.write_bytes(b"synthetic")
            root = path / "plugin-data"
            root.mkdir()
            secret = root / "data.json"
            secret.write_text("{}")
            modules = {"agent.runtime_cwd": SimpleNamespace(resolve_agent_cwd=lambda: path)}
            checked = []

            def policy(selected):
                checked.append(selected)
                if selected == str(attachment.resolve()):
                    raise ValueError("Hermes blocked this attachment")

            with patch.dict(sys.modules, {**modules, "agent.file_safety": SimpleNamespace(raise_if_read_blocked=policy)}):
                with self.assertRaisesRegex(ValueError, "Hermes blocked"):
                    PLUGIN.attachment_path("file.pdf", root)
                self.assertEqual(checked, [str(attachment.resolve())])
                with self.assertRaisesRegex(ValueError, "private data"):
                    PLUGIN.attachment_path(str(secret), root)
            with patch.dict(sys.modules, {**modules, "agent.file_safety": None}):
                with self.assertRaisesRegex(RuntimeError, "cannot check attachment"):
                    PLUGIN.attachment_path(str(attachment), root)


class ServiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_status_post_proves_the_same_effective_default_as_account_status(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = Service(root, None, lambda: True)
            self.addCleanup(service.bot.close)
            self.addCleanup(service.ledger.close)
            service.bridge.call = AsyncMock(return_value=[])
            service.accounts["bot"] = {}
            args = {"action": "post_status", "type": "text", "text": "Synthetic",
                    "audience": [OwnerTest.owner]}
            self.assertEqual((await service.status())["default_account"], "bot")
            self.assertEqual(service.targets({}), ["bot"])
            implicit = await service.prepare_operation("implicit", args)
            explicit = await service.prepare_operation("explicit", {**args, "accounts": ["bot"]})
            for proposal in (implicit, explicit):
                self.assertEqual(proposal["default_account"], "bot")
                self.assertEqual(list(proposal["accounts"]), ["bot"])

            service.accounts["personal"] = {}
            self.assertIsNone((await service.status())["default_account"])
            self.assertEqual(await service.prepare_operation("explicit", {**args, "accounts": ["bot"]}), explicit)
            with self.assertRaisesRegex(ValueError, "Select the account by label"):
                await service.prepare_operation("no-default", args)
            write_json(root / "setup.json", {"default_account": "personal"})
            self.assertEqual(service.targets({}), ["personal"])
            other = await service.prepare_operation("other", {**args, "accounts": ["bot"]})
            self.assertEqual(other["default_account"], "personal")
            self.assertEqual(list(other["accounts"]), ["bot"])

    async def test_bridge_manual_reply_commits_pause_before_next_ready_task(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.bot.close)
            self.addCleanup(service.ledger.close)
            service.accounts["shop"] = {"dm_mode": "all"}
            service.bot._now = lambda: 1000
            service.on_event({"event": "message", "account": "shop", "chat": "15550100101@s.whatsapp.net",
                              "id": "manual", "timestamp": 1000, "from_me": True, "manual_outbound": True,
                              "sender": "15550100101@s.whatsapp.net", "chat_type": "dm", "live": True})
            self.assertEqual(service.bot.paused_until("shop", "+15550100101"), 2800)

    async def test_equivalent_same_turn_requests_share_one_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.ledger.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}}
            service.ready = {"shop": {"status": "connected"}}
            sends = []

            async def call(action, account, payload=None):
                if action == "contacts":
                    return [{"id": "15550100111@s.whatsapp.net", "saved": True}]
                sends.append((action, account, payload["chat"]))
                return {"message_id": payload["message_id"], "status": "accepted"}

            service.bridge.call = call
            args = {"action": "send_text", "accounts": ["shop"], "text": "Synthetic"}
            variants = [
                {**args, "chat": "15550100111"},
                {**args, "chats": ["15550100111@s.whatsapp.net", "+15550100111"],
                 "accounts": ["shop", "shop"], "audience": ["*"]},
            ]
            first, equivalent = [await service.prepare_operation("same-turn", req) for req in variants]
            self.assertEqual(first, equivalent)
            for plan in (first, equivalent):
                result = await service.execute_operation("same-turn", plan["operation_id"], retry=False)
                self.assertEqual(result["results"][0]["state"], "done")
            self.assertEqual(sends, [("send_text", "shop", "15550100111@s.whatsapp.net")])
            broad = await service.prepare_operation("same-turn", {**args, "chats": ["*"]})
            self.assertNotEqual(broad["operation_id"], first["operation_id"])
            self.assertTrue(broad["all_contacts"])
            self.assertFalse(first["all_contacts"])

    async def test_same_name_resolution_includes_other_contacts_and_groups(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.ledger.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}}
            selected = "15550100101@s.whatsapp.net"
            alternate = "15550100102@s.whatsapp.net"
            alias = "4021@lid"
            group = "12000000000@g.us"
            other_group = "12000000001@g.us"

            async def call(action, account, payload=None):
                if action == "contacts":
                    return [{"id": selected, "lid": alias, "name": "Sample"},
                            {"id": alias, "phone": selected, "name": "Sample"},
                            {"id": alternate, "name": " sample "},
                            {"id": "15550100103@s.whatsapp.net", "name": "Unrelated"}]
                return [{"id": group, "subject": "Forum"}, {"id": other_group, "subject": "forum"}]

            service.bridge.call = call
            result = await service.prepare_operation("send-turn", {
                "action": "send_text", "chats": [selected, group], "text": "Synthetic",
            })
            self.assertEqual(result["lookup"]["shop"], {
                "targets": {selected: "Sample", group: "Forum"},
                "ambiguous_names": {selected: [alternate], group: [other_group]},
            })

    async def test_unconfirmed_dispatch_blocks_equivalent_new_owner_turn(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.ledger.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}}
            service.ready = {"shop": {"status": "connected"}}
            sends = []

            async def call(action, account, payload=None):
                if action == "contacts":
                    return []
                if action == "send_result":
                    return {"message_id": payload["message_id"], "status": "unknown"}
                sends.append((action, account, payload))
                raise BridgeError("Synthetic transport timeout", "unknown")

            service.bridge.call = call
            args = {"action": "send_text", "chat": "15550100111", "text": "Synthetic"}
            first = await service.prepare_operation("owner-1", args)
            result = await service.execute_operation("owner-1", first["operation_id"], retry=False)
            self.assertEqual(result["results"][0]["state"], "unconfirmed")
            duplicate = await service.prepare_operation("owner-2", args)
            result = await service.execute_operation("owner-2", duplicate["operation_id"], retry=False)
            self.assertEqual(result["results"][0]["state"], "blocked")
            self.assertEqual(result["results"][0]["result"]["blocked_by_operation"], first["operation_id"])
            await service.execute_operation("owner-3", first["operation_id"], retry=True)
            self.assertEqual(len(sends), 1)

    async def test_status_voice_and_send_use_only_their_actual_recipient_field(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = Service(root, None, lambda: True)
            self.addCleanup(service.ledger.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}}
            contact = "15550100101@s.whatsapp.net"
            historical = "15550100102@s.whatsapp.net"
            service.bridge.call = AsyncMock(return_value=[
                {"id": contact, "name": "Sample", "saved": True},
                {"id": historical, "name": "History only", "saved": False},
                {"id": "15550100103@s.whatsapp.net", "name": "Unconfirmed"},
                "15550100104@s.whatsapp.net",
            ])
            text = {"action": "send_text", "chat": contact, "audience": ["*"], "text": "Synthetic"}
            result = await service.owner("text-turn", "prepare", text)
            self.assertFalse(result["all_contacts"])
            self.assertEqual(result["accounts"]["shop"][0]["chat"], contact)
            self.assertEqual(result["lookup"]["shop"]["targets"], {contact: "Sample"})
            explicit = await service.owner("historical-turn", "prepare", {**text, "chat": historical})
            self.assertEqual(explicit["lookup"]["shop"]["targets"], {historical: "History only"})
            with self.assertRaisesRegex(ValueError, "chats="):
                await service.owner("text-turn", "prepare", {**text, "chat": "*"})
            voice = root / "example.ogg"
            voice.write_bytes(b"synthetic service fixture")
            status = {"action": "post_status", "type": "voice", "path": str(voice), "audience": ["*"]}
            result = await service.owner("status-turn", "prepare", status)
            self.assertTrue(result["all_contacts"])
            self.assertEqual(result["counts"], {"shop": 1})
            self.assertEqual(result["accounts"]["shop"], [{"type": "voice", "path": str(voice)}])
            plan = service.get_plan(result["operation_id"])[2]["accounts"]["shop"][0]
            self.assertEqual(plan["audience"], [contact])
            self.assertEqual(len(plan["expected_sha256"]), 64)
            service.bridge.call.assert_awaited_with("contacts", "shop", {"saved_only": True})

            saved_id = "5021@lid"
            service.bridge.call = AsyncMock(return_value=[{"id": saved_id, "phone": historical, "saved": True}])
            result = await service.owner("saved-lid-turn", "prepare", status)
            plan = service.get_plan(result["operation_id"])[2]["accounts"]["shop"][0]
            self.assertEqual(plan["audience"], [saved_id])

    async def test_legacy_all_contact_plan_keeps_receipts_without_retrying_its_old_audience(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.ledger.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}}
            service.ready = {"shop": {"status": "connected"}}
            service.bridge.call = AsyncMock(side_effect=[
                [{"id": "15550100101@s.whatsapp.net", "saved": True}],
                BridgeError("Synthetic rejection", "rejected"),
            ])
            prepared = await service.prepare_operation("original", {
                "action": "send_text", "chats": ["*"], "text": "Synthetic",
            })
            identifier = prepared["operation_id"]
            result = await service.execute_operation("original", identifier, retry=False)
            self.assertEqual(result["results"][0]["state"], "rejected")
            _, _, plan = service.get_plan(identifier)
            del plan["saved_contacts_only"]
            with service.db:
                service.db.execute("UPDATE plans SET plan=? WHERE id=?", (json.dumps(plan), identifier))

            status = await service.operation_status(identifier)
            self.assertEqual(status["results"], result["results"])
            with self.assertRaisesRegex(ValueError, "older contact list"):
                await service.execute_operation("retry", identifier, retry=True)
            self.assertEqual(service.bridge.call.await_count, 2)

    async def test_unlink_preserves_other_accounts_receipts_and_retry_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = Service(root, None, lambda: True)
            self.addCleanup(service.db.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}, "personal": {}}
            service.ready = {label: {"status": "connected"} for label in service.accounts}
            first, second = "15550100101@s.whatsapp.net", "15550100102@s.whatsapp.net"
            sends = []
            settled = False

            async def bridge(action, account, payload=None):
                if action == "contacts":
                    return [{"id": first, "name": f"{account} contact"}]
                if action == "send_result":
                    self.assertEqual(account, "personal")
                    self.assertEqual(payload["message_id"], sends[2][2])
                    return {"message_id": payload["message_id"], "status": "accepted"}
                if action == "send_text":
                    sends.append((account, payload["chat"], payload["message_id"]))
                    if account == "personal" and not settled:
                        if payload["chat"] == first:
                            raise BridgeError("Synthetic timeout", "unknown")
                        raise BridgeError("Synthetic rejection", "rejected")
                    return {"message_id": payload["message_id"], "status": "accepted"}
                return {}

            service.bridge.call = bridge
            # The wildcard uses the stored account order, with shop first.
            plan = await service.prepare_operation("turn-1", {
                "action": "send_text", "accounts": ["*"], "chats": [first, second], "text": "Synthetic",
            })
            operation_id = plan["operation_id"]
            await service.execute_operation("turn-1", operation_id, retry=False)
            await service.unlink("shop")
            stored = service.get_plan(operation_id)[2]
            self.assertEqual(list(stored["accounts"]), ["personal"])
            self.assertEqual(list(stored["lookup"]), ["personal"])
            repeated = await service.prepare_operation("repeat-turn", {
                "action": "send_text", "accounts": ["personal"], "chat": first, "text": "Synthetic",
            })
            blocked = await service.execute_operation("repeat-turn", repeated["operation_id"], retry=False)
            self.assertEqual(blocked["results"][0]["result"]["blocked_by_operation"], operation_id)
            status = await service.operation_status(operation_id)
            self.assertTrue(status["operation"]["scope_changed"])
            self.assertEqual([result["state"] for result in status["results"]], ["done", "rejected"])
            service.accounts["shop"] = {"_identity": {"id": "15550100115@s.whatsapp.net"}}
            service.ready["shop"] = {"status": "connected"}
            self.assertEqual((await service.operation_status(operation_id))["operation"]["counts"], {"personal": 2})
            settled = True
            retried = await service.execute_operation("retry-turn", operation_id, retry=True)
            self.assertEqual([result["state"] for result in retried["results"]], ["done", "done"])
            self.assertEqual([(account, chat) for account, chat, _ in sends], [
                ("shop", first), ("shop", second), ("personal", first), ("personal", second), ("personal", second),
            ])

    async def test_unlink_prevents_recreating_an_old_approval_with_a_reused_label(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.db.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}}
            service.bridge.call = AsyncMock(return_value={})
            args = {"action": "send_text", "accounts": ["shop"], "chat": "15550100101", "text": "Synthetic"}
            prepared = await service.prepare_operation("turn-1", args)
            await service.unlink("shop")
            service.accounts["shop"] = {"_identity": {"id": "15550100116@s.whatsapp.net"}}
            service.ready["shop"] = {"status": "connected"}
            with self.assertRaisesRegex(ValueError, "unlinked"):
                await service.prepare_operation("turn-1", args)
            with self.assertRaisesRegex(ValueError, "unlinked"):
                await service.execute_operation("turn-1", prepared["operation_id"], retry=False)
            self.assertFalse(any(call.args[0] == "send_text" for call in service.bridge.call.await_args_list))

    async def test_prepare_detects_unlink_during_recipient_lookup_even_when_label_is_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.db.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}}
            looking_up, resume_lookup = asyncio.Event(), asyncio.Event()

            async def bridge(action, account, payload=None):
                if action == "contacts":
                    looking_up.set()
                    await resume_lookup.wait()
                    return []
                return {}

            service.bridge.call = bridge
            args = {"action": "send_text", "accounts": ["shop"], "chat": "15550100101", "text": "Synthetic"}
            preparing = asyncio.create_task(service.prepare_operation("turn-1", args))
            await asyncio.wait_for(looking_up.wait(), 3)
            try:
                await service.unlink("shop")
                service.accounts["shop"] = {"_identity": {"id": "15550100116@s.whatsapp.net"}}
            finally:
                resume_lookup.set()
            with self.assertRaisesRegex(ValueError, "unlinked"):
                await preparing
            self.assertEqual(service.db.execute("SELECT COUNT(*) FROM plans").fetchone(), (0,))

    async def test_existing_orphan_receipt_can_be_checked_but_cannot_be_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.db.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"personal": {}}
            service.ready = {"personal": {"status": "connected"}}
            sent_id = None

            async def bridge(action, account, payload=None):
                nonlocal sent_id
                if action == "send_text":
                    self.assertIsNone(sent_id)
                    sent_id = payload["message_id"]
                    raise BridgeError("Synthetic timeout", "unknown")
                if action == "send_result":
                    self.assertEqual((account, payload["message_id"]), ("personal", sent_id))
                    return {"message_id": sent_id, "status": "accepted"}
                return []

            service.bridge.call = bridge
            args = {"action": "send_text", "chat": "15550100101", "text": "Synthetic"}
            plan = await service.prepare_operation("turn-1", args)
            operation_id = plan["operation_id"]
            await service.execute_operation("turn-1", operation_id, retry=False)
            with service.db:
                service.db.execute("DELETE FROM plans WHERE id=?", (operation_id,))
            status = await service.operation_status(operation_id)
            self.assertIsNone(status["operation"])
            self.assertEqual(status["results"][0]["state"], "done")
            with self.assertRaisesRegex(ValueError, "original plan is unavailable"):
                await service.prepare_operation("turn-1", args)
            with self.assertRaisesRegex(ValueError, "was not found"):
                await service.execute_operation("retry", operation_id, retry=True)

    async def test_unlink_drains_chatbot_work_only_for_the_removed_account(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.db.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}, "personal": {}}
            active = {label: asyncio.Event() for label in service.accounts}
            completed = []
            old_jobs = {}

            async def handle(event):
                account = event["account"]
                old_jobs[account] = asyncio.current_task()
                active[account].set()
                try:
                    await asyncio.Future()
                finally:
                    completed.append(account)

            async def bridge(action, account, payload=None):
                if action == "logout":
                    self.assertEqual(completed, ["shop"])
                    service.on_event({"event": "message", "account": "shop"})
                return {}

            service.bot.handle_event = handle
            service.bridge.call = bridge
            for account in active:
                service.on_event({"event": "message", "account": account})
            try:
                await asyncio.wait_for(asyncio.gather(*(event.wait() for event in active.values())), 3)
                await service.unlink("shop")
                await asyncio.sleep(0)
                self.assertEqual(service.jobs, {old_jobs["personal"]})
                self.assertTrue(old_jobs["shop"].cancelled())
            finally:
                tasks = list(service.jobs)
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    async def test_multi_account_retry_keeps_scope_and_does_not_resend_success(self):
        with tempfile.TemporaryDirectory() as directory:
            service = Service(Path(directory), None, lambda: True)
            self.addCleanup(service.db.close)
            self.addCleanup(service.bot.close)
            calls = []
            contacts = ["15550100101@s.whatsapp.net", "15550100102@s.whatsapp.net"]
            reject = True

            async def call(op, account, args=None):
                calls.append((op, account, args))
                if op == "contacts":
                    return [{"id": chat, "saved": True} for chat in contacts]
                if op == "logout":
                    return {"unlink_requested": True, "remote_unlink_confirmed": False}
                if op == "send_text":
                    if reject and account == "second" and args["chat"] == contacts[0]:
                        raise BridgeError("Denied", "rejected", 403)
                    return {"message_id": args["message_id"], "status": "accepted"}
                return {}

            service.bridge.call = call
            service.accounts = {"first": {}, "second": {}}
            service.ready = {name: {"status": "connected"} for name in service.accounts}
            args = {"action": "send_text", "accounts": ["*"], "chats": ["*"], "text": "Synthetic message"}
            plan = await service.owner("turn-1", "prepare", args)
            self.assertEqual(plan["counts"], {"first": 2, "second": 2})
            self.assertFalse(any(op == "send_text" for op, _, _ in calls))
            operation = {"operation_id": plan["operation_id"]}
            with self.assertRaises(ValueError):
                await service.owner("other-turn", "execute", operation)
            with self.assertRaises(ValueError):
                await service.owner("other-turn", "execute", {**operation, "retry": True})
            first = await service.owner("turn-1", "execute", operation)
            self.assertEqual([row["state"] for row in first["results"]], ["done", "done", "rejected", "done"])
            self.assertEqual(len([op for op, _, _ in calls if op == "send_text"]), 4)
            await service.owner("turn-1", "execute", operation)
            self.assertEqual(len([op for op, _, _ in calls if op == "send_text"]), 4)
            contacts.append("15550100103@s.whatsapp.net")
            repeat = await service.prepare_operation("turn-1", {**args, "limit": 10})
            self.assertEqual(repeat, plan)
            reject = False
            retry = await service.owner("turn-2", "execute", {**operation, "retry": True})
            self.assertEqual([row["state"] for row in retry["results"]], ["done"] * 4)
            self.assertEqual(len([op for op, _, _ in calls if op == "send_text"]), 5)
            self.assertEqual(calls[-1][1], "second")
            self.assertEqual(calls[-1][2]["chat"], contacts[0])
            result = await service.unlink("first")
            self.assertTrue(result["unlink_requested"])
            self.assertFalse(result["remote_unlinked"])
            self.assertEqual(list(service.accounts), ["second"])
            self.assertEqual(service.db.execute("SELECT DISTINCT account FROM operations").fetchall(), [("second",)])

    async def test_default_and_pause_operations_do_not_repeat_on_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_json(root / "setup.json", {"owner": "15550100100"})
            service = Service(root, None, lambda: True)
            self.addCleanup(service.ledger.close)
            self.addCleanup(service.bot.close)
            service.accounts = {"shop": {}, "personal": {}}

            async def apply(args, turn):
                proposal = await service.owner(turn, "prepare", args)
                ref = {"operation_id": proposal["operation_id"]}
                await service.owner(turn, "execute", ref)
                return ref

            await apply({"action": "set_default", "accounts": ["shop"]}, "default")
            self.assertEqual(service.targets({}), ["shop"])
            chat = "15550100111@s.whatsapp.net"
            await apply({"action": "pause", "chat": chat, "seconds": 60}, "pause")
            first = (await service.owner("lookup", "pauses", {"chat": chat}))["shop"]["paused_until"]
            ref = await apply({"action": "extend_pause", "chat": chat, "seconds": 60}, "extend")
            await service.owner("retry", "execute", {**ref, "retry": True})
            self.assertEqual((await service.owner("lookup", "pauses", {}))["shop"][chat], first + 60)

    async def test_verified_hook_text_and_exact_prepared_targets(self):
        origin = OwnerRequests()
        origin.record("profile/chat", "task-1", "turn-1", "Tolong kirim brosur ke tim A", authenticated=True)
        history = [{"role": "user", "content": "Tolong kirim brosur ke tim A", "message_id": "owner-1"}]
        origin.record("profile/chat", "task-1", "turn-2", "Pakai nomor toko ya", authenticated=True, history=history)
        origin.record("profile/chat", "task-1", "turn-1", "Do not reinstate an older request", authenticated=True)
        self.assertEqual(origin.get("profile/chat", "fake-task", "turn-2"), (None, []))
        self.assertEqual(origin.get("other-profile/chat", "task-1", "turn-2"), (None, []))
        self.assertEqual(origin.get("profile/chat", "task-1", "turn-1"), (None, []))
        current, previous = origin.get("profile/chat", "task-1", "turn-2")
        seen = []

        async def complete(**kwargs):
            seen.append(kwargs)
            return SimpleNamespace(parsed={"decision": "mismatch", "field": "target"})

        proposal = {"action": "send_media", "accounts": {"shop": [{"chat": "15550100199@s.whatsapp.net"}]}}
        outcome = await verify_request(SimpleNamespace(acomplete_structured=complete), current, previous, proposal)
        self.assertEqual((outcome["code"], outcome["field"]), ("operation_mismatch", "target"))
        payload = json.loads(seen[0]["input"][0]["text"])
        self.assertEqual(payload["current_owner_request"], "Pakai nomor toko ya")
        self.assertEqual(payload["earlier_owner_requests"], ["Tolong kirim brosur ke tim A"])
        self.assertEqual(payload["operation"], proposal)
        self.assertNotIn("tools", seen[0])
        self.assertNotIn("task", seen[0])
