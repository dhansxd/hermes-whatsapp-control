# WhatsApp Control implementation plan

> **For agentic workers** Use Superpowers subagent-driven-development for independent tasks and executing-plans for integrated work. Verify each task before marking it complete.

**Goal** Implement the eight topics in the owner's [Control PRD](2026-12-18-whatsapp-control-wacrew-prd.md) including the [persona specification](2026-12-18-chatbot-persona-prd.md).

**Architecture** Reuse the owner tool, the linked Baileys companion, the account policy file and the two existing SQLite stores. Keep delivery in the existing operation ledger. Keep business records separate from the conversation history and include only selected, public facts in guest prompts.

**Tech stack** Python 3.12 and 3.14, SQLite, Node 22, Baileys and the Hermes plugin API.

## Global constraints

- Work on `work/whatsapp-control`. Keep Hermes core, Live, default profile, model settings, pairing, access, schedules, owner protections and existing receipts intact. No extra services, dashboards, installation scripts or reviewer prompts. Clear owner commands run directly. Guest replies remain text-only without tools or owner memory.
- Test with synthetic data only. New automatic behavior, notifications, analysis and reports require owner selection. Preserve the current account configuration. Keep new data scoped to the selected account and chat. Remove account data on unlink. Check phone and LID aliases, restart, duplicate events and manual interruption.
- For each task below start with a failing synthetic test against the preceding revision. Use `python -m unittest discover -s checks -k KEYWORD -v`. Verify the prior behavior, then implement the smallest working path, run that case again, run the full suite, inspect the diff and commit the code and tests. Record environment, commit, red and green results in the main plan. Use `npm run check` and `node --test checks/test_bridge.mjs` for transport changes.
- WACrew is a design reference. Use original code fitted to Control's existing transport and lifecycle.

### Task 1. Preserve manual personas

- [x] Compare installed `5c60cc1` to `22adb6b`. Only documentation differs. Check the existing persona, contact, owner and bridge suites in a clean archive including image fallback, alias reassignment and account separation.

### Task 2. Human handoff in DMs

Use PRD §2. In `checks/test_chatbot.py` and `checks/test_contact_access.py` add cases for changing a price manually during pause, repeat delivery, restart, early resume, indefinite hold, manual interruption and a failed closing send. Check another contact is unaffected. Preserve legacy `handoff_seconds` and its silent behavior.

- [x] Add owner `set_handoff` / `clear_handoff` via `__init__.py`, `settings.py` and `service.py` for all DMs or specific chat(s). Reuse persona alias resolution and atomic writes. Support time in seconds or until resumed, manual pause duration, one persona-aware closing and optional owner DM notification. Extend the existing pause/resume actions for a hold until resumed. Expose current policy.
- [x] In `chatbot.py` reuse the same model decision for handoff and text. Persist the pause before delivery. Do not promise notification. Never send to an unverified destination. Handle only fresh eligible messages after resume. Include relevant human replies and guest context during the pause within the configured history limit. Honor zero history. Keep the manual default of 30 minutes.
- [x] Run `python -m unittest discover -s checks -k handoff -v`, then full tests. Verify the current account's disabled setting is preserved. Commit.

### Task 3. Reply flow and owner actions

