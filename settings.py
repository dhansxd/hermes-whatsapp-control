"""Profile-owned configuration and bounded input validation."""

import json
import os
import re
from pathlib import Path


PLUGIN = "hermes-whatsapp-control"
SCHEDULE_ACTIONS = {"set_reply_schedule", "clear_reply_schedule"}
PERSONA_ACTIONS = {"set_persona", "clear_persona"}
HANDOFF_ACTIONS = {"set_handoff", "clear_handoff"}
STYLE_ACTIONS = {"set_style", "clear_style"}
FLOW_ACTIONS = {"set_flow", "clear_flow"}
REPORT_ACTIONS = {"set_report", "clear_report"}
CUSTOMER_READ = {"inbox", "search_inbox", "draft_context", "products", "catalogs", "refresh_products"}
CUSTOMER_WRITE = {"update_customer", "save_product", "delete_product", "link_catalog", "unlink_catalog", "set_pricing"}
CUSTOMER_READ.update({'store','orders'})
CUSTOMER_WRITE.update({'set_store','clear_store','record_payment','process_order'})
CUSTOMER_READ.update({"audiences", "ad_stats"})
CUSTOMER_WRITE.update({"set_audience", "delete_audience", "record_sale"})
FLOW_TIMINGS = {"batch_ms", "presence_ms", "part_delay_ms"}
FLOW_FLAGS = {"mark_read", "typing", "multipart", "allow_silent"}
CHAT_RULES = {action: rule for rule, actions in (("persona", PERSONA_ACTIONS), ("handoff", HANDOFF_ACTIONS),
                                                 ("style", STYLE_ACTIONS), ("flow", FLOW_ACTIONS)) for action in actions}
CHAT_RULES.update({"set_inbox": "tracking", "clear_inbox": "tracking", "set_sales": "sale", "clear_sales": "sale"})
ACCOUNT_CHAT_ACTIONS = set(CHAT_RULES) | SCHEDULE_ACTIONS | {"configure", "get_persona", "set_dm_reply"}
ACCOUNT = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")
PHONE = re.compile(r"[1-9][0-9]{5,14}\Z")
JID = re.compile(r"[0-9]+(?:-[0-9]+)?@(?:s\.whatsapp\.net|lid|g\.us)\Z")

POLICY_TYPES = {
    "dm_mode": str, "dm_allowlist": list, "dm_contact_replies": dict,
    "group_mode": str, "group_allowlist": list,
    "require_mention": (bool, dict), "exclude_chats": list, "instructions": str,
    "history_limit": int, "handoff_seconds": int, "image_enabled": bool,
    "voice_enabled": bool, "stt_command": list, "reply_mode": str,
}


def phone_number(value):
    if not isinstance(value, str):
        return ""
    number = value.strip().removeprefix("+").removesuffix("@s.whatsapp.net")
    return number if PHONE.fullmatch(number) else ""


def account_id(value):
    if not isinstance(value, str) or not ACCOUNT.fullmatch(value):
        raise ValueError("Use a lowercase account label containing letters, digits, hyphens, or underscores.")
    return value


def account_name(value):
    if not isinstance(value, str) or not value.strip() or value.strip() == "*":
        raise ValueError("Enter a WhatsApp account name.")
    if any(ord(character) < 32 or 127 <= ord(character) < 160 for character in value):
        raise ValueError("Use an account name without control characters.")
    return value.strip()


def linked_data_root(root):
    return root.is_symlink() or root.parent.is_symlink()


def control_configured(root):
    return not linked_data_root(root) and ((root / "setup.json").is_file() or (root / "accounts.json").is_file())


def effective_default_account(accounts, configured):
    if isinstance(configured, str) and configured in accounts:
        return configured
    if len(accounts) == 1:
        return next(iter(accounts))
    return None


def private_dir(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid():
        raise ValueError("Plugin storage must be a directory owned by this user.")
    root.chmod(0o700)
    return root


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def write_json(path, data):
    import tempfile

    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".write-")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def pause_duration(args, key="seconds", hold="until_resumed"):
    if args.get(hold) is True and key not in args:
        return "until_resumed"
    seconds = args.get(key)
    if type(seconds) is not int or seconds < 1 or args.get(hold):
        raise ValueError(f"Specify a positive {key} duration or {hold}.")
    return seconds


def handoff_patch(args):
    rule = {}
    if args.keys() & {"seconds", "until_resumed"}:
        rule["seconds"] = pause_duration(args)
    if args.keys() & {"manual_pause_seconds", "manual_until_resumed"}:
        rule["manual_pause_seconds"] = pause_duration(args, "manual_pause_seconds", "manual_until_resumed")
    if "notify_owner" in args:
        if type(args["notify_owner"]) is not bool:
            raise ValueError("Use true or false for notify_owner.")
        rule["notify_owner"] = args["notify_owner"]
    if not rule:
        raise ValueError("Select the DM handoff or manual pause settings.")
    return rule


def flow_patch(args):
    rule = {key: args[key] for key in (FLOW_TIMINGS | FLOW_FLAGS) & args.keys()}
    for key, value in rule.items():
        if key in FLOW_TIMINGS and (type(value) is not int or value < 0 or value > 60000):
            raise ValueError(f"Use 0 to 60000 milliseconds for {key}.")
        if key in FLOW_FLAGS and type(value) is not bool:
            raise ValueError(f"Use true or false for {key}.")
    if not rule:
        raise ValueError("Select the reply flow settings.")
    return rule


def policy_patch(patch, *, local=False):
    if not isinstance(patch, dict):
        raise ValueError("Chatbot settings must be a JSON object.")
    for key, value in patch.items():
        if key not in POLICY_TYPES or not isinstance(value, POLICY_TYPES[key]):
            raise ValueError(f"Invalid setting: {key}")
        if key in {"dm_mode", "group_mode"} and value not in {"off", "allowlist", "all"}:
            raise ValueError(f"{key} must be off, allowlist, or all.")
        if key == "reply_mode" and value != "text":
            raise ValueError("Automatic WhatsApp replies use text.")
        if key in {"history_limit", "handoff_seconds"} and (type(value) is not int or value < 0):
            raise ValueError(f"{key} must be a nonnegative integer.")
        if key in {"dm_allowlist", "group_allowlist", "exclude_chats"}:
            if not all(isinstance(entry, str) and (phone_number(entry) or JID.fullmatch(entry)) for entry in value):
                raise ValueError(f"{key} must contain WhatsApp phone numbers or chat IDs.")
        if key == "dm_contact_replies":
            if not all(isinstance(chat, str) and type(flag) is bool
                       and (phone_number(chat) or (JID.fullmatch(chat) and not chat.endswith("@g.us")))
                       for chat, flag in value.items()):
                raise ValueError("dm_contact_replies must map WhatsApp DM IDs or phone numbers to booleans.")
        if key == "require_mention" and isinstance(value, dict):
            if not all(JID.fullmatch(chat) and chat.endswith("@g.us") and type(flag) is bool for chat, flag in value.items()):
                raise ValueError("require_mention mapping must be group IDs to booleans.")
        if key == "stt_command":
            if not local:
                raise ValueError("Audio commands are configured locally through the plugin CLI.")
            if not all(isinstance(arg, str) and arg for arg in value):
                raise ValueError(f"{key} must be a list of command arguments.")
    return patch
