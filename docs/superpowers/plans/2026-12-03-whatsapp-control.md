# WhatsApp Control Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development or superpowers:executing-plans when implementation starts. Check off steps as their verification passes.

**Goal** Continue the existing Control plugin so its owner can manage WhatsApp and enable text-only guest replies, with a manual-reply handoff and a clean Hermes install.

**Architecture** Keep the verified owner tool, the Control worker, the separate Baileys session per linked account, and the existing chat policy and pause store. Keep the stock Hermes gateway on its documented owner-only settings. WhatsApp Calling has its own plugin and release.

**Tech stack** Hermes plugin API, Python, SQLite, Node.js, Baileys.

**Product rules** [README project direction](../../../README.md#project-direction).

## Baseline and references

| Reference | What was verified and what to reuse |
| --- | --- |
| [Control baseline `4ebdd0f`](https://github.com/dhansxd/hermes-whatsapp-control/tree/4ebdd0ff5754ef9fabc9f2a76b233dc3797ad603) | [Offline CI passed](https://github.com/dhansxd/hermes-whatsapp-control/actions/runs/43614424634). A macOS arm64 probe on Python 3.9.6 reproduced the gap. A live-shaped manual DM event produced no pause, and a fresh eligible DM still received a simulated reply. Existing semantic handoff and explicit pause tests passed in the same harness. Reuse the pause store and its guard for replies being generated. |
| [Previous contact chatbot `eb34d5a`](https://github.com/dhansxd/hermes-whatsapp-contact-chatbot/blob/eb34d5ae8a227426545023776d384ce02a61c33b/__init__.py#L591-L602) | Reuse the distinction between a genuine outgoing owner message and the plugin's outbound echo. Four focused Python checks and eight Node checks passed locally on macOS arm64, Python 3.9.6 and Node 22.23.5 with synthetic events. The old path covered one-to-one chats. |
| [GOWA `v9.9.0` quoted send](https://github.com/aldinokemal/go-whatsapp-web-multidevice/blob/v9.9.0/src/ui/mcp/send.go#L47-L68) and [Beeper policy](https://hermes-agent.nousresearch.com/marketplace/beeper-platform) | Use GOWA as a reference for retaining the original message identity on quoted replies. Use Beeper as a reference for explicit per-chat activation. Keep the current transport and policy. |
| [Hermes plugin management](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins#managing-plugins) and [WhatsApp access control](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/whatsapp#security) | Use supported install, enable, disable, update, and remove, and the native allowlist and silent DM policy. |
| [Combined project's device notes](https://github.com/dhansxd/wa-control-live/blob/a0f96ec502325707d334b7deaba84425d48be99a/STATUS.md#L218-L225) | Contacts, groups, and cached DM reads were verified on two linked accounts. Writes, forwarding, Status, and group changes in that report used synthetic tests. Keep device delivery and recipient visibility as separate verification. |

## Constraints

- Leave Hermes core byte-for-byte at its upstream release. Keep the owner-facing gateway, the QR-linked Control account, and Calling independently operable. When the same number hosts the gateway and Control, only Control may auto-reply to other contacts.
- Keep one normal install and one guided setup flow in the existing Hermes profile. Scan one QR per account selected for Control. An existing valid session reconnects after enable or an ordinary restart.
- Keep manual operations tied to the verified owner's current request. Keep guest requests scoped to that chat and the account's text chatbot instructions.
- Use the existing account settings and tests. Preserve recipient resolution, account isolation, group permissions, receipts, deduplication, and existing pairing data.

## 1. Pin owner and chatbot routing

**Inspect** `__init__.py`, `owner_request.py`, `settings.py`, `chatbot.py`, and `examples/chatbot-policy.json`. Verify with `checks/test_owner.py` and `checks/test_chatbot.py`.

- [ ] Run the owner and chatbot scenarios on the baseline. Record the existing behavior of owner DM, a guest DM when off, contacts A and B in allowlist mode, and all mode with one contact excluded. Test selected groups and mention rules separately.
- [ ] Make the requested per-contact enable/disable work from a verified owner request. Reuse the existing DM allowlist, excludes, and modes where they cover it. In all mode, a disabled contact stays silent. A disabled contact or group remains available for a manual owner action.
- [ ] Make automatic guest replies text only. Verify the guest path has no owner tools, owner memory, or call path. The owner can still explicitly send files or publish Status. Verify the native gateway sends neither a reply nor a pairing code to other DMs, in both the separate-account and shared-number setups.

## 2. Pause on a manual WhatsApp DM reply

**Inspect** `bridge.mjs`, `service.py`, and `chatbot.py`. Extend `checks/test_bridge.mjs` and `checks/test_chatbot.py`.

- [ ] Add a synthetic live manual-reply scenario that expects a 1,800-second pause for the matching account and DM. Confirm it reproduces the gap on `4ebdd0f`. Run the equivalent owner/echo cases on the known-working `eb34d5a` reference.
- [ ] Use a live outbound event from the linked account as the trigger. Check the existing durable outgoing IDs in the bridge and the chatbot’s sent IDs before accepting it as manual. Ignore history replay, duplicate events, and the owner command conversation. Verify the event from real linked clients before changing how the bridge distinguishes live and history events. Reuse Control's account and canonical phone/LID chat key, persisted pause, and final send guard. Start with a 30-minute window, the behavior demonstrated by the reference, and reset it from each new manual reply. Keep this timer independent of the existing sender-requested handoff setting.
- [ ] Confirm a pending AI reply cannot send after the pause begins. Verify other chats and accounts keep their own policy, the pause survives restart, and only a new eligible message after expiry can trigger a reply. Keep the existing sender-requested handoff and explicit pause, extend, and resume working. Verify that expiry or early resume does not enable an excluded contact, and that resuming early does not release old queued messages. Retain explicit group pauses. The manual trigger initially covers DMs, matching the verified old behavior.

## 3. Preserve Control and add quoted text replies

**Inspect** `__init__.py`, `owner_request.py`, `service.py`, `operations.py`, and `bridge.mjs`. Verify with `checks/test_owner.py`, `checks/test_operations.py`, and `checks/test_bridge.mjs`.

- [ ] Verify baseline contact and chat lookup, explicit text and media sends, forwarding, Status, group replies, and group administration on the same scenarios used for the candidate.
- [ ] Add quoted text replies from an explicit owner request in a DM or group. Resolve the original message within the selected sending account and destination chat. Confirm a wrong-account, wrong-chat, or unavailable original produces a clear result before sending. Bind the quote target to the prepared operation. Verify that a retry cannot redirect the quote or duplicate an accepted send.
- [ ] On controlled test devices, verify the quote appears on the recipient, Status is visible to the selected audience, and group changes obey WhatsApp admin permissions. Distinguish server acceptance from recipient visibility in the recorded results.

## 4. Simplify setup and verify the plugin lifecycle

**Inspect** `plugin.yaml`, `cli.py`, `runtime.py`, `service.py`, and `__init__.py`. Verify with `checks/test_lifecycle.py`. Update `README.md` and `after-install.md` with the verified flow.

- [ ] Exercise the current install, setup, pair, and serve sequence on the baseline. Identify the documented lifecycle host for one Control worker per Hermes profile. Verify that it starts only once, shuts down reliably, and supports the first QR during setup without an already running Control worker. Start by testing Hermes’ documented platform adapter lifecycle on the supported versions. Reuse the worker lock and state paths. Verify shutdown leaves Hermes in charge of its process signals and cancels the Control bridge and pending work.
- [ ] Verify that a fresh GitHub install followed by the guided setup and QR scan is sufficient. Daily use and ordinary gateway restarts must work without a separate terminal running `serve` or a local script outside the plugin.
- [ ] Verify standard Hermes enable, disable, update, and remove behavior on a linked test account. Follow the host’s restart guidance. Test the documented pinned reinstall and the native update for unpinned installs. Disable stops Control replies, re-enable reconnects the valid session, and update preserves it. Removal stops Control, and explicit unlink or purge follows Hermes' documented durable-state behavior. Verify another account and the stock owner DM still work during these operations.

## Verification record

Run the repository's offline CI checks, including `npm run check`, `node --test checks/test_bridge.mjs`, and `python -m unittest discover -s checks -v`. Use the workflow's pinned Hermes API manifest for `checks/check_hermes_api.py`.

For each behavior change, record the baseline and candidate SHA, scenario, expected and observed results, Hermes/Python/Node versions, OS, and whether the test used synthetic events or linked test devices. Use the intended Hermes profile for normal use and isolate clean-install smoke tests from live accounts. For bug fixes, record the failing scenario on the affected commit and passing result on the candidate. For preserved behavior, repeat the same scenario on the known-working commit and candidate. Release notes can claim only the workflows that were verified.
