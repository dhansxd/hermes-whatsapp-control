"""Hermes plugin registration. All network activity belongs to the profile worker."""

from contextvars import ContextVar
import json
import os
from pathlib import Path
import shutil

from .settings import (
    CUSTOMER_READ, CUSTOMER_WRITE, REPORT_ACTIONS,
    CHAT_RULES, JID, PLUGIN, SCHEDULE_ACTIONS, control_configured, phone_number, read_json,
)
from .owner_request import OwnerTurns


OWNER_ACTIONS = {
    "status", "configure", "set_default", "rename_account", "policy", "pause", "extend_pause", "resume", "pauses",
    "send_text", "send_media", "forward_message", "post_status", "recent_messages",
    "group_create", "group_members", "group_metadata", "group_list", "group_settings", "contacts",
    "operation_status", "retry_operation", "set_dm_reply", "local_time", "scheduled_operations", "cancel_scheduled",
    "get_persona", "react", "edit_text",
    "learn_style",
    "remind_owner", "report",
} | SCHEDULE_ACTIONS | set(CHAT_RULES) | CUSTOMER_READ | CUSTOMER_WRITE | REPORT_ACTIONS
READ_ACTIONS = {"status", "policy", "pauses", "recent_messages", "group_metadata", "group_list", "contacts",
                "operation_status", "local_time", "scheduled_operations", "get_persona", "learn_style"}
