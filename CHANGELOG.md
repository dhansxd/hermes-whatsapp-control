# Changelog

## Unreleased

- Route Telegram catalog checks through the profile's main Hermes agent and its supplier skill. Return public facts to the WhatsApp chatbot for the buyer's reply. Remove the plugin's direct Telegram script invocation.
- Manage the same linked accounts from any Hermes session with tool access. Use the original command time for relative schedules. WhatsApp commands keep the owner DM checks and guest replies stay separate.

- Bundle the WhatsApp Control owner guide with the plugin. Hermes discovers the skill on enable and reads the version shipped with each update.
- Name and rename linked accounts, run independent QR requests and sends, and scope different chat targets to each account.
- Share selected catalogues, calculate account-specific prices and refresh product facts from files, Google, Telegram catalogues or selected Hermes tools.
- Support DM checkout, owner-selected QRIS, payment evidence and matching merchant transactions. Reconcile prepaid supplier orders, separate server acceptance from device receipts and resume delivery. See the [sales guide](docs/penjualan.md) for simulation boundaries.

- Add optional human takeover, manual conversation context, burst handling, read and typing signals, multi-part or silent replies, and owner reactions and edits.
- Measure selected manual writing samples, apply a separate style and keep manually written personas in control.
- Track selected conversations and transcripts, open questions, labels, product interests, agreements and owner-only sales alerts.
- Save products and audiences, publish scheduled ads and Status through the existing sender, and attribute direct quotes to accepted messages.
- Add private draft context, conditional follow-ups, local appointment reminders, daily reports and temporary service intervals. Existing accounts keep their settings.

- Set, append, inspect, copy or clear chatbot instructions for selected DMs and groups, a chat type or the whole account. Existing account instructions remain the base for more specific rules. Persona changes leave reply permissions and schedules intact.

- Run background chatbot completions in their Hermes profile's credential scope when a multiplexed gateway starts the adapter outside a chat turn. Record background exception types and HTTP status codes without logging message content.

- Reuse the last working WhatsApp Web version on routine Baileys reconnects, and refresh it when WhatsApp rejects the version.
- Resume due scheduled sends that were waiting for a linked account to reconnect. Keep confirmed and unconfirmed receipts from earlier attempts.

- Schedule chatbot availability and temporary pauses for selected WhatsApp contacts, selected groups, all chats of a type, or both. Set relative, one-time local, or weekly intervals.
- Queue one-time messages, media, forwards, Status posts, and supported group changes. Keep the selected accounts and recipients, staged inputs, and existing operation receipts across gateway restarts.

- Support delayed and time-limited automatic DM replies for a selected contact on a linked account. A day is 24 hours from the owner's command. The chatbot keeps the last 20 messages per account and chat when no history limit is set.

- Pair and reconnect QR-linked Control accounts independently of the stock WhatsApp gateway. Owner DM authorization is optional during setup. The former `--command-account` setting no longer affects which contacts receive Control replies.
- Require an actual inbound owner message for tool reads and writes, including when an internal queued turn inherits the opening DM's routing context.
- Preserve receipt status and the remaining retry scope when one account is unlinked. Invalidate prepared work and stop pending chatbot replies for that account so a reused label cannot inherit them.
- Check unresolved sends across owner turns using the sending account's verified recipient aliases. Recover surviving receipt status from older operations whose plan was removed.
- Cancel native Hermes speech and clean its temporary audio when stopping, disabling, or purging the worker. The speech child verifies the same Hermes installation, plugin, and profile before dispatching the configured TTS tool.
- Limit all-contact sends and Status to synced contacts confirmed by the bridge. Keep history-only contacts available for explicit lookup and preserve receipts from older all-contact operations.
- Reclaim media when a canceled download returns late. Serialize local purge with worker startup, report saved accounts as offline after interruptions, and recheck that a selected attachment is a regular file before hashing it.

## 0.3.1 development candidate

- Bind owner actions to the authenticated Hermes turn, including consecutive messages in the same DM when the gateway reuses its session task ID.
- Reuse the original send receipt for the same content, sending account, and destination in one turn, including matched phone and LID pairs from synced contacts. Include same-name contacts and groups in the information used to verify destinations.
- Use the documented Hermes attachment policy and check public API imports in CI.

## 0.3.0 development candidate

- Use the Hermes profile's speech synthesis settings for voice replies, with the existing per-account command override.
- Compose Voice Status from mono Ogg/Opus and a verified audience using the same send receipts as other Status media.
- Track group creation by its exact WhatsApp response, and prevent a new request from repeating the same action while an earlier result is unresolved.
- Add a sample chatbot policy and credential scanning in CI.

## 0.2.0 development candidate

- Verify outbound actions and settings against the authenticated owner's current request. Freeze the selected accounts, recipients and attachment content before dispatch.
- Distinguish accepted, rejected and unconfirmed results. Reuse the operation ID to retry definite failures without repeating accepted destinations. The worker can reconcile send receipts and some visible group changes.
- Add a default sending account, same-account repair, recent message forwarding, and commands for viewing and extending chatbot pauses.
- Match verified phone and LID aliases in guest policy. Add recent quoted images, an independent voice input toggle, text fallback for definitively rejected voice notes, and recovery of temporary media after a crash.
- Protect migrated pairing data from being opened at a copied profile path. Add offline CI and upgrade coverage for existing receipts.

## 0.1.0 development candidate

- Add separate QR pairing per account, owner controls, Status, group administration, configurable chatbot replies and native Hermes plugin lifecycle commands.
