"""Hermes plugin registration. All network activity belongs to the profile worker."""

import asyncio
from contextvars import ContextVar
import json
import os
from pathlib import Path
import shutil

from .settings import PLUGIN, JID, control_configured, phone_number, read_json
from .owner_request import OwnerRequests, verify_request


OWNER_ACTIONS = {
    "status", "configure", "set_default", "policy", "pause", "extend_pause", "resume", "pauses",
    "send_text", "send_media", "forward_message", "post_status", "recent_messages",
    "group_create", "group_members", "group_metadata", "group_list", "group_settings", "contacts",
    "operation_status", "retry_operation", "set_dm_reply",
}
READ_ACTIONS = {"status", "policy", "pauses", "recent_messages", "group_metadata", "group_list", "contacts", "operation_status"}
OWNER_CONTROL_GUIDANCE = (
    "For WhatsApp Control, a complete request from this owner is authorization to act in this turn. "
    "Use this conversation and Control lookups to resolve details. Do not ask for confirmation again. "
    "Correct mismatched tool arguments in this turn. Ask only for a specific detail that remains missing. "
    "Report technical failures and unknown receipts as such."
)

SCHEMA = {
    "name": "whatsapp_control",
    "description": (
        "Run explicit WhatsApp owner commands without asking again. "
        "Call this tool in the same turn when the verified owner supplies the required details. "
        "If the owner omits the account, omit accounts and use the effective default. The only paired account "
        "is automatically the default. Ask for a sender only if there is no default and the action needs one. "
        "Look up paired accounts with status and WhatsApp IDs with contacts or group_list. "
        "Select '*' only when the owner requests all accounts. "
        "Use set_dm_reply with one contact's phone or LID in chat and enabled true or false when the owner "
        "asks to enable or disable automatic replies for that contact. For a timed permission pass the "
        "requested start delay and/or duration in seconds. Tomorrow means 86400 seconds after the "
        "owner's message. Ask for a duration if the owner only says 'hari ini saja'. "
        "Use send_text for one manual reply. Use configure to set an overall policy. "
        "Use recent_messages to locate an original message for forwarding or a quoted text reply. "
        "For a quoted reply use send_text with quote_id and one account and chat containing the original. "
        "For an existing operation use "
        "operation_status with its returned operation_id, or retry_operation if the owner wants to retry. "
        "On operation_mismatch, correct the arguments in this turn. On missing_detail, use conversation or "
        "lookups first and ask only for the reported field if still unknown. Report review_unavailable as a failure."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": sorted(OWNER_ACTIONS)},
            "accounts": {"type": "array", "items": {"type": "string"},
                         "description": "Omit when the owner did not choose a sender. Uses the effective default."},
            "chat": {"type": "string", "description": "WhatsApp chat ID, or phone number for a DM."},
            "chats": {"type": "array", "items": {"type": "string"}, "description": "Explicit destinations, or ['*'] when the owner asks for all synced contacts."},
            "enabled": {"type": "boolean", "description": "For set_dm_reply, enable or disable automatic DM replies for this contact."},
            "start_after_seconds": {"type": "integer", "minimum": 0,
                                    "description": "For set_dm_reply with enabled true. Delay from the owner's original message; defaults to zero."},
            "duration_seconds": {"type": "integer", "minimum": 1,
                                 "description": "For set_dm_reply with enabled true. Duration from the start; omit for no end."},
            "text": {"type": "string"},
            "type": {"type": "string", "enum": ["text", "image", "video", "audio", "voice", "document"],
                     "description": "For Status, use text, image, video, or voice. Voice uses a mono Ogg/Opus file."},
            "path": {"type": "string", "description": "Path of the owner's explicitly selected file."},
            "source_chat": {"type": "string", "description": "WhatsApp source chat on the same sending account."},
            "source_id": {"type": "string", "description": "Message ID returned by recent_messages."},
            "quote_id": {"type": "string", "description": "For send_text, the original message ID from recent_messages in the same account and destination chat."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 30, "description": "How many recent messages to search."},
            "caption": {"type": "string"},
            "audience": {"type": "array", "items": {"type": "string"}, "description": "Explicit Status recipients. Use ['*'] only if the owner explicitly selects all synced contacts."},
            "subject": {"type": "string"},
            "description": {"type": "string"},
            "announce": {"type": "boolean"},
            "restrict": {"type": "boolean"},
            "participants": {"type": "array", "items": {"type": "string"}},
            "member_action": {"type": "string", "enum": ["add", "remove", "promote", "demote"]},
            "seconds": {"type": "integer", "minimum": 1},
            "policy": {
                "type": "object",
                "description": "Chatbot settings, e.g. dm_mode all, group_mode off, instructions, history_limit, handoff_seconds, image_enabled, or voice_enabled for voice-note transcription.",
            },
            "operation_id": {"type": "string", "description": "ID from a previous operation result."},
        },
        "required": ["action"],
    },
}


