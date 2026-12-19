For first-time pairing, run `hermes whatsapp-control setup --account "Toko Utama"` in a local terminal. Pick a display name for the account and scan the QR shown for that name. Each account has its own Control device session.

The Hermes gateway connects paired accounts automatically and retries temporary connection failures. Check each account with `hermes whatsapp-control status`. Use `hermes whatsapp-control pair "Cabang"` to link another account. Ask Hermes to check or manage the linked accounts from any client where the profile offers `whatsapp_control`, including the terminal, Telegram, Discord, desktop and mobile. Changing clients or renaming an account keeps the same pairing.

To authorize commands from an existing Hermes WhatsApp DM, run `hermes whatsapp-control setup --owner OWNER_NUMBER` with the sender's international number. Other Hermes channels use their existing Hermes access and require no WhatsApp owner number.
