---
name: whatsapp-control
description: Use from any Hermes session to link or manage WhatsApp Control accounts, chats, groups, Status, chatbot replies, schedules, catalogs or orders.
---

# WhatsApp Control

Use `whatsapp_control` directly in the current Hermes session, including Telegram, Discord, CLI, desktop, mobile and other channels that offer the tool. Return the result here. Use the linked WhatsApp accounts in this profile, regardless of where the request came from. Switching clients needs no new QR or WhatsApp DM. A request arriving via WhatsApp itself uses the configured owner DM. Scheduled owner alerts still go to that WhatsApp DM.

Answer in the owner's language. Resolve references from the conversation and the tool's lookups. Execute a clear request in the same turn without another confirmation. Fix argument errors directly. Ask only for missing details that still affect the action.

## Accounts and pairing

- `status` lists each account's name, stable ID, connection and effective default. With one account, omit `accounts`. With several, use the named accounts or the default. Select all accounts only when requested.
- Use `set_default` to select the sender and `rename_account` with `name` to change its label without pairing again. Resolve contacts and groups on each selected account with `contacts` or `group_list`.
- For the first QR, run `hermes whatsapp-control setup --account "Toko A"` in the profile's interactive terminal. For another account use `hermes whatsapp-control pair "Toko B"`. Scan with the intended WhatsApp account under Linked Devices. Each QR creates a separate Control session. Leave the built-in Hermes gateway pairing and access settings alone.
- `reconnecting` retries automatically. For a logged-out or unpaired device, use `hermes whatsapp-control repair "Toko B"` with the same account. Check the account state before suggesting a new QR.

## Owner requests

| Request | Tool actions and scope |
| --- | --- |
| Send, reply or publish | Use `send_text`, `send_media`, `forward_message` or `post_status`. For a quoted reply, get `quote_id` from `recent_messages` in the same account and chat. |
| Manage a group | Use `group_metadata` to resolve details, then the requested `group_members` or `group_settings` action. Automatic replies always require an actual WhatsApp mention of the receiving account. |
| Automatic replies | Use `set_dm_reply` with `chat` and `enabled` for one number, saved or unsaved. For several DM exceptions use `configure` with `policy.dm_contact_replies` mapping numbers to false. Use `policy.add_exclude_chats` and `policy.remove_exclude_chats` for groups or senders across chats. `exclude_chats` replaces that whole list. |
| Persona and style | Use `set_persona` with `instructions` and `chat`, `chats` or `persona_scope` (`dm`, `group`, `all`). Use `account_chats` instead of shared selectors when each account has different targets. Inspect with `get_persona`. Persona changes leave reply permissions intact. |
| Human takeover | Use `set_handoff` for a human request or a manual DM reply. Use `pauses`, `pause` and `resume` for current pauses. |
| Reply hours | Use `local_time` and `set_reply_schedule` with `schedule_mode` of `active` or `pause`. Use `chats` or `schedule_scope`. For weekly windows use `weekdays`, `start_time` and `end_time`. |
| Scheduled posts and messages | Pass `run_at_local` or `run_after_seconds` on the send action. Check `scheduled_operations` or `cancel_scheduled` by operation ID. |
| Catalogs and sales | Use `save_product`, `link_catalog` for sharing, `set_pricing` and `refresh_products`. Select public product facts with `set_sales`. Reply permissions are separate. Check `orders` for payment and delivery. A buyer's screenshot alone does not establish payment. |

For all relative schedules, pass the requested delay in seconds. Control counts from the original command time recorded by Hermes, using the original WhatsApp send time for WhatsApp commands.

For different targets, map each account name or ID to its own list of contacts or group IDs. For example, `"account_chats":{"Toko A":["15550100101"],"Toko B":["15550100102"]}` applies the same instruction separately to one DM per account.

For “Di Toko B, balas grup Pelanggan selama dua jam”, resolve the group on Toko B and use its actual ID in place of the example ID.

```json
{"action":"set_reply_schedule","accounts":["Toko B"],"chats":["102@g.us"],"schedule_mode":"active","duration_seconds":7200}
```

## Who replies

A group message always needs an actual mention of this account, including replies to ads, follow-ups and scheduled windows. Every eligible DM or group mention gets a response, including greetings. Only a direct request for a person triggers human handoff. Asking about a product, needing Dyra or asking whether this is a bot does not trigger handoff. Native Hermes conversations stay with the built-in WhatsApp gateway for that profile and receiving number. Check `status` for a routing warning. Keep native permissions and pairing unchanged.

## Product questions and private tasks

- Translate the owner's rule into a source, reader, facts and timing. Use `save_product` with a named source under `product.sources`. Use `access: direct` for ready data or `access: dyra` for a private check by Hermes. Either can refer to the same source. For history, provide a precise reference and instructions to use only the owner's latest relevant statements. A platform name alone does not authorize buying or writing.
- Map only the needed fields, e.g. `{"stock":"quantity","cost":"cost"}`. Put public custom facts in `product.public`. Use `primary_sources` for per-field priority. A direct source may have an owner-selected `fallback` with Dyra instructions. Use `set_sales` with `product_ids` and a chat or scope. For a whole external catalog use `["*"]` with `lookup`, its fields and optional pricing. Keep cost, seller, private rules and credentials out of replies. Check `source_status` when facts are missing.
- Only the chatbot answers customers. Route purchases, payment evidence and delivery decisions to Dyra through Control. Use `set_store` to configure owner payment instructions and fulfillment. Use `record_payment` for verified incoming transactions, never for buyer claims. Check `orders` and `process_order` before retrying. Never resend or repurchase on an uncertain result.
- Use `on_sale: "manual"` for owner-only edits. For a directed write specify `on_sale` with owner instructions, reference and event in `when`. Inspect `update_state` independently of payment and delivery.

## Model and troubleshooting

The profile shares one chatbot model across all Control accounts. In `hermes model` → **Configure auxiliary models** → **WhatsApp Control Chatbot**, choose a separate provider and model or **Auto** to follow the main model. This leaves the owner's chat model unchanged.

For a missing reply check the account, policy, schedule, pauses, phone and linked ID, then the `whatsapp_control_chatbot` route. Look for `WhatsApp Control background task failed` and any HTTP status. Keep diagnostics private.

For an uncertain send, check `operation_status` with the original operation ID before retrying. Report queued work as scheduled and server acceptance as accepted. Claim delivery only with a delivery receipt.