def session_value(session_env, name):
    key = "HERMES_SESSION_" + name
    # Hermes falls back to the environment when a ContextVar is unset.
    if key in os.environ:
        return ""
    value = session_env(key)
    return value if isinstance(value, str) else ""


def owner_turn(setup_file, session_env, expected_profile):
    def value(name):
        return session_value(session_env, name)

    if value("PLATFORM") != "whatsapp" or value("CHAT_TYPE") not in {"dm", "direct"}:
        return False
    # The stock single-profile gateway can leave the route profile empty.
    if value("PROFILE") not in {"", expected_profile}:
        return False
    actor = value("ACTOR_ID")
    sender = value("USER_ID")
    alternative = value("USER_ID_ALT")
    chat = value("CHAT_ID")
    if not actor or actor not in {sender, alternative}:
        return False
    return owner_dm(setup_file, chat, sender, alternative, actor)


def owner_dm(setup_file, chat, sender, alternative, actor):
    if not isinstance(chat, str):
        return False
    chat_number = phone_number(chat)
    if not chat_number and not (JID.fullmatch(chat) and chat.endswith("@lid")):
        return False
    sender_numbers = {number for value in (sender, alternative) if (number := phone_number(value))}
    if chat_number and chat_number not in sender_numbers:
        return False
    # A Control setup error must not interrupt an ordinary Hermes conversation.
    try:
        if not control_configured(setup_file.parent):
            return False
        config = read_json(setup_file)
    except (OSError, ValueError):
        return False
    if not isinstance(config, dict):
        return False
    owner = phone_number(config.get("owner"))
    expected_chat = config.get("owner_chat")
    if expected_chat and expected_chat != chat:
        return False
    if not owner or sender_numbers - {owner}:
        return False
    if not sender_numbers:
        # A locally configured exact LID is trusted only when the current DM and
        # actor both use that LID, and Hermes didn't offer a conflicting PN.
        if not (expected_chat == chat == actor and chat.endswith("@lid")):
            return False
    return True


def attachment_path(raw, root):
    # Keep Hermes's documented file policy in force. If an older or changed
    # installation cannot provide it, fail before the worker opens the file.
    try:
        from agent.file_safety import raise_if_read_blocked
        from agent.runtime_cwd import resolve_agent_cwd
    except ImportError as error:
        raise RuntimeError("This Hermes installation cannot check attachment paths.") from error

    if not isinstance(raw, str) or not raw:
        raise ValueError("Select an attachment path.")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path(resolve_agent_cwd()) / path
    path = path.resolve(strict=True)
    raise_if_read_blocked(str(path))
    if not path.is_file() or path.is_relative_to(root.resolve()):
        raise ValueError("Select a regular attachment outside the plugin's private data directory.")
    return str(path)


