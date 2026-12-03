"""Local setup, pairing, and removal commands."""

import asyncio
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .runtime import ServiceStopped, active_install, request_worker, runtime_path, socket_dir
from .settings import JID, account_id, effective_default_account, phone_number, private_dir, read_json, write_json


def add_arguments(parser):
    commands = parser.add_subparsers(
        dest="action", required=True,
        metavar="{setup,serve,pair,repair,unlink,status,stop,configure,cleanup}",
    )
    setup = commands.add_parser("setup", help="Prepare the service and authorize a WhatsApp owner DM")
    setup.add_argument("--owner", required=True, help="Owner's WhatsApp number with country code")
    setup.add_argument("--owner-chat", help="Optional exact owner DM ID")
    setup.add_argument("--command-account", help="Optional number that receives the owner's commands")
    setup.add_argument("--account", help="Pair this account after saving owner settings")
    commands.add_parser("serve", help="Start the service in this terminal")
    pair = commands.add_parser("pair", help="Pair one WhatsApp account using a local QR")
    pair.add_argument("account")
    repair = commands.add_parser("repair", help="Refresh an unavailable pairing for the same account")
    repair.add_argument("account")
    unlink = commands.add_parser("unlink", help="Remove one linked account from this plugin")
    unlink.add_argument("account")
    commands.add_parser("status", help="Show the service and account connection status")
    commands.add_parser("stop", help="Stop the service and keep pairing")
    configure = commands.add_parser("configure", help="Update one account's chatbot policy")
    configure.add_argument("account")
    configure.add_argument("policy", help="JSON object or @path to a local JSON file")
    cleanup = commands.add_parser("cleanup", help="Stop the service before removing the plugin")
    cleanup.add_argument("--purge", action="store_true", help="Remove local plugin data and request remote unlink")


def prepare(entry):
    source = Path(entry).parent
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Install Node.js 22.13+ and npm before setup.")
    probe = subprocess.run(
        [node, "--input-type=module", "--eval", "import('node:sqlite'); await import('baileys'); await import('qrcode-terminal');"],
        cwd=source, capture_output=True, timeout=15, check=False,
    )
    if probe.returncode:
        raise RuntimeError("Node dependencies are unavailable. Reinstall through Hermes and accept the plugin dependency prompt.")


def show(result):
    if result is not None:
        print(json.dumps(result, indent=2, ensure_ascii=False))


def invoke(root, action, args=None, event=None):
    return asyncio.run(request_worker(root, action, args, event))


async def pair_in_terminal(ctx, entry, root, action, account):
    from .service import WorkerBusy, start_worker

    args = {"account": account}

    def show_qr(event):
        print(event["terminal"], flush=True)

    try:
        return await request_worker(root, action, args, show_qr)
    except ServiceStopped:
        pass
    prepare(entry)
    info = Path(entry).stat()
    generation = (info.st_dev, info.st_ino)
    try:
        _, shutdown = await start_worker(root, ctx.llm, lambda: active_install(entry, ctx.plugin_id, generation),
                                        reconnect=False)
    except WorkerBusy:
        return await request_worker(root, action, args, show_qr)
    try:
        return await request_worker(root, action, args, show_qr)
    finally:
        await shutdown()


def pairing_label(account):
    if not sys.stdout.isatty():
        raise RuntimeError("Pairing requires a local interactive terminal for the QR.")
    return account_id(account)


def cleanup(root, purge):
    directory = socket_dir(root)
    path = directory / "rpc"
    results = []
    if path.exists():
        try:
            results = invoke(root, "purge" if purge else "stop")
        except ServiceStopped:
            pass
    if not purge:
        show({"stopping": True, "data_retained": root.exists()})
        return
    lock_path = private_dir(directory) / "lock"
    with lock_path.open("a", encoding="utf-8") as lock:
        deadline = time.monotonic() + 12
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as error:
                if time.monotonic() >= deadline:
                    raise RuntimeError("The worker has not exited. Stop it before purging.") from error
                time.sleep(0.1)
        if not lock_path.exists() or not os.path.samestat(os.fstat(lock.fileno()), lock_path.stat()):
            raise RuntimeError("The worker lock changed during cleanup. Retry purging.")
        if root.is_symlink() or (root.exists() and root.stat().st_uid != os.getuid()):
            raise ValueError("Plugin data directory ownership could not be verified.")
        if root.exists():
            if not results:
                results = [{"account": account, "local_removed": True, "remote_unlinked": False}
                           for account in sorted(read_json(root / "accounts.json"))]
            shutil.rmtree(root)
        path.unlink(missing_ok=True)
        lock_path.unlink()
        try:
            directory.rmdir()
        except OSError:
            pass
    show({"local_data_removed": True, "accounts": results,
          "note": "Confirm devices with remote_unlinked=false in WhatsApp Linked Devices."})


def run(ctx, entry, args):
    from hermes_constants import get_hermes_home

    root = runtime_path(get_hermes_home())
    try:
        if args.action == "setup":
            account = pairing_label(args.account) if args.account is not None else None
            prepare(entry)
            owner = phone_number(args.owner)
            command_account = phone_number(args.command_account)
            if not owner or (args.command_account and not command_account):
                raise ValueError("Enter each WhatsApp number in international format.")
            if args.owner_chat and (not JID.fullmatch(args.owner_chat) or args.owner_chat.endswith("@g.us")):
                raise ValueError("Owner chat must be a WhatsApp DM ID.")
            private_dir(root)
            setup_file = root / "setup.json"
            write_json(setup_file, {
                **read_json(setup_file), "owner": owner, "owner_chat": args.owner_chat, "command_account": command_account,
            })
            if account:
                pairing = asyncio.run(pair_in_terminal(ctx, entry, root, "pair", account))
                show({"ready": True, "pairing": pairing, "next": "Start or restart the Hermes gateway."})
            else:
                show({"ready": True, "next": "hermes whatsapp-control pair ACCOUNT"})
        elif args.action == "serve":
            from .service import run_service

            prepare(entry)
            if not read_json(root / "setup.json").get("owner"):
                raise RuntimeError("Run hermes whatsapp-control setup first.")
            private_dir(root)
            st = Path(entry).stat()
            generation = (st.st_dev, st.st_ino)

            run_service(root, ctx.llm, lambda: active_install(entry, ctx.plugin_id, generation))
        elif args.action in {"pair", "repair"}:
            account = pairing_label(args.account)
            show(asyncio.run(pair_in_terminal(ctx, entry, root, args.action, account)))
        elif args.action == "unlink":
            show(invoke(root, "unlink", {"account": account_id(args.account)}))
        elif args.action == "configure":
            raw = args.policy
            if raw.startswith("@"):
                raw = Path(raw[1:]).read_text(encoding="utf-8")
            show(invoke(root, "configure", {"accounts": [account_id(args.account)], "policy": json.loads(raw)}))
        elif args.action == "cleanup":
            cleanup(root, args.purge)
        elif args.action == "status":
            try:
                status = invoke(root, "status")
            except ServiceStopped:
                accounts = read_json(root / "accounts.json")
                default = read_json(root / "setup.json").get("default_account")
                status = {"running": False, "default_account": effective_default_account(accounts, default),
                          "accounts": {account: {"status": "offline"} for account in accounts}}
            show(status)
        else:
            show(invoke(root, args.action))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"WhatsApp Control: {error}", file=sys.stderr)
        raise SystemExit(1) from error
