For first-time pairing, run `hermes whatsapp-control setup --account shop` in a local terminal. Pick a label for the account and scan its QR. Each label has its own Control device session.

The Hermes gateway connects paired accounts automatically and retries temporary connection failures. Check each account with `hermes whatsapp-control status`. Use `hermes whatsapp-control pair LABEL` to link another account.

To authorize commands from an existing Hermes WhatsApp DM, run `hermes whatsapp-control setup --owner OWNER_NUMBER` with the sender's international number. Pairing and owner authorization use only Control's own data.
