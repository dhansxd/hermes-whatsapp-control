"""Read the receiving profile's native WhatsApp policy without starting a gateway."""

import json
import os
from pathlib import Path

from .chatbot import _identities, _jid
from .settings import read_json


def _profile_env(home):
    try:
        from hermes_constants import get_hermes_home
        from gateway.platforms._shared import get_scoped_secret
    except ImportError:
        current = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
        return os.getenv if current.resolve() == home.resolve() else None
    return get_scoped_secret if get_hermes_home().resolve() == home.resolve() else None


def _directory(home, name):
    try:
        from hermes_constants import get_hermes_dir
        return get_hermes_dir("platforms/" + name, name, home=home)
    except ImportError:
        pass
    legacy = home / name
    return legacy if legacy.is_dir() and any(legacy.iterdir()) else home / "platforms" / name


def _entries(raw):
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip().startswith("[") else raw.split(",")
        except ValueError:
            raw = raw.split(",")
    if isinstance(raw, int):
        raw = [raw]
    return _identities(str(value).strip() for value in raw or () if str(value).strip())


def _enabled(value):
    return str(value).strip().lower() in {"true", "1", "yes"}


def _platform(home):
    # Outside a live adapter, read the profile without loading or mutating the gateway.
    legacy = read_json(home / "gateway.json").get("platforms", {}).get("whatsapp") or {}
    settings = {**legacy, **(legacy.get("extra") or {})}
    path = home / "config.yaml"
    if not path.is_file():
        return settings
    try:
        from hermes_yaml import safe_load
        cfg = safe_load(path.read_text(encoding="utf-8-sig")) or {}
    except (OSError, ImportError, ValueError):
        return settings
    gateway = cfg.get("gateway") or {}
    for block in ((gateway.get("platforms") or {}).get("whatsapp"),
                  (cfg.get("platforms") or {}).get("whatsapp"),
                  gateway.get("whatsapp"), cfg.get("whatsapp")):
        if isinstance(block, dict):
            settings.update(block)
            settings.update(block.get("extra") or {})
    return settings


def _mapped(session, jid):
    number, _, domain = jid.partition("@")
    if not number.isascii() or not number.isdigit():
        return ""
    reverse = domain == "lid"
    suffix = "_reverse" if reverse else ""
    raw = read_json(session / f"lid-mapping-{number}{suffix}.json")
    if not raw:
        return ""
    value = str(raw).partition("@")[0].partition(":")[0]
    return _jid(value + ("@s.whatsapp.net" if reverse else "@lid"))


class NativeWhatsApp:
    def __init__(self, home, adapter_config=None):
        self.adapter_config = adapter_config
        self.home = home
        self.version = None
        self.options = {}

    def _settings(self):
        if self.adapter_config and (config := self.adapter_config()) is not None:
            # Hermes can update native permissions in memory before persisting them.
            return {**config.extra, "enabled": config.enabled}
        version = []
        for path in (self.home / "gateway.json", self.home / "config.yaml"):
            try:
                info = path.stat()
                version.append((info.st_ino, info.st_mtime_ns, info.st_size))
            except FileNotFoundError:
                version.append(None)
        if version != self.version:
            self.options = _platform(self.home)
            self.version = version
        return self.options

    def _receiver(self, own):
        if not own:
            return
        env = _profile_env(self.home)
        if not env or env("WHATSAPP_MODE", "self-chat") == "self-chat":
            return
        options = self._settings()
        flag = str(env("WHATSAPP_ENABLED", "")).strip().lower()
        if flag in {"false", "0", "no"} or not _enabled(options.get("enabled", flag)):
            return
        session = (Path(options["session_path"]).expanduser() if options.get("session_path")
                   else _directory(self.home, "whatsapp/session"))
        me = read_json(session / "creds.json").get("me") or {}
        native = _identities(me.get(key) for key in ("id", "lid", "phoneNumber"))
        phones = {jid for jid in native if jid.endswith("@s.whatsapp.net")}
        if phones and any(jid.endswith("@s.whatsapp.net") for jid in own):
            native = phones
        if native & own:
            return env, options, session

    def phone(self, own, lid):
        receiver = self._receiver(own)
        return _mapped(receiver[2], lid) if receiver else ""

    def warning(self, own):
        receiver = self._receiver(own)
        if not receiver:
            return
        env, options, _ = receiver
        mode = str(env("WHATSAPP_DM_POLICY") or options.get("dm_policy") or "pairing").strip().lower()
        if mode == "pairing" and options.get("unauthorized_dm_behavior", "pair") == "pair":
            return "Native Hermes may offer pairing to unknown senders alongside customer replies."
        if mode == "open" and any(_enabled(env(k)) for k in ("WHATSAPP_ALLOW_ALL_USERS","GATEWAY_ALLOW_ALL_USERS")):
            return "Native Hermes is configured for open DMs. Authorized conversations stay with Hermes."

    def handles(self, own, chat, sender):
        receiver = self._receiver(own)
        if not receiver:
            return False
        env, options, session = receiver
        group = chat.endswith("@g.us")
        scope = "group" if group else "dm"
        mode = str(env(f"WHATSAPP_{scope.upper()}_POLICY") or options.get(scope + "_policy") or "pairing").strip().lower()
        if mode == "disabled" or group and mode == "pairing":
            return False

        # Resolve in the matching session only, never the default profile's LID store.
        peers = set(sender)
        # A current sender/alternate pair wins over a bridge mapping that has not caught up.
        if not any(jid.endswith("@lid") for jid in sender) or not any(jid.endswith("@s.whatsapp.net") for jid in sender):
            peers.update(mapped for jid in sender if (mapped := _mapped(session, jid)))
        # The native bridge strips WhatsApp domains before matching a bare number or LID.
        peers.update(_jid(jid.split("@")[0]) for jid in tuple(peers) if jid.endswith("@lid"))
        platform = _entries(env("WHATSAPP_ALLOWED_USERS"))
        direct = _entries(options.get("allow_from", options.get("allowFrom", platform)))
        groups = _entries(options.get("group_allow_from", options.get("groupAllowFrom",
                          env("WHATSAPP_GROUP_ALLOW_FROM") or env("WHATSAPP_GROUP_ALLOWED_USERS"))))
        everyone = _enabled(env("WHATSAPP_ALLOW_ALL_USERS"))
        global_open = _enabled(env("GATEWAY_ALLOW_ALL_USERS"))
        # Native adapter intake. Control only considers group messages mentioning this receiver.
        if mode == "allowlist":
            allowed = groups if group else direct
            if "*" not in allowed and not (allowed & ({chat} if group else peers)):
                return False
        elif mode == "open":
            if not group and (not (everyone or global_open) or not ("*" in direct or direct & peers)):
                return False
        elif mode != "pairing":
            return False

        # Gateway principal authorization is a second, independent decision.
        if everyone or group and {chat, "*"} & _entries(options.get("group_allowed_chats")):
            return True
        approved = read_json(_directory(self.home, "pairing") / "whatsapp-approved.json")
        if peers & _entries(approved) or any(jid.partition("@")[0] in approved for jid in peers):
            return True
        grants = platform | _entries(env("GATEWAY_ALLOWED_USERS"))
        if grants:
            return "*" in grants or bool(peers & grants)
        return mode == "allowlist" or global_open or bool(peers & (groups if group else direct))
