Run `hermes whatsapp-control setup --account shop` in a local terminal. Pick any label in place of `shop`. Scan the QR from the WhatsApp account you want to link. Each label has its own Control device session.

Check the worker with `hermes whatsapp-control status`. If it is stopped, run `hermes whatsapp-control serve` in a terminal to start Control independently. Use `hermes whatsapp-control pair LABEL` to link another account.

To authorize commands from an existing Hermes WhatsApp DM, run `hermes whatsapp-control setup --owner OWNER_NUMBER` with the sender's international number. Pairing and owner authorization use only Control's own data.
