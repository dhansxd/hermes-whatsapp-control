# WhatsApp Control Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development or superpowers:executing-plans when implementation starts. Check off steps as their verification passes.

**Goal** Continue the existing Control plugin so its owner can manage WhatsApp and enable guest replies and optional sales workflows, with a manual-reply handoff and a clean Hermes install.

**Architecture** Control runs its own Baileys companion for each QR-linked account. The worker can run standalone or under Hermes's `whatsapp_control` adapter. The optional verified-owner tool reads the host's authenticated DM context. Control owns its account policies, sessions and pause store. The stock WhatsApp gateway owns its configuration and credentials. WhatsApp Calling has its own plugin and release.

**Tech stack** Hermes plugin API, Python, SQLite, Node.js, Baileys.

**Product rules** [README project direction](../../../README.md#project-direction).

## Product planning

[PRD — Persona chatbot per kontak dan grup](2026-12-18-chatbot-persona-prd.md) covers manual instructions for individual chats, mixed selections, all DMs, all groups, and the whole account.

[PRD — DM harian, layanan pelanggan, dan iklan grup](2026-12-18-whatsapp-control-wacrew-prd.md) collects eight topics. See the [delivery checklist](2026-12-18-control-delivery.md) and [owner guide](../../layanan-pelanggan.md) for implementation decisions. The scope stays within Control. No WACrew code or dependencies were imported.

[PRD — Penjualan otomatis di WhatsApp Control](2026-12-19-whatsapp-control-sales-prd.md) records the follow-up audit. The [six-stage implementation and regression report](2026-12-19-sales-delivery.md) covers account targeting, shared catalogues, supplier checks, payment verification and order delivery. See the [owner guide](../../penjualan.md) for provider requirements and simulation boundaries.

## Control delivery

18–19 December 2026 WIB on macOS 27.2.1 arm64, Python 3.12.15 and 3.14.9, SQLite 3.53.1 (3.12), Node 22.23.5, Baileys 7.0.0-rc14, Hermes 1.0.6 at `bfc3c81caa`. The installed baseline `5c60cc1` differs from the starting revision `22adb6b` only in documentation. Fresh Git archives used the lockfile with `npm ci`. Python tests used `python -m unittest discover -s checks -v` on each interpreter, with `-k` for focused cases. The bridge ran `npm run check` and `node --test checks/test_bridge.mjs`.

| Stage | Evidence before implementation or fix | Candidate and verified behavior |
| --- | --- | --- |
| 1 · Persona | `22adb6b` passed 155 Python cases per interpreter and 20 Node cases | All prior test names remained in the candidate, including eight scopes, copy, history, alias, account boundaries and owner access. |
| 2 · Handoff | Seven new handoff scenarios failed against the previous Python tree `b523425`. The first candidate also allowed two closings after an identity switch. | `728bb98` passed the seven new cases and all 162 Python checks. `ce31459` and `78a4728` corrected directory conflicts, delayed prices and pauses during delivery. |
| 3 · Reply flow | The 15 new flow scenarios failed on `c976df6`. Earlier bridge keys and owner reaction/edit actions were unavailable. | `52055c0`, `c517c3a`, `0932b4c` and `a45a518` added scoped text/image/voice batching, presence, silence, interruptions and owner actions. The clean archive at `a45a518` passed 189 Python and 22 Node cases. |
| 4 · Writing | `c517c3a` lacked analysis. On `0932b4c` forwarded texts and samples from a reassigned LID contaminated the result. | `e9aa799` and `c976df6` added selected manual samples and owner-edited style. `e2b8c0d` retained the source phone, kept long text intact and excluded forwarded or edited content. |
| 5 · Inbox | `ce31459` had no inbox. `e25b3be` failed the new owner-to-worker cases. | `74cfffd` and `5718edb` preserved the first unanswered time, partial price/photo/COD topics, source IDs, private labels, transcripts and draft context. |
| 6 · Catalogue | `74cfffd` lacked product data. On `f3081dc` a buyer asking about another item lost the prior agreement. | `e25b3be`, `5718edb` and `a546e4c` scoped prices and agreements to product, account and buyer. The `5718edb` archive passed 195 Python and 22 Node cases before the review fixes. |
| 7 · Ads | `5718edb` required explicit text and lacked saved audiences. Two new ad tests failed. | `f3081dc` traced two group quotes across restart, deduplicated known aliases, counted attributed sales and cancelled queued ads for sold stock. |
| 8 · Follow-up | Five new cases and the sync event assertion failed on `8f362ff`. `690c875` failed the offline-media, group and changed-buyer checks. | `690c875`, `6cd88ab` and `161a56d` passed local reminders, conditional DM sends, offline activity, reports across restart, owner change and temporary scheduling. `2cb82d3` also identifies newly answered customers. |

Review reproduced eight failures on `f3081dc`, three more on `a546e4c` and four on `6cd88ab`. The fixes in `a546e4c`, `8f362ff` and `161a56d` covered same-second message ordering, duplicate replay, presence while a message was queued, owner exclusion, stale aliases, changes during generation, audience expansion, and activity between prepare and execute. A fresh `161a56d` archive passed 220 Python tests on each interpreter and 22 Node tests. Comparing names against `22adb6b` showed zero missing cases.

Tests use synthetic peers, media, provider responses and WhatsApp receipts. The guest model can still choose a different style or misunderstand a request. Topic and sales cues are estimates. The worker uses available transcripts and messages, with explicit owner corrections. A simulated server acknowledgement establishes neither actual delivery nor visibility on a phone.

### Installed Control candidate

On 19 December 2026 WIB the scoped review reproduced four identity failures in `161a56d`. Commit `f2bb8e9` kept unresolved group participants separate from previous DM owners, used the verified recipient for outbound tracking and excluded linked accounts from buyer records. The synthetic middleware test from `57518a6` failed on `22adb6b` at the missing handoff action and passed through the registered owner tool, middleware and worker on the candidate. The report now distinguishes requests for a human from manual pauses. The first reporting implementation in `081bce1` revived expired requests during alias merge. The final test covers both merge directions and retains an active manual pause. The upgrade fixture still constructs the original four-column pause table.

| Check | Result |
| --- | --- |
| [Pinned GitHub build](https://github.com/dhansxd/hermes-whatsapp-control/commit/5a80cefcc266358711728f7d4ec3cd7f88900cb8) | Fresh archive passed 228 Python tests on each interpreter and 22 Node tests. All 155 original Python names and all 20 original Node names were present. The bridge syntax check and pinned Hermes API import check passed. |
| [GitHub Actions on Linux](https://github.com/dhansxd/hermes-whatsapp-control/actions/runs/50348743355) | Passed repository scan, API imports, dependency installation, Node syntax and both automated suites. |
| Native installation | Used Hermes on the existing default profile. Disabled Control and installed the exact GitHub revision interactively with `--force --enable` and the installer's Node dependency prompt. Checked the installed Git revision, clean tree, Baileys version, Hermes plugin validation and all 228 synthetic Python cases on 3.14.9 in the installed directory. |
| Actual connection | With no work in flight, restarted the gateway normally. The gateway reached running and both WhatsApp adapters reached connected. Control status confirmed its linked default account was connected. No QR or new setup was needed. |
| Unchanged state | SHA-256 comparisons of account settings, Control setup and the Hermes configuration matched before and after. The Hermes checkout remained clean at `bfc3c81caa`. No new automation was enabled. No real customer messages, group posts, Status, reminders or reports were sent for testing. |

The installed code is pinned to the build above. The following documentation commit records the installation. Use the existing DM for owner instructions. A real phone delivery, provider response and unattended daily cycle remain outside the synthetic verification.

## Manual chatbot personas

The 18 December 2026 audit found a single account-wide `instructions` field. The guest model also received a directive to follow the sender's language. The first feature now uses the account's existing instructions, then the DM or group rule, then the chat rule. The model is asked to prefer the later instruction on conflicts and use the sender's language only when the owner has no language preference. The owner can also specify a standalone persona. The other seven topics remain proposals.

- [x] Keep owner actions in the existing authenticated tool. Apply the selected settings without a second LLM or an extra owner turn. Preserve the sole-account default, pairing, access rules, schedules, mention requirements, manual pauses and guest model routing.
- [x] Inspect the prompt captured by the model fixture for DMs, groups, mixed targets, new conversations, separate accounts and image fallback. Compare the effective prompt with the owner tool's result. Cover edits, additions, snapshot copies, selective removal, restart and loading older settings.
- [x] Reproduce changes to phone and LID mappings. Bind an initially LID-only persona to its first verified phone. Use the same contact information for owner inspection and incoming DMs that lack a second identifier.

**Comparison on macOS arm64.** The installed [`0543bae`](https://github.com/dhansxd/hermes-whatsapp-control/commit/0543bae8b1bf2c3893f773388bf5b6f652f64dcf) and the planning head `3336918` differ only in documentation. The installed revision passed 145 Python tests on each of Python 3.12.15 and 3.14.9 and 20 Node tests on Node 22.23.5. All ten new persona cases exposed missing behavior on that revision. Three identity cases failed on the first implementation `2cd85c1`, including a stale persona on a reassigned LID.

The archive of [`6fb580b`](https://github.com/dhansxd/hermes-whatsapp-control/commit/6fb580bf836f8f76fa0a6bcea49b467a4944637a) passed 155 Python tests on each interpreter, all 20 Node tests, the bridge syntax check, the pinned Hermes API import check and Hermes 1.0.6 plugin validation. Comparing test names confirmed that all previous cases ran. To reproduce, run `python -m unittest discover -s checks -v`, `npm ci`, `npm run check` and `node --test checks/test_bridge.mjs` in each archive. For the feature comparison, copy the candidate's `checks/test_contact_access.py` and `checks/test_chatbot.py` into a disposable baseline archive and run `python -m unittest discover -s checks -k persona -v`.

These checks use synthetic owners, guest messages, directories and model responses. They verify what the plugin passes to the provider. Style compliance by a particular model and delivery to real contacts remain untested.

**Installed verification.** [GitHub Actions](https://github.com/dhansxd/hermes-whatsapp-control/actions/runs/50340064857) passed on [`5c60cc1`](https://github.com/dhansxd/hermes-whatsapp-control/commit/5c60cc164017a7c1771634ed1dcf98091cebca02), which adds documentation to `6fb580b`. On Hermes 1.0.6 (`bfc3c81caa`), replacing the enabled plugin with `--force --yes-deps` left the Node packages missing. The native disable and interactive pinned install with `--enable` restored the packages. Plugin validation and all ten synthetic persona tests passed in the installed tree. Both WhatsApp adapters reconnected after a gateway restart. Checksums of the Hermes configuration, Control setup and account settings were unchanged.

## Recovery of a linked device

On 4 December 2026 at 20.44 WIB, the owner tool reported the account offline while the worker was running. An ordinary Hermes gateway restart reconnected the same stored device without a QR. The original disconnect code was unavailable in `fdcd6b1`. Fixtures reproduced permanent disconnection after a socket creation error, generic Baileys code 500, and a startup deadline. The candidate retries from the saved session in the existing bridge loop, reports the connection code, and preserves the stop on explicit logout. A server QR challenge reports pairing required without starting a pairing flow.

On macOS arm64 with Hermes Python 3.14.9 and Node 22.23.5, baseline `fdcd6b1` passed its existing 135 Python and 12 Node checks. The added recovery and status fixtures reproduced the reported gaps with simulated network events. The candidate passes 136 Python and 18 Node checks, plus Hermes plugin validation.

### Recovery follow-up

The owner chose to keep the plugin's Baileys bridge. On `9659533`, a stalled version lookup blocked an ordinary reconnect even after a successful connection. The scheduled-send fixture also showed that an account marked reconnecting could lose a due send by recording it as dispatched and unavailable. Keep two changes within the existing bridge and schedule ledger.

- [x] Reuse the working version for the account. Test a stalled lookup on reconnect and a server rejection that requires a refresh before the next successful connection.
- [x] Keep due jobs queued during temporary disconnects. Test device recovery, the offline-before-send race, recovery across restart with multiple accounts, terminal logout, and receipt reconciliation without replay.
- [x] Verify both suites against the archived baseline and candidate.

On macOS arm64 with Hermes Python 3.14.9 and Node 22.23.5, archive `9659533` passed its original 136 Python and 18 Node checks, but failed the added reconnect and due-send reproductions. The candidate passes 143 Python and 20 Node checks, JavaScript syntax validation, the Hermes public API import check, and native plugin validation. The fixtures exercise simulated sends and network conditions.

## WhatsApp scheduling

### Background chatbot model credentials

On macOS arm64 with Hermes `a428f5344f` in multiplex mode, the primary adapter's background worker inherited no profile credential scope. Hermes rejected 9Router route resolution before the network call. The same synthetic eligible inbound message through `a1f6832` raised `UnscopedSecretError` and reached the transport zero times. The candidate resolved the configured provider, generated a reply, and reached the simulated transport once. The handler restored the caller's prior scope. The model input was synthetic and no WhatsApp message was sent.

On Hermes Python 3.14.9 and Node 22.23.5, the archived baseline passed its 143 Python and 20 Node checks. The added scope and diagnostic checks fail on baseline and pass on the candidate. The candidate passes 145 Python and 20 Node checks, the Hermes public API import check, and native plugin validation.

The owner first asked to enable one group's replies for two hours. The subsequent scope includes selected or all groups and DMs, scheduled activation and pauses, and one-time outbound actions. Resolve local dates against the profile or host clock. Anchor relative requests to the original authenticated WhatsApp message. Use the existing owner tool and operation receipts.

- [x] Reproduce missing owner schedule actions and reply expiry on `abc24f7`.
- [x] Persist scoped reply schedules. Check both the event and current time, including just before send. Preserve exclusions, mention settings, and manual DM handoff.
- [x] Persist authorized outbound operations and dispatch through the original plan and receipt ledger. Keep managed attachments and referenced messages available across restart.
- [x] Rerun the baseline suite and verify the candidate with the installed Hermes profile tools.

On macOS arm64 with Python 3.14.9, Node 22.23.5, and Baileys 7.0.0-rc14, an archive of `abc24f7` passed its 102 Python and 11 Node checks. The added checks reproduced the lack of reply-scope windows and the missing owner schedule actions. The candidate passes 135 Python and 12 Node checks, Node syntax validation, the upstream public plugin API manifest check, and `hermes -p default plugins validate`. Fixtures cover expiry during generation, overnight local hours, cancellation, unchanged manual DM handoff, restart, lost receipts, media staging, and independent group and contact scopes. Transport writes in these checks are simulated.

## Baseline and references

| Reference | What was verified and what to reuse |
| --- | --- |
| [Control baseline `4ebdd0f`](https://github.com/dhansxd/hermes-whatsapp-control/tree/4ebdd0ff5754ef9fabc9f2a76b233dc3797ad603) | [Offline CI passed](https://github.com/dhansxd/hermes-whatsapp-control/actions/runs/43614424634). A macOS arm64 probe on Python 3.9.6 reproduced the gap. A live-shaped manual DM event produced no pause, and a fresh eligible DM still received a simulated reply. Existing semantic handoff and explicit pause tests passed in the same harness. Reuse the pause store and its guard for replies being generated. |
| [Previous contact chatbot `eb34d5a`](https://github.com/dhansxd/hermes-whatsapp-contact-chatbot/blob/eb34d5ae8a227426545023776d384ce02a61c33b/__init__.py#L591-L602) | Reuse the distinction between a genuine outgoing owner message and the plugin's outbound echo. Four focused Python checks and eight Node checks passed locally on macOS arm64, Python 3.9.6 and Node 22.23.5 with synthetic events. The old path covered one-to-one chats. |
| [GOWA `v9.9.0` quoted send](https://github.com/aldinokemal/go-whatsapp-web-multidevice/blob/v9.9.0/src/ui/mcp/send.go#L47-L68) and [Beeper policy](https://hermes-agent.nousresearch.com/marketplace/beeper-platform) | Use GOWA as a reference for retaining the original message identity on quoted replies. The pinned [Baileys quote builder](https://github.com/WhiskeySockets/Baileys/blob/v7.0.0-rc14/src/Utils/messages.ts#L696-L723) uses the original participant when quoting a group message. Use Beeper as a reference for explicit per-chat activation. Keep the current transport and policy. |
| [Hermes plugin management](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins#managing-plugins) and [durable plugin state](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins#store-durable-state) | Use native install, enable, disable, update and remove. Control credentials live under its own plugin data directory. Purge explicitly when the owner requests removal of those credentials. |
| [Combined project's device notes](https://github.com/dhansxd/wa-control-live/blob/a0f96ec502325707d334b7deaba84425d48be99a/STATUS.md#L218-L225) | Contacts, groups, and cached DM reads were verified on two linked accounts. Writes, forwarding, Status, and group changes in that report used synthetic tests. Keep device delivery and recipient visibility as separate verification. |

## Constraints

- The stock gateway's session, message routing and access settings belong to Hermes. Every linked number has the same role in Control. A phone already linked to the gateway can link a separate Control companion. Pair, repair, unlink and purge may act only on the selected Control devices. Each client's configured reply policy applies independently.
- Keep one normal install and one guided setup flow in the existing Hermes profile. Scan one QR per account selected for Control. An existing valid session reconnects after enable or an ordinary restart.
- Keep manual operations tied to the verified owner's current request. Keep guest requests scoped to that chat and the account's text chatbot instructions.
- Treat Control as a passive tool for owner actions. Hermes interprets the conversation and selects the action. Control executes the selected call from the authenticated owner turn and returns the result. Remove the separate LLM reviewer, injected owner prompt, and standalone progress message.
- Use the existing account settings and tests. Preserve recipient resolution, account isolation, group permissions, receipts, deduplication, and existing pairing data.
- Count relative reply permissions from the time WhatsApp records for the owner's command. For a delayed start, add the requested delay to that time. For a limited duration, add the duration to the start. One day is 86,400 seconds. Apply the resulting window to the selected account and contact, including its verified phone/LID aliases. An expired permission stays closed until the owner changes it.
- When no chat history limit has been set, retain the last 20 individual messages from the chatbot's exchanges in each account and chat. Preserve explicit limits, including zero.

## Audit of relative reply permissions

The comparison starts at `6aeba80`. Its 88 Python and 11 Node checks pass. With a synthetic owner DM passed through the WhatsApp bridge helper and platform adapter from Hermes 0.23.5, the baseline accepted a request for a two-day delay and five-day duration, enabled the contact immediately and stored no deadline. A separate regression showed an unset history limit yielding zero remembered messages. The original contact chatbot at `eb34d5ae` kept the last 20 individual messages.

The acceptance checks cover a three-hour permission, a 24-hour delayed start with no end, and a 48-hour delay followed by a five-day window. They also cover a late incoming message, expiry during model generation, PN/LID contact aliases, manual takeover, account isolation and an explicit zero history limit. These checks use synthetic contacts and an isolated Control data directory.

On 4 December 2026 WIB, candidate [`04b403e`](https://github.com/dhansxd/hermes-whatsapp-control/commit/04b403e7f940e3a23daa40198ee12c96160f622a) passed 100 Python tests on Python 3.12.15 and 3.14.9, 11 Node tests on Node 22.23.5, the pinned Hermes API check, and all 15 checks of the installed Hermes 0.23.5 plugin validator on macOS arm64. The same new suite exposes the missing timestamp, permission window and default history on `6aeba80`. Regression coverage includes a gateway re-registration with a pending owner command and an earlier command followed by 33 more messages. The prior Python 3.14 SQLite warning came from the test fixture for an older pause database; closing that connection cleared the warning.

In a separate integration run, the actual Baileys 7.0.0-rc14 protobuf encoder/decoder, the stock Hermes 0.23.5 WhatsApp bridge helper and adapter, the registered Control tool, and the restarted Control worker handled the same synthetic DM on both revisions. Only the candidate retained the original interval, accepted fresh messages within it, stopped at the deadline and preserved the other account's policy. Model responses and network sends were simulated. Phone-to-phone delivery and the installed production plugin were outside this check.

## 1. Pin owner and chatbot routing

**Inspect** `__init__.py`, `owner_request.py`, `settings.py`, `chatbot.py`, and `examples/chatbot-policy.json`. Verify with `checks/test_owner.py` and `checks/test_chatbot.py`.

- [x] Run the owner and chatbot scenarios on the baseline. Record the existing behavior of owner DM, a guest DM when off, contacts A and B in allowlist mode, and all mode with one contact excluded. Test selected groups and mention rules separately. Turning off contact A in DMs must preserve the selected group’s policy.
- [x] Make the requested per-contact enable/disable work from a verified owner request. Reuse the existing DM allowlist, excludes, and modes where they cover it. In all mode, a disabled contact stays silent. A disabled contact or group remains available for a manual owner action.
- [x] Make automatic guest replies text only. Verify the guest path has no owner tools, owner memory, or call path. The owner can still explicitly send files or publish Status. The offline suite covers old voice output settings.
- [ ] With both clients linked to one test number, verify the stock gateway continues to honor its existing settings and remains usable after the Control companion is unlinked.

### Chatbot model selection

- [x] Register a plugin-owned auxiliary task and use it only for automatic replies, including attachment fallback and handoff classification.
- [x] Verify Auto uses the active profile's main model. Verify a model and provider pinned to the chatbot task route independently of the owner conversation.
- [x] Document the native Hermes model picker, config key, default behavior, and Hermes fallback policy.

On 4 December 2026 WIB, the chatbot and registration checks failed against `fefc946` because there was no named task. The candidate passed 102 Python checks on macOS arm64 and Python 3.14.9, 11 Node checks on Node 22, and native plugin validation on Hermes 0.23.5. The same baseline passed its 101 existing Python checks and 11 Node checks. An isolated Hermes 0.23.5 profile loaded the real candidate plugin and sent four synthetic requests to two local fixture providers. Auto and reset both used the main model. The pinned chatbot used its own provider, model and credential, while a task-free owner call during the pin still used the main provider and model. The slot appeared in the model picker's task list. Guest traffic was simulated.

## 2. Pause on a manual WhatsApp DM reply

**Inspect** `bridge.mjs`, `service.py`, and `chatbot.py`. Extend `checks/test_bridge.mjs` and `checks/test_chatbot.py`.

- [x] Add a synthetic live manual-reply scenario that expects a 1,800-second pause for the matching account and DM. Confirm it reproduces the gap on `4ebdd0f`. Run the equivalent owner/echo cases on the known-working `eb34d5a` reference.
- [x] Use a live outbound event from the linked account as the trigger. Check the existing durable outgoing IDs in the bridge and the chatbot’s sent IDs before accepting it as manual. Ignore history replay, duplicate events, and the owner command conversation. Keep the live/history gate. Repeat the scenario on real linked clients before release. Reuse Control's account and canonical phone/LID chat key, persisted pause, and final send guard. Start with a 30-minute window, the behavior demonstrated by the reference, and reset it from each new manual reply. Keep this timer independent of the existing sender-requested handoff setting.
- [x] Confirm a pending AI reply cannot send after the pause begins. Verify other chats and accounts keep their own policy, the pause survives restart, and only a new eligible message after expiry can trigger a reply. Keep the existing sender-requested handoff and explicit pause, extend, and resume working. Verify that expiry or early resume does not enable an excluded contact, and that resuming early does not release old queued messages. Retain explicit group pauses. The manual trigger initially covers DMs, matching the verified old behavior.

## 3. Preserve Control and add quoted text replies

**Inspect** `__init__.py`, `owner_request.py`, `service.py`, `operations.py`, and `bridge.mjs`. Verify with `checks/test_owner.py`, `checks/test_operations.py`, and `checks/test_bridge.mjs`.

- [x] Verify baseline contact and chat lookup, explicit text and media sends, forwarding, Status, group replies, and group administration on the same scenarios used for the candidate.
- [x] Add quoted text replies from an explicit owner request in a DM or group. Resolve the original message within the selected sending account and destination chat. Confirm a wrong-account, wrong-chat, or unavailable original produces a clear result before sending. Bind the quote target to the prepared operation. Verify that a retry cannot redirect the quote or duplicate an accepted send.
- [ ] On controlled test devices, verify the quote appears on the recipient, Status is visible to the selected audience, and group changes obey WhatsApp admin permissions. Distinguish server acceptance from recipient visibility in the recorded results.

## 4. Simplify setup and verify the plugin lifecycle

**Inspect** `plugin.yaml`, `cli.py`, `runtime.py`, `service.py`, and `__init__.py`. Verify with `checks/test_lifecycle.py`. Update `README.md` and `after-install.md` with the verified flow.

- [x] Exercise the current install, setup, pair, and serve sequence on the baseline in the simulated harness. Identify the documented lifecycle host for one Control worker per Hermes profile. Verify that it starts only once, shuts down reliably, and supports the first QR during setup without an already running Control worker. Start by testing Hermes’ documented platform adapter lifecycle on the supported versions. Reuse the worker lock and state paths. Verify shutdown leaves Hermes in charge of its process signals and cancels the Control bridge and pending work.
- [ ] Verify that a fresh GitHub install followed by the guided setup and QR scan is sufficient. Daily use and ordinary gateway restarts must work without a separate terminal running `serve` or a local script outside the plugin.
- [ ] Verify standard Hermes enable, disable, update, and remove behavior on a linked test account. Follow the host’s restart guidance. Test the documented pinned reinstall and the native update for unpinned installs. Disable stops Control replies, re-enable reconnects the valid session, and update preserves it. Removal stops Control, and explicit unlink or purge follows Hermes' documented durable-state behavior. Verify another account and the stock owner DM still work during these operations.

## Verification record

### Independent Control pairing and cleanup, 4 December 2026 WIB

Compared [baseline `ed3c2bc`](https://github.com/dhansxd/hermes-whatsapp-control/commit/ed3c2bcf54312c789ceeb070cc84c4edc4ba76bb) with [candidate `1ffcd8f`](https://github.com/dhansxd/hermes-whatsapp-control/commit/1ffcd8fe2173345f73f389d1e0be41aa24cb04f2) on macOS arm64. The automated suites used Python 3.12.15 and Node 22.23.5. The native CLI checks used Hermes v0.23.5 (`a428f534`), Python 3.14.9, and Baileys 7.0.0-rc14.

| Scenario | Result |
| --- | --- |
| Fresh setup and adding a linked account | The baseline required an owner phone. The candidate accepts a label and a QR, and reconnects saved accounts without an owner. Adding another account keeps any explicitly configured owner and owner DM. |
| Account reply policies | The baseline treated the old gateway number as an exclusion across all accounts. The candidate honors each account's selected contacts and exclusions, including when it encounters this legacy setting. Owner authorization still applies to the owner tool. |
| Cross-profile directory links | On the baseline, a redirected data directory could reach another worker or modify its settings. The candidate rejects calls and cleanup through redirected Control data directories. An alias to the Hermes home itself still resolves to the original profile. |
| Same phone on two companion sessions | A synthetic bridge test paired two Control accounts and gave the stock session the same phone as the first account. Removing the first Control link preserved the stock credentials and the second link across a worker restart. |
| Native Hermes plugin manager | In disposable profiles, install, disable, enable, update, remove and pinned reinstall preserved four stock WhatsApp session files, its platform settings and the profile's environment file. Ordinary remove retained Control data. Explicit purge removed it. Native CLI setup and purge also rejected a Control data directory redirected into the stock session. |
| Standalone worker and live QR | With the stock gateway stopped in the test profile, the real worker started, reported its status and stopped successfully. Baileys rendered an upstream WhatsApp pairing QR for a new account label. Cancelling before scanning left zero linked accounts. |

The candidate passed 88 Python tests, 11 Node tests, bridge syntax validation and the Hermes public API import check. The Python suite also passed on 3.14.9, which emitted the same SQLite connection resource warning observed on the baseline. Real recipient delivery and unlinking a companion from a handset while the stock gateway uses the same number remain open device checks.

### Earlier checks

Run the repository's offline CI checks, including `npm run check`, `node --test checks/test_bridge.mjs`, and `python -m unittest discover -s checks -v`. Use the workflow's pinned Hermes API manifest for `checks/check_hermes_api.py`.

For each behavior change, record the baseline and candidate SHA, scenario, expected and observed results, Hermes/Python/Node versions, OS, and whether the test used synthetic events or linked test devices. Use the intended Hermes profile for normal use and isolate clean-install smoke tests from live accounts. For bug fixes, record the failing scenario on the affected commit and passing result on the candidate. For preserved behavior, repeat the same scenario on the known-working commit and candidate. Release notes can claim only the workflows that were verified.

### Candidate verification on macOS arm64

- **Baseline `4ebdd0f`**, with the same code at `83e8e07`. The preserved owner, default-off, allowlist/all, group mention, manual media, Status, and receipt scenarios passed in 62 Python and 5 Node checks. Synthetic checks reproduced the missing manual-reply pause and quoted reply. The old contact chatbot `eb34d5a` passed its manual-DM and echo checks.
- **Integrated candidate `d818cd1`**. The same handler and bridge checks passed with 78 Python and 8 Node tests, Node syntax validation, and the Hermes API manifest pinned by CI. Python 3.12.15, Node 22.23.5, and Baileys 7.0.0-rc14. Added coverage verifies independent DM/group policy, verified owner authorization, direct-device alias decoding, event ordering while a model is busy, durable echo suppression, restart persistence, delayed events after explicit resume, SQLite upgrade, late phone/LID linking without reinstating an older pause, and native DM/group quote construction.
- **Lifecycle smoke**. The pristine Hermes v0.23.5 host used a fake WhatsApp bridge. Baseline `83e8e07` ran setup, foreground serve, TTY pair, status, and stop. Candidate `e507b09` ran TTY setup with QR for the first account, pair for a second, normal gateway startup and reconnect, and rejected a duplicate worker. Integrated disable stopped the worker while preserving both accounts. After re-enable and a normal gateway restart, both accounts reconnected. Native removal preserved the account data and left the gateway running. Native install, unpinned update, and pinned reinstall were exercised against local Git fixtures. The unpinned update reconnected a saved account after a gateway restart. The two pinned installs published their exact requested commits and retained the account file byte-for-byte. Isolated Hermes v0.22.7 and v0.23.1 hosts also passed simulated setup QR, reconnect, and shutdown. Verify release behavior with linked WhatsApp test devices, including handset unlink, recipient quote and Status visibility, group admin effects, and independent gateway routing when both sessions use one number.
- **Real QR before account linking, 4 December 2026 WIB.** On macOS arm64 with Node 22.23.5 and Baileys 7.0.0-rc14, setup from `df6348e` timed out. The live handshake rejected the bundled WhatsApp Web version `2.3000.1043857760` with code 405. The same SDK resolved `2.3000.1056491763` at test time and generated a QR. The bridge regression failed before the lookup change and passed after it, including reuse of the last resolved version when the next lookup failed. The revised Control bridge also generated a real QR in a temporary unpaired session. Handset linking and message delivery remain separate checks.
- **Complete owner command, 4 December 2026 WIB.** In a linked owner DM on Hermes 0.23.5 with `8970daa`, the model asked to confirm a fully specified send without calling the tool. It called the tool on a follow-up that asked why confirmation was needed, and the verifier declined that follow-up. The candidate guides the model to call Control in the original turn and retains the authenticated request check. The same 78 Python and 9 Node tests passed on the baseline and candidate on macOS arm64 with Python 3.14.9 and Node 22.23.5. The revised live DM send remains unverified.
- **Transport reliability, 4 December 2026 WIB.** On `677fe07`, a simulated send using the installed Signal session replacement code emitted a non-JSON diagnostic before its receipt. That stopped the bridge reader. The candidate discards dependency console diagnostics and returns the exact synthetic receipt with the reader still usable. Simulated reader EOF on the baseline left Control offline while Hermes stayed running. The candidate queues a retryable failure through Hermes and reconnects with the saved account. Manual stop, disconnect and disable still stop Control without queuing recovery. The earlier live send has an unknown receipt and was not repeated.
- **Default sender for a Status post, 4 December 2026 WIB.** In the linked owner DM on Hermes 0.23.5 with `be8f9d9`, the owner supplied the audience and authorized free-form text. The model passed the sole account as a sender label. The verifier declined because the prepared operation lacked evidence that the label was the effective default. Tests on macOS arm64 with Python 3.14.9 reproduce the inconsistent status and verify that live and offline status, implicit sender selection, and prepared Status with a model-supplied label now agree. An explicit second account preference, a label different from the default, and frozen plans after a new pairing remain distinct. No live Status was posted.
- **Same-session owner references, 4 December 2026 WIB.** In a linked owner DM on `73cc72b`, an explicitly named group and a later request referring to it were separated by more than four owner turns. Hermes found the correct group, but the verifier's separate four-turn cache omitted the name. The regression on macOS arm64 and Python 3.14.9 uses native replay rows and finds the name in the candidate's bounded same-session history. It also checks that tool output, internal rows, summaries, and a fresh session supply no prior authorization. Only the current verified owner turn can authorize a change. The linked group's live policy was not changed by this test.
- **Repeat confirmation audit, 4 December 2026 WIB.** On `e3b6eb5`, early owner context carried no guidance before tool discovery, the verifier could return arbitrary requests to confirm, and a mention-only group policy omitted the group name from lookup. Regression cases on macOS arm64, Python 3.14.9 and Node 22 verify guidance before inference on authenticated owner turns, structured mismatch and missing-field outcomes without verifier-generated confirmation prose, factual reviewer failure, and names and duplicate-name ambiguity for mention-only group changes. Wrong targets and unrelated owner turns still do not execute. These checks do not publish or change a linked group.
- With the new turn guidance and a test tool definition, the configured Hermes model selected the correct tool actions for complete synthetic send, Status, and group commands without asking the owner. The structured verifier approved a complete send and a one-group policy, flagged a wrong recipient as a mismatch, and identified a missing Status audience. These probes called only the model with synthetic data.
- **Passive owner tool, 4 December 2026 WIB.** In the actual owner DM at 18:33:55 on `93c7d98`, the secondary reviewer returned `no_owner_action` when Hermes tried to continue the prior group change. In the regression on macOS arm64, the baseline returned `review_unavailable` when the reviewer was deliberately disabled. The passive candidate executes the selected action without a secondary model call or separate progress message. Tests cover direct contact and group changes, textless owner turns, all-contact results, original message timing, stale or unrelated turns, and frozen retries. Tests use synthetic contacts and do not replay the live request.