def register(ctx):
    from gateway.session_context import get_session_env
    from hermes_constants import get_hermes_home

    from .runtime import active_install, request_worker, runtime_path
    from .cli import add_arguments, run
    from .chatbot import CHATBOT_LLM_TASK

    entry = __file__
    root = runtime_path(get_hermes_home())
    install = Path(entry).stat()
    generation = (install.st_dev, install.st_ino)

    ctx.register_auxiliary_task(
        CHATBOT_LLM_TASK,
        display_name="WhatsApp Control Chatbot",
        description="Model for automatic WhatsApp Control replies. Auto follows the main Hermes model.",
    )

    def adapter_factory(config):
        from .adapter import ControlAdapter

        return ControlAdapter(config, root, ctx.llm, lambda: active_install(entry, ctx.plugin_id, generation))

    ctx.register_platform(
        name="whatsapp_control", label="WhatsApp Control", adapter_factory=adapter_factory,
        check_fn=lambda: shutil.which("node") is not None,
        is_connected=lambda _: control_configured(root),
        env_enablement_fn=lambda: {"install_generation": list(generation)},
    )

    requests = OwnerRequests()
    tool_turn = ContextVar("whatsapp_control_tool_turn", default="")

    def origin():
        root = runtime_path(get_hermes_home())
        if owner_turn(root / "setup.json", get_session_env, ctx.profile_name):
            return root, session_value(get_session_env, "CHAT_ID")
        return root, ""

    def observe_whatsapp_time(event=None, **_):
        source = getattr(event, "source", None)
        platform = getattr(source, "platform", None)
        if getattr(platform, "value", platform) != "whatsapp" or source.chat_type not in {"dm", "direct"}:
            return
        if getattr(source, "profile", None) not in {None, "", ctx.profile_name}:
            return
        raw = getattr(event, "raw_message", None)
        message_id = getattr(event, "message_id", None)
        if (not isinstance(raw, dict) or not isinstance(message_id, str) or not message_id
                or raw.get("messageId") != message_id or raw.get("nativeType") == "pollUpdateMessage"):
            return
        chat = source.chat_id
        sender = source.user_id
        root = runtime_path(get_hermes_home())
        if raw.get("chatId") == chat and raw.get("senderId") == sender and owner_dm(
            root / "setup.json", chat, sender, getattr(source, "user_id_alt", None), sender
        ):
            requests.observe((str(root), chat), message_id, raw.get("timestamp"))

    def record_request(user_message=None, conversation_history=None, task_id=None, turn_id=None,
                       parent_session_id=None, **_):
        if parent_session_id:
            return
        root, chat = origin()
        if not chat or not isinstance(turn_id, str):
            return
        # The staged user row identifies this inbound event even when Hermes
        # retains the opening DM's routing context for a queued follow-up.
        row = conversation_history[-1] if isinstance(conversation_history, list) and conversation_history else None
        message_id = row.get("platform_message_id") if isinstance(row, dict) else None
        authenticated = (isinstance(message_id, str) and bool(message_id.strip())
                         and row.get("role") == "user" and isinstance(row.get("content"), (str, list))
                         and row.get("display_kind") is None)
        requests.record((str(root), chat), task_id, turn_id, user_message, authenticated=authenticated,
                        message_id=message_id, history=conversation_history[:-1] if authenticated else ())
        if authenticated and active_install(entry, ctx.plugin_id):
            return {"context": OWNER_CONTROL_GUIDANCE}

    def bind_tool_turn(tool_name, args, next_call, turn_id=None, **_):
        if tool_name != "whatsapp_control":
            return next_call(args)
        token = tool_turn.set(turn_id if isinstance(turn_id, str) else "")
        try:
            return next_call(args)
        finally:
            tool_turn.reset(token)

    async def handle(args, task_id=None, turn_origin=None, **_):
        try:
            root, chat = origin()
            if not chat or turn_origin:
                return json.dumps({"error": "This operation requires a verified WhatsApp owner DM with Hermes actor context."})
            if not active_install(entry, ctx.plugin_id):
                return json.dumps({"error": "WhatsApp Control is disabled."})
            action = args.get("action")
            if action not in OWNER_ACTIONS:
                return json.dumps({"error": "Unknown WhatsApp operation."})
            host_turn = tool_turn.get()
            request_key = ((str(root), chat), task_id, host_turn)
            current, previous = requests.get(*request_key)
            if current is None:
                raise ValueError("No authenticated owner request is available for this Hermes turn.")
            args = {key: val for key, val in args.items() if key != "_command_sent_at"}
            if action == "set_dm_reply" and args.keys() & {"start_after_seconds", "duration_seconds"}:
                sent_at = requests.sent_at(*request_key)
                if sent_at is None:
                    raise ValueError("The original WhatsApp message time is unavailable. Please send the timed request again.")
                args["_command_sent_at"] = sent_at

            async def worker(verb, arguments):
                return await request_worker(root, "owner", {"turn": host_turn, "action": verb, "args": arguments})

            if action in READ_ACTIONS:
                result = await worker(action, args)
            else:
                if not current:
                    raise ValueError("No authenticated owner request is available for this Hermes turn.")
                if action in {"send_media", "post_status"} and args.get("path"):
                    args = {**args, "path": attachment_path(args["path"], root)}

                retry = action == "retry_operation"
                if retry:
                    prepared = (await worker("operation_status", args))["operation"]
                    if prepared is None:
                        raise ValueError("The original plan is unavailable. Only receipt status can be checked.")
                    if not prepared["accounts"]:
                        raise ValueError("All accounts from this operation were unlinked.")
                else:
                    prepared = await worker("prepare", args)
                if issue := await verify_request(ctx.llm, current, previous, prepared, retry=retry):
                    return json.dumps(issue)
                if prepared.get("all_contacts") and not retry:
                    summary = ", ".join(f"{account}: {count}" for account, count in prepared["counts"].items())
                    await asyncio.to_thread(ctx.post_message, f"WhatsApp · {prepared['action']} · synced contacts ({summary})")
                if (origin() != (root, chat) or not requests.get(*request_key)[0]
                        or not active_install(entry, ctx.plugin_id)):
                    raise ValueError("The owner turn or plugin activation changed before execution.")
                result = await worker("execute", {"operation_id": prepared["operation_id"], "retry": retry})
                if prepared.get("all_contacts"):
                    result["synced_contacts_per_account"] = prepared["counts"]
            return json.dumps(result, ensure_ascii=False)
        except (OSError, RuntimeError, ValueError) as error:
            return json.dumps({"error": str(error)})

    ctx.register_hook("pre_gateway_dispatch", observe_whatsapp_time)
    ctx.register_hook("pre_llm_call", record_request)
    ctx.register_middleware("tool_execution", bind_tool_turn)
    ctx.register_tool("whatsapp_control", "whatsapp_control", SCHEMA, handle, is_async=True)
    ctx.register_cli_command(
        "whatsapp-control", "Manage separately paired WhatsApp accounts",
        add_arguments, lambda args: run(ctx, entry, args),
    )