READ_ACTIONS |= CUSTOMER_READ | {"report"}
SCHEMA = {
    "name": "whatsapp_control",
    "description": (
        "Control linked WhatsApp accounts from the current Hermes session on any platform. "
        "Run explicit owner commands without asking again. "
        "Use set_inbox to retain selected customer messages within history_limit, inbox for waiting times and topic hints, "
        "search_inbox for source messages and transcripts (omit query to interpret by meaning). "
        "Use set_store with store to merge checkout settings, clear_store to stop and store to inspect. "
        "Use orders with optional order_id, chat and order_state. record_payment takes order_id and receipt from the owner or merchant only. "
        "process_order checks the payment or resumes a specific fulfillment. "
        "Use update_customer for state, notes, labels and product agreements. With draft_context show the draft only in the requesting Hermes session. "
        "Use link_catalog with catalog to share a named catalogue across chosen accounts, unlink_catalog to detach, "
        "catalogs to list links. To share old private items pass product_ids when linking their original account. Other accounts see Catalog/ID. set_pricing with pricing targets product_id, catalog "
        "or the account. Use save_product to merge catalogue fields. Map product.sources by name to kind, fields, match and optional interval_seconds/live. primary_sources maps field to preferred name. refresh_products checks selected product_ids now. Only selected public facts reach buyers via set_sales. "
        "Choose access direct for ready information or dyra with owner instructions and reference for private checks. Only the chatbot replies. Dyra handles transactions and verification for both. "
        "set_inbox and set_sales use chat, chats or their scope. Neither grants replies. "
        "For saved ads add product_id to send_text, send_media or post_status and optional audience_name instead of chats. "
        "set_audience saves chats. set_sales with ad_only limits group replies to direct ad quotes. "
        "Use record_sale only for owner-recorded sales with chat, source_id of ad and sale_id. "
        "For conditional DM follow-ups use scheduled send_text with if_unanswered. "
        "remind_owner schedules text to the owner only. report is a private summary, set_report schedules it daily. "
        "Call this tool in the same turn when the verified owner supplies the required details. "
        "If the owner omits the account, omit accounts and use the effective default. The only paired account "
        "is automatically the default. Ask for a sender only if there is no default and the action needs one. "
        "Use status to look up account names and stable IDs. Use rename_account with a new name to keep "
        "the same linked device, policies and history. Look up WhatsApp chat IDs with contacts or group_list. "
        "Status reports each account separately from the running service. Reconnecting means the saved "
        "device is retrying automatically. Suggest a QR repair only for an unpaired account or logout code 401. "
        "Select '*' only when the owner requests all accounts. "
        "Use set_dm_reply with chat or chats (phones including unsaved numbers, or LIDs) and enabled true or false when the owner "
        "asks to enable or disable replies to selected DMs. For a timed permission pass the "
        "requested start delay and/or duration in seconds. Tomorrow means 86400 seconds after the "
        "owner's message. "
        "Use learn_style with chat or chats and optional days to inspect available owner samples. "
        "Report actual coverage. Apply or correct a profile with set_style and instructions, or clear_style, "
        "using the same targets as set_persona. Manual persona takes priority. "
        "Use set_persona with instructions to change chatbot style without enabling replies. "
        "Target chat, chats (DMs and groups together allowed), or persona_scope. More specific rules take priority. "
        "When selected chats differ per account, use account_chats for persona, DM reply, schedule, flow "
        "or handoff actions. With configure, use account_chats with dm_mode or group_mode set to allowlist "
        "for each selected chat type. Use accounts and chats together when the owner explicitly wants the same chat list. "
        "To copy a chat's effective persona once, pass source_chat instead of instructions. "
        "Use clear_persona to revert the selected scope, get_persona to inspect effective instructions and sources "
        "or get_persona without targets to list saved rules. "
        "Use set_handoff for chat, chats or handoff_scope dm. Pass seconds or until_resumed to send one "
        "persona closing and pause when a guest asks for a human. Set manual_pause_seconds or manual_until_resumed "
        "for direct human replies. Use clear_handoff to restore broader defaults and policy to inspect rules. "
        "Use set_flow for chat, chats or flow_scope. Choose batch_ms for same-sender messages, presence_ms "
        "to wait for typing or recording, mark_read for receipts, typing for the composing indicator, "
        "multipart for separate text bubbles and part_delay_ms between bubbles. "
        "Use clear_flow to inherit broader rules. These settings do not enable replies. "
        "Use set_reply_schedule to make chatbot replies active only during a window, or to pause replies during "
        "a window and resume their existing policy afterward. Pass schedule_mode active or pause, and either "
        "chats with the selected group IDs or contact phones/LIDs, or schedule_scope for all groups, all DMs, or both. "
        "For 'balas grup ini selama 2 jam' use schedule_mode active and duration_seconds 7200. "
        "Use local_time to resolve the current date and time when needed. Use starts_at_local and ends_at_local for "
        "one-time clock dates, or weekdays with start_time and end_time for weekly hours. "
        "Use clear_reply_schedule on the same scope to remove a schedule. "
        "To schedule a WhatsApp send, forward, Status, or group change, use that action with either "
        "run_at_local for a local date/time or run_after_seconds for a delay from the owner's original command. "
        "For sends to all groups use destination_scope groups. For synced contacts and groups use all_chats. "
        "A queued result means it will run at the scheduled time. Use scheduled_operations to list the queue "
        "and cancel_scheduled with an operation_id to cancel a queued action. "
        "Use send_text for one manual reply. Use configure to set an overall policy. "
        "All automatic group replies require a WhatsApp mention of the receiving account. "
        "Use policy.add_exclude_chats or remove_exclude_chats for individual groups or senders in both DMs and groups. "
        "Use exclude_chats only for explicit replacement of the entire list. For DM-only exceptions use set_dm_reply. "
        "Use react or edit_text with chat, source_id from recent_messages, and text. For react give the emoji "
        "or empty text to remove it. Only the sending account's original text can be edited. "
        "Use recent_messages to locate an original message for forwarding or a quoted text reply. "
        "For a quoted reply use send_text with quote_id and one account and chat containing the original. "
        "For an existing operation use "
        "operation_status with its returned operation_id, or retry_operation if the owner wants to retry."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": sorted(OWNER_ACTIONS)},
            "accounts": {"type": "array", "items": {"type": "string"},
                         "description": "Account names or stable IDs. Omit to use the effective default."},
            "name": {"type": "string", "description": "New display name for rename_account."},
            "account_chats": {"type": "object",
                              "additionalProperties": {"type": "array", "items": {"type": "string"}},
                              "description": "Account names or IDs mapped to their own chat ID or phone lists. Replaces accounts and other chat selectors."},
            "chat": {"type": "string", "description": "WhatsApp chat ID, or phone number for a DM."},
            "chats": {"type": "array", "items": {"type": "string"},
                      "description": "Selected chat IDs or contact phones. For sends, ['*'] means all synced contacts."},
            "destination_scope": {"type": "string", "enum": ["groups", "all_chats"],
                                  "description": "For outbound chat sends or forwards. Select all groups or all synced contacts and groups."},
            "enabled": {"type": "boolean", "description": "For set_dm_reply, enable or disable automatic replies for the selected contact."},
            "persona_scope": {"type": "string", "enum": ["dm", "group", "all"],
                              "description": "All DMs, all groups, or the account, including future chats."},
            "flow_scope": {"type": "string", "enum": ["dm", "group", "all"]},
            "inbox_scope": {"type": "string", "enum": ["dm", "group", "all"]},
            "lookup": {"type":"object", "description":"Optional whole-catalog lookup for set_sales. Use access dyra with owner instructions or direct with name_column, fields and optional pricing and public overrides."},
            "sales_scope": {"type": "string", "enum": ["dm", "group", "all"]},
            "sender": {"type": "string", "description": "Buyer ID within a group."},
            "labels": {"type":"array", "items":{"type":"string"}},
            "note": {"type":"string", "description":"Private owner note."},
            "state": {"type":"string", "enum":["waiting_owner","waiting_customer","done"]},
            "open_topics": {"type":"array", "items":{"type":"string"}},
            "since": {"type":"number", "description":"Unix seconds, inclusive."},
            "before": {"type":"number", "description":"Unix seconds, exclusive."},
            "query": {"type":"string"},
            "store": {"type":"object","description":"Store fields recipient, transfer, instructions, contact, qris image path, optional qris_tool, proof_tool, proof_ttl_seconds, payment_tool, delivery_text, auto_buy (boolean), supplier_tool, fulfillment (own goods instructions), on_sale. Use null to remove a field."},
            "order_id":{"type":"string"},
            "order_state":{"type":"string"},
            "receipt":{"type":"object","description":"Merchant transaction with order_id, amount (integer IDR), currency, recipient, paid_at (zoned ISO), status paid and unique reference."},
            "product_id": {"type":"string"},
            "catalog": {"type":"string", "description":"Shared catalogue name. Use Catalog/ID for linked products."},
            "pricing": {"type":"object","description":"One unit rule: fixed rupiah, add rupiah or percent on cost plus fee. Empty object clears. link_catalog sets base price rule."},
            "audience_name": {"type":"string"},
            "sale_id": {"type":"string"},
            "ad_only": {"type":"boolean"},
            "if_unanswered": {"type":"boolean"},
            "report_time": {"type":"string", "description":"Daily HH:MM."},
            "temporary": {"type":"boolean", "description":"For an active schedule, restore prior policy outside this interval."},
            "product_ids": {"type":"array", "items":{"type":"string"}, "description":"Products available for this chat. ['*'] selects all."},
            "product": {"type":"object", "description":"Public fields name, sku, variant, stock, unit, quality, warranty, specs (public attributes), year, color, mileage, condition, price, location, availability (sold for sold units), description. Use public for additional buyer facts. Owner-only cost, fee, pricing, private, margin, minimum, supplier, aliases, fulfillment and on_sale (manual or owner-directed write instructions, reference, when). Reusable ad text, photo and video file paths."},
            "agreement": {"type":"string", "description":"Public agreement with this buyer about product_id."},
            "notify_on": {"type":"array", "items":{"type":"string","enum":["cod","arrival","payment"]}},
            "batch_ms": {"type": "integer", "minimum": 0, "maximum": 60000},
            "presence_ms": {"type": "integer", "minimum": 0, "maximum": 60000},
            "part_delay_ms": {"type": "integer", "minimum": 0, "maximum": 60000},
            "mark_read": {"type": "boolean"},
            "typing": {"type": "boolean"},
            "multipart": {"type": "boolean"},
            "days": {"type": "number", "description": "Requested lookback for learn_style."},
            "instructions": {"type": "string", "description": "Owner instructions for set_persona or style cues for set_style."},
            "persona_mode": {"type": "string", "enum": ["inherit", "only", "append"],
                             "description": "By default replace the selected rule and inherit broader rules. Use only for standalone instructions, append to add to the existing rule."},
            "start_after_seconds": {"type": "integer",
                                    "description": "Relative start from the owner's original message. Set_reply_schedule accepts past starts as negative seconds."},
            "duration_seconds": {"type": "integer", "minimum": 1,
                                 "description": "For set_dm_reply or set_reply_schedule. Duration from the start."},
            "schedule_mode": {"type": "string", "enum": ["active", "pause"],
                              "description": "Active means replies only during the interval. Pause suspends replies during the interval."},
            "schedule_scope": {"type": "string", "enum": ["dm", "group", "all"],
                               "description": "All DMs, all groups, or both. Omit to use the selected chats."},
            "starts_at_local": {"type": "string", "description": "Start date and time in ISO format, e.g. 2026-12-04T19:13."},
            "ends_at_local": {"type": "string", "description": "End date and time in ISO format, e.g. 2026-12-04T21:00."},
            "weekdays": {"type": "array", "items": {"type": "integer", "minimum": 1, "maximum": 7},
                         "description": "Weekly start days. Monday=1 and Sunday=7. For daily hours pass all seven."},
            "start_time": {"type": "string", "description": "Weekly start time as HH:MM."},
            "end_time": {"type": "string", "description": "Weekly end time as HH:MM. An earlier time ends the next day."},
            "timezone": {"type": "string", "description": "IANA time zone if the owner specifies one. Otherwise use the Hermes or Mac time zone."},
            "run_at_local": {"type": "string", "description": "One-time local date/time for an outbound action, e.g. 2026-12-05T08:30."},
            "run_after_seconds": {"type": "integer", "minimum": 0,
                                  "description": "Delay the outbound action by these seconds from the owner's original command."},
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
            "until_resumed": {"type": "boolean", "description": "Hold until resume instead of seconds for pause, extend_pause or set_handoff."},
            "handoff_scope": {"type": "string", "enum": ["dm"], "description": "All DMs, including future contacts."},
            "manual_pause_seconds": {"type": "integer", "minimum": 1},
            "manual_until_resumed": {"type": "boolean"},
            "notify_owner": {"type": "boolean", "description": "Send handoff alerts to the configured owner DM only when requested."},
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
    """Verify a command received by the built-in WhatsApp gateway."""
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

    from .runtime import active_install, profile_timezone, request_worker, runtime_path
    from .cli import add_arguments, run
    from .chatbot import CHATBOT_LLM_TASK

    entry = __file__
    root = runtime_path(get_hermes_home())
    install = Path(entry).stat()
    generation = (install.st_dev, install.st_ino)

    ctx.register_skill(
        "whatsapp-control", Path(entry).parent / "skills" / "whatsapp-control" / "SKILL.md",
        description="Use from any Hermes session to link or manage WhatsApp Control accounts, chats, groups, Status, chatbot replies, schedules, catalogs or orders.",
    )
    ctx.register_auxiliary_task(
        CHATBOT_LLM_TASK,
        display_name="WhatsApp Control Chatbot",
        description="Model for automatic WhatsApp Control replies. Auto follows the main Hermes model.",
    )

    def adapter_factory(config):
        from .adapter import ControlAdapter

        return ControlAdapter(config, root, ctx.llm, lambda: active_install(entry, ctx.plugin_id, generation), dispatch=getattr(ctx,"dispatch_tool",None))

    ctx.register_platform(
        name="whatsapp_control", label="WhatsApp Control", adapter_factory=adapter_factory,
        check_fn=lambda: shutil.which("node") is not None,
        is_connected=lambda _: control_configured(root),
        env_enablement_fn=lambda: {"install_generation": list(generation)},
    )

    owner_turns = OwnerTurns()
    tool_turn = ContextVar("whatsapp_control_tool_turn", default="")

    def origin(session_id):
        root = runtime_path(get_hermes_home())
        platform = get_session_env("HERMES_SESSION_PLATFORM") or get_session_env("HERMES_SESSION_SOURCE")
        if platform == "whatsapp_control" or get_session_env("HERMES_CRON_SESSION") == "1":
            return root, None
        if platform == "whatsapp":
            if owner_turn(root / "setup.json", get_session_env, ctx.profile_name):
                return root, session_value(get_session_env, "CHAT_ID")
            return root, None
        # Hermes admits users and selects tools for each session. Native clients
        # (including the CLI) need neither a messaging actor nor a WhatsApp DM.
        if not session_id or session_value(get_session_env, "PROFILE") not in {"", ctx.profile_name}:
            return root, None
        return root, (platform, session_id, session_value(get_session_env, "CHAT_ID"),
                      session_value(get_session_env, "THREAD_ID"), session_value(get_session_env, "ACTOR_ID"))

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
            owner_turns.observe((str(root), chat), message_id, raw.get("timestamp"))

    def record_owner_turn(conversation_history=None, task_id=None, turn_id=None, parent_session_id=None,
                          session_id=None, platform=None, **_):
        if parent_session_id:
            return
        root, route = origin(session_id)
        if not route or not isinstance(turn_id, str):
            return
        # The staged user row identifies this inbound event even when Hermes
        # retains the opening DM's routing context for a queued follow-up.
        row = conversation_history[-1] if isinstance(conversation_history, list) and conversation_history else None
        authenticated = (isinstance(row, dict) and row.get("role") == "user" and isinstance(row.get("content"), (str, list))
                         and row.get("display_kind") is None)
        message_id = sent_at = None
        if get_session_env("HERMES_SESSION_PLATFORM") == "whatsapp":
            message_id = row.get("platform_message_id") if authenticated else None
            authenticated = isinstance(message_id, str) and bool(message_id.strip())
        elif platform in {"whatsapp", "whatsapp_control"}:
            return
        elif authenticated:
            sent_at = row.get("timestamp")
        owner_turns.record((str(root), route), task_id, turn_id, authenticated=authenticated,
                           message_id=message_id, sent_at=sent_at)

    def bind_tool_turn(tool_name, args, next_call, turn_id=None, **_):
        if tool_name != "whatsapp_control":
            return next_call(args)
        token = tool_turn.set(turn_id if isinstance(turn_id, str) else "")
        try:
            return next_call(args)
        finally:
            tool_turn.reset(token)

    async def handle(args, task_id=None, turn_origin=None, session_id=None, **_):
        try:
            root, route = origin(session_id)
            if not route or turn_origin:
                if get_session_env("HERMES_SESSION_PLATFORM") == "whatsapp":
                    raise ValueError("This operation requires a verified WhatsApp owner DM with Hermes actor context.")
                raise ValueError("This tool requires the current Hermes user session.")
            if not active_install(entry, ctx.plugin_id):
                return json.dumps({"error": "WhatsApp Control is disabled."})
            action = args.get("action")
            if action not in OWNER_ACTIONS:
                return json.dumps({"error": "Unknown WhatsApp operation."})
            host_turn = tool_turn.get()
            turn_key = ((str(root), route), task_id, host_turn)
            if not owner_turns.is_current(*turn_key):
                raise ValueError("This tool requires the current authenticated owner turn.")
            args = {key: val for key, val in args.items() if key != "_command_sent_at"}
            relative_reply = action in {"set_dm_reply", "set_reply_schedule"} and args.keys() & {"start_after_seconds", "duration_seconds"}
            if relative_reply or "run_after_seconds" in args:
                sent_at = owner_turns.sent_at(*turn_key)
                if sent_at is None:
                    raise ValueError("The original command time is unavailable. Please send the timed request again.")
                args["_command_sent_at"] = sent_at
            elif action == "set_reply_schedule" and "ends_at_local" in args and "starts_at_local" not in args:
                args["_command_sent_at"] = owner_turns.sent_at(*turn_key)
            if (action in {"set_reply_schedule", "local_time", "set_report", "report"} or "run_at_local" in args) and "timezone" not in args:
                args["timezone"] = profile_timezone()

            async def worker(verb, arguments):
                return await request_worker(root, "owner", {"turn": host_turn, "action": verb, "args": arguments})

            if action in READ_ACTIONS or action == "cancel_scheduled":
                result = await worker(action, args)
            else:
                if action == "set_store" and (args.get("store") or {}).get("qris"):
                    args = {**args, "store": {**args["store"], "qris":attachment_path(args["store"]["qris"],root)}}
                if action == "save_product" and args.get("product"):
                    args = {**args, "product": {k: attachment_path(v, root) if k in {"photo", "video"} and v else v
                                                for k, v in args["product"].items()}}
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
                if (origin(session_id) != (root, route) or not owner_turns.is_current(*turn_key)
                        or not active_install(entry, ctx.plugin_id)):
                    raise ValueError("The owner turn or plugin activation changed before execution.")
                result = await worker("execute", {"operation_id": prepared["operation_id"], "retry": retry})
                if prepared.get("destination_scope"):
                    result["destinations_per_account"] = prepared["counts"]
                elif prepared.get("all_contacts"):
                    result["synced_contacts_per_account"] = prepared["counts"]
            return json.dumps(result, ensure_ascii=False)
        except (OSError, RuntimeError, ValueError) as error:
            return json.dumps({"error": str(error)})

    ctx.register_hook("pre_gateway_dispatch", observe_whatsapp_time)
    ctx.register_hook("pre_llm_call", record_owner_turn)
    ctx.register_middleware("tool_execution", bind_tool_turn)
    ctx.register_tool("whatsapp_control", "whatsapp_control", SCHEMA, handle, is_async=True)
    ctx.register_cli_command(
        "whatsapp-control", "Manage separately paired WhatsApp accounts",
        add_arguments, lambda args: run(ctx, entry, args),
    )
