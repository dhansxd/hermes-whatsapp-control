For first-time pairing, run `hermes whatsapp-control setup --account "Toko Utama"` in a local terminal. Pick a display name for the account and scan the QR shown for that name. Each account has its own Control device session.

The Hermes gateway connects paired accounts automatically and retries temporary connection failures. Check each account with `hermes whatsapp-control status`. Use `hermes whatsapp-control pair "Cabang"` to link another account. You can ask Hermes to rename a paired account from the owner DM and keep the same session.

To authorize commands from an existing Hermes WhatsApp DM, run `hermes whatsapp-control setup --owner OWNER_NUMBER` with the sender's international number. Pairing and owner authorization use only Control's own data.
