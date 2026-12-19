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
| Manage a group | Use `group_metadata` to resolve details, then the requested `group_members` or `group_settings` action. Chatbot mention rules belong to `configure`. |
| Automatic replies | Use `set_dm_reply` with `chat` and `enabled` for one contact. Inspect `policy` before replacing a list. Preserve unrelated chats and accounts. |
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

## Live product questions

For a product with a live Telegram source, the WhatsApp chatbot requests a stock check from the main Hermes agent in this profile. Hermes uses its supplier skill, checks the seller, title and variant, and returns fresh facts to the chatbot through Control. Control applies the account's pricing. Only the chatbot replies to the buyer in the original WhatsApp chat. Keep supplier details and cost private. A failed or incomplete check means stock is unverified. Never claim availability or reuse an old quote.

To configure this route, use `save_product` with a named source under `product.sources` containing `kind: telegram`, `bot`, `query`, `match` (seller, title, variant) and `fields` (e.g. `{"stock":"stock","cost":"price"}`). Use `set_sales` to select products and chats. For diagnosis, check `products`, the chat's sales scope and `source_status`. Control never runs Telegram scripts. A stock inquiry grants no permission to buy or top up.

## Model and troubleshooting

The profile shares one chatbot model across all Control accounts. In `hermes model` → **Configure auxiliary models** → **WhatsApp Control Chatbot**, choose a separate provider and model or **Auto** to follow the main model. This leaves the owner's chat model unchanged.

For a missing reply check the account, policy, schedule, pauses, phone and linked ID, then the `whatsapp_control_chatbot` route. Look for `WhatsApp Control background task failed` and any HTTP status. Keep diagnostics private.

For an uncertain send, check `operation_status` with the original operation ID before retrying. Report queued work as scheduled and server acceptance as accepted. Claim delivery only with a delivery receipt.
