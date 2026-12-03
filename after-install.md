In a local terminal, run `hermes whatsapp-control setup --owner OWNER_NUMBER --command-account HERMES_NUMBER --account personal`. Use international numbers. The owner sends commands to the Hermes bot number. Omit `--command-account` for self-chat on the same number.

Scan the QR in **WhatsApp → Settings → Linked Devices** on the account you want to control. Run the Hermes gateway normally, or run `hermes gateway restart` if it was already running. Check with `hermes whatsapp-control status`. Use `hermes whatsapp-control pair LABEL` for another account.

Keep the stock WhatsApp gateway restricted to the owner and silent to other senders. See the README for account policies and plugin management.