**Historical result, superseded on 19 December 2026.** The [current reply rules](2026-12-19-whatsapp-control-sales-prd.md#22-semua-kecuali-dan-pemicu-balasan) require a real mention of the receiving account for every group reply. The owner withdrew the option for the model to choose silence. Keep the existing DM handoff when a customer asks to speak to the owner. The checked items below record the earlier implementation.

Use PRD §3. Test two senders in one group, a same-sender burst with text, image and voice, recording or composing with timeout, changed input during generation, interrupted multi-part reply, silent completion and replay. Preserve existing group access, scopes and media fallback.

- [x] In `chatbot.py` and `service.py` support opt-in bounded batching, read and composing signals, optional pacing and multiple text parts. Keep pending work scoped by account, chat and sender. Check eligibility and interruption before every part. The previous version allowed the model to choose silence. Avoid sending a suffix twice.
- [x] In `bridge.mjs` and `__init__.py` expose available presence, read, owner reaction and sent text edit operations. Use actual Baileys message keys, existing owner receipts and honest errors for unavailable targets. Keep automatic reactions and guest media sending out of scope.
- [x] Add bridge fixtures to `checks/test_bridge.mjs`, run `python -m unittest discover -s checks -k flow -v` and both full suites. Commit.

### Task 4. Learn writing style

Use PRD §4. Test a mix of manually authored replies, guest text, bot sends, phone aliases and different chats. Verify no raw sample or unselected chat enters a guest prompt. Include a short available time range and history disabled.

- [x] Collect bounded, explicitly selected, identifiable manual samples via `bridge.mjs` and the existing history mechanisms. Expose a one-shot owner analysis with measured coverage, style cues, separate review, application, correction and removal. Reuse persona scopes. Owner instructions take precedence over learned style. No implicit learning or fabricated history.
- [x] Check Indonesian and Javanese greetings, punctuation, abbreviations, emoji, laughter, length and split replies with `checks/test_style.py`. Verify using `python -m unittest discover -s checks -k style -v` and bridge tests. Commit.

### Task 5. Customer inbox

Use PRD §5. Add `inbox.py` and `checks/test_inbox.py`. Connect owner actions and scoped conversation events to the worker. Use opt-in retained chat text and transcripts, explicit management and source IDs. Do not archive every account by default.

- [x] Track first unanswered time across reminders. Separate waiting for owner, waiting for customer and done. Include unresolved requests, notes and labels. Reopen for a new question. Preserve still-open topics after a partial answer. A courtesy close alone must not reopen the queue.
- [x] Offer owner searches over text and available transcripts with references. Let Hermes use the returned evidence for meaning-based requests. Confirm no guest can retrieve internal data. Run `python -m unittest discover -s checks -k inbox -v` and commit.

### Task 6. Products and customer information

Use PRD §6. Implement `products.py`, `checks/test_products.py`, tool and worker integration. Use account-specific products with public facts, private notes, media references and current availability. Link customer interests and agreements only to the relevant chat.

- [x] Test two similar products, updated stock, an agreed price, unknown facts, owner-only cost, notification requests for COD, arrival and payment intent. Distinguish reported payment from owner records. Send only public, relevant information to the model. Owner can request delivery of selected product media.
- [x] Verify via `python -m unittest discover -s checks -k product -v` and full regression. Commit.

### Task 7. Ads and Status

Use PRD §7. In `service.py`, `bridge.mjs` and the product module attach saved creatives and named recipient sets to the existing scheduled sender. Deduplicate targets and persist the delivery ID and item relationship per account and chat beyond cache expiry. Support selected groups in ad-only reply mode and count only attributable inquiries, distinct buyers and recorded sales.

- [x] Test two ads in the same group after restart, unrelated quotes and chat, current product availability, deduplication and cancellation of queued ads when sold. Keep the saved scheduled creative as a snapshot. Direct quotes establish attribution. Ordinary access, schedules and manual interruption still apply.
- [x] Run `python -m unittest discover -s checks -k advert -v`, the bridge suite and all prior scenarios. Commit.

### Task 8. Follow-ups and reports

Use PRD §8. Reuse `reply_schedule.py`, `service.py`, `operations.py` and the inbox. Return private draft context to Hermes, schedule conditional follow-ups, owner-only appointment reminders, recurring local-time reports and temporary service windows with automatic restoration.

- [x] Test a reply during disconnect, manual interventions, closed cases, sold items, duplicate dispatch, restart, local day boundaries and wrong-recipient prevention. Recheck at delivery and skip uncertain follow-ups. Retain server-accepted receipts. Run `python -m unittest discover -s checks -k followup -v` and all suites. Commit.

## Final verification

- [x] Check every acceptance example, all previous test names, public Hermes imports and plugin validation. Publish the reviewed work branch, check CI and install the pinned GitHub commit via the native Hermes installer with Node dependencies. Confirm the default profile, plugin settings, linked accounts, gateway and core tree. Record the distinction between synthetic tests, server receipts and real device delivery.

See [stage comparisons](2026-12-03-whatsapp-control.md#control-delivery) and [installed build and verification limits](2026-12-03-whatsapp-control.md#installed-control-candidate).
