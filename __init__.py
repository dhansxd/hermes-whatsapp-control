"""Hermes plugin registration. All network activity belongs to the profile worker."""

import asyncio
import json
import os

from .settings import PLUGIN, JID, phone_number, read_json


OWNER_ACTIONS = {
    "status", "configure", "pause", "resume", "send_text", "send_media", "post_status",
    "group_create", "group_members", "group_metadata", "group_list", "group_settings", "contacts",
}

SCHEMA = {
    "name": "whatsapp_control",
    "description": (
        "Execute an explicit WhatsApp request from the verified owner. Look up paired accounts "
        "with status and their local WhatsApp IDs with contacts or group_list. Use one or more "
        "account labels or '*' only when the owner requests all accounts. For outgoing actions "
        "use idempotency_key unique to the request and reuse it only for retries of that action."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": sorted(OWNER_ACTIONS)},
            "accounts": {"type": "array", "items": {"type": "string"}},
            "chat": {"type": "string", "description": "WhatsApp chat ID, or phone number for a DM."},
            "chats": {"type": "array", "items": {"type": "string"}, "description": "Explicit destinations, or ['*'] when the owner asks for all synced contacts."},
            "text": {"type": "string"},
            "type": {"type": "string", "enum": ["text", "image", "video", "audio", "voice", "document"]},
            "path": {"type": "string", "description": "Path of the owner's explicitly selected file."},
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
                "description": "Chatbot settings, e.g. dm_mode all, group_mode off, instructions, history_limit, handoff_seconds, image_enabled, or reply_mode text/voice/match.",
            },
            "idempotency_key": {"type": "string"},
        },
        "required": ["action"],
    },
}


def owner_turn(config, session_env, expected_profile):
    def value(name):
        key = "HERMES_SESSION_" + name
        # get_session_env can fall back to unbound process environment. Never use
        # process-provided identity for privileged requests.
        return session_env(key) if key not in os.environ else ""

    if value("PLATFORM") != "whatsapp" or value("CHAT_TYPE") not in {"dm", "direct"}:
        return ""
    # The stock single-profile gateway can leave the route profile empty.
    if not value("MESSAGE_ID") or value("PROFILE") not in {"", expected_profile}:
        return ""
    actor = value("ACTOR_ID")
    sender = value("USER_ID")
    alternative = value("USER_ID_ALT")
    chat = value("CHAT_ID")
    if not actor or actor not in {sender, alternative}:
        return ""
    chat_number = phone_number(chat)
    if not chat_number and not (JID.fullmatch(chat) and chat.endswith("@lid")):
        return ""
    if chat_number and chat_number not in {phone_number(sender), phone_number(alternative)}:
        return ""
    owner = config.get("owner")
    if not owner or owner not in {phone_number(sender), phone_number(alternative)}:
        return ""
    expected_chat = config.get("owner_chat")
    if expected_chat and expected_chat != chat:
        return ""
    return value("MESSAGE_ID")


def register(ctx):
    from gateway.session_context import get_session_env
    from hermes_constants import get_hermes_home

    from .runtime import active_install, request_worker, runtime_path
    from .cli import add_arguments, run

    entry = __file__

    def handle(args, **_):
        try:
            root = runtime_path(get_hermes_home())
            turn = owner_turn(read_json(root / "setup.json"), get_session_env, ctx.profile_name)
            if not turn:
                return json.dumps({"error": "This operation requires a verified WhatsApp owner DM with Hermes actor context."})
            if not active_install(entry, ctx.plugin_id):
                return json.dumps({"error": "WhatsApp Control is disabled."})
            action = args.get("action")
            if action not in OWNER_ACTIONS:
                return json.dumps({"error": "Unknown WhatsApp operation."})
            if args.get("path"):
                from agent.file_safety import raise_if_read_blocked
                from agent.runtime_cwd import resolve_agent_cwd
                from pathlib import Path

                path = Path(args["path"]).expanduser()
                if not path.is_absolute():
                    path = Path(resolve_agent_cwd()) / path
                path = path.resolve(strict=True)
                raise_if_read_blocked(str(path))
                if not path.is_file() or path.is_relative_to(root.resolve()):
                    return json.dumps({"error": "Select a regular attachment outside the plugin's private data directory."})
                args = {**args, "path": str(path)}
            result = asyncio.run(request_worker(root, "owner", {"turn": turn, "action": action, "args": args}))
            return json.dumps(result, ensure_ascii=False)
        except (OSError, RuntimeError, ValueError) as error:
            return json.dumps({"error": str(error)})

    ctx.register_tool("whatsapp_control", "whatsapp_control", SCHEMA, handle)
    ctx.register_cli_command(
        "whatsapp-control", "Manage separately paired WhatsApp accounts",
        add_arguments, lambda args: run(ctx, entry, args),
    )
