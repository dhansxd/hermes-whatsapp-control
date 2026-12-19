# WhatsApp Control for Hermes Agent

Manage separately paired WhatsApp accounts from Hermes and configure an optional chatbot per account. From any Hermes session with access to `whatsapp_control`, select one or more accounts by name to send text or files to contacts or groups, publish text, photo, video, or voice Status, or create and administer groups. Guest replies use the chatbot's own instructions and recent context from the current chat. Guest model calls have no tools or owner memory.

This is a development candidate. Review the compatibility and phone test checklist before using it with production accounts. The plugin uses [Baileys](https://github.com/WhiskeySockets/Baileys), an unofficial WhatsApp Web library. WhatsApp may change or restrict this connection. Pair accounts you are authorized to manage and message people who expect to hear from you. [WhatsApp Messaging Guidelines](https://www.whatsapp.com/legal/messaging-guidelines)

## Project direction

This repository owns WhatsApp Control. Calling is developed and released as a separate plugin. Control manages accounts linked to the active Hermes profile. The owner can send or reply on request, manage chats and groups, and publish Status.

- Control shows each account's display name and stable ID. Each QR creates a separate WhatsApp linked device with its own credentials in the active Hermes profile's Control data directory. Pairing, repair, unlink and purge apply only to Control devices. A phone number already used by the built-in WhatsApp gateway can scan a Control QR just like any other number.
- The built-in WhatsApp gateway keeps its own session, access settings and reply policy. Control works with that gateway configured or unconfigured. WhatsApp synchronizes account activity between linked devices, so if you explicitly enable automatic replies in both clients for the same chat, both clients may answer.
- Automatic guest replies are off by default. DM and group policies are separate. The owner can turn replies on for selected contacts, open them to everyone, or turn replies off for a specific contact. The guest chatbot has no owner tools or private owner memory. Optional sales settings let Control look up selected products and deliver invoices or purchased goods to the buyer’s DM.
- When the owner types a reply directly in a WhatsApp DM, Control starts a 30-minute pause for that account and chat. Another manual reply restarts the timer. Only fresh eligible messages can trigger an automatic reply after expiry. This builds on Control's existing pause logic.

The [implementation plan](docs/superpowers/plans/2026-12-03-whatsapp-control.md) records the comparison commits, acceptance scenarios, and remaining linked-device checks.

## Install and pair

Use Hermes Agent 0.23.1 or later for natural-language owner commands from a WhatsApp DM. Hermes 0.22.7 or later can run the local CLI, service, and guest chatbot. Use a Hermes profile with `plugins.isolation: in_process`, Node.js 22.13 or later with npm, and one available Linked Devices slot on each account you plan to pair. [Hermes 0.23.1 sender context](https://github.com/NousResearch/hermes-agent/blob/v0.23.1/gateway/session_context.py)

Install from GitHub in your existing Hermes profile and accept the Node dependency prompt. To pin a reviewed commit, add `--ref FULL_COMMIT_SHA` to the install command. See [installing plugins in Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins#managing-plugins) and the [sales test results](docs/superpowers/plans/2026-12-19-sales-delivery.md).

```sh
hermes plugins install dhansxd/hermes-whatsapp-control --enable
hermes whatsapp-control setup --account "Toko Utama"
```

The plugin bundles the [WhatsApp Control skill](skills/whatsapp-control/SKILL.md). Hermes lists it as `hermes-whatsapp-control:whatsapp-control` when the plugin is enabled. Installing or updating the plugin brings the matching guide. Disabling or removing the plugin also removes the guide from discovery. No separate skill installation or copy in your profile is needed.

Scan the setup QR from the account you want to control in **WhatsApp → Settings → Linked Devices → Link a Device**. Run `hermes whatsapp-control pair "Cabang"` for another account. Each pairing terminal identifies the account for its QR. WhatsApp's linked-device limit applies to each account. [WhatsApp Linked Devices](https://faq.whatsapp.com/378279804439436/)

## Where to give commands

Use the current Hermes conversation in the terminal, desktop or mobile app, Telegram, Discord or another channel where Hermes offers `whatsapp_control`. The same profile shares the same linked accounts across clients. The result returns to the requesting conversation. For example, from Telegram ask “Show the WhatsApp accounts in this profile” or “Send ‘Ready’ to Rina on WhatsApp from Toko Utama in two hours.” Switching clients requires no extra QR.

Hermes controls access to the tool on those channels. Anyone granted tool access there can manage the profile's WhatsApp accounts. The bundled `whatsapp-control` skill explains how to select the account and recipient. Incoming customer chats handled by the Control chatbot have no tool access.

For commands arriving through the built-in Hermes WhatsApp gateway, run `hermes whatsapp-control setup --owner OWNER_NUMBER` using the sender's international number. You can also pass `--owner` during the first setup. The optional `--owner-chat` identifies an exact owner DM. This setting applies to WhatsApp commands and the destination of owner alerts. Other Hermes channels need no WhatsApp owner number. The gateway keeps its existing settings and device session. Existing owner and account configurations carry over. Control ignores the former `--command-account` setting. If a contact should stay silent on an account, use that account's reply policy.

Use `hermes whatsapp-control status` to check the worker. A running Hermes gateway can host Control under its own adapter, `whatsapp_control`. For standalone use, run `hermes whatsapp-control serve` in a terminal while the Control worker is stopped. This starts only Control. When you use the native plugin manager, follow Hermes's reload instructions for the installed version.

Other examples include “Post a text Status from Toko Utama and share it with these two contacts,” or “Make Toko Utama my default account and turn off its group replies.” Hermes interprets your request and Control executes the tool call in that turn. With one linked account, Control uses and shows it as the default automatically. After linking a second account, you can name the sender in a request or set a default. Ask Hermes to rename an account to update its display name while keeping the linked device, settings and history. A request to send to all contacts uses the contacts synced for the selected accounts and reports the size of that selection in the result. Group changes follow the account's WhatsApp admin permissions. Open a new Hermes conversation if the tool list has not refreshed.

Voice Status takes a selected local mono Ogg/Opus file and an audience. “All contacts” and group sends use explicit recipients resolved in the selected account. WhatsApp's native saved broadcast lists are outside that workflow. [Baileys Status support](https://github.com/WhiskeySockets/Baileys/blob/v7.0.0-rc14/README.md#broadcast-lists--stories)

“All contacts” includes contacts confirmed as saved by the companion's contact sync. Contacts recorded by older versions remain available for explicit selection and rejoin “all contacts” when a new named contact sync confirms them. Names seen only in chat history also remain available for explicit selection. The companion can receive an incomplete roster, and the current Baileys release does not expose a reliable contact-deletion event. Select recipients explicitly if the synced roster may be stale.

You can ask Hermes to reply to a particular recent message with a native WhatsApp quote in a DM or group. The message must still be in the recent-message cache for the chosen account and chat. Use the address shown with that cached message. You can ask Hermes to forward a recent message from a named chat and account. The connected companion keeps a short in-memory window of messages available for forwarding and photo quotes. Message data from other accounts and chats cannot stand in for the selected original. View-once media is skipped.

Ask Hermes for the status of a previous operation or to retry it. The operation ID keeps the same accounts and destinations during retries. For a send, `accepted` means WhatsApp acknowledged the request at the server. Recipient visibility is checked separately. A retry skips accepted destinations and ambiguous actions, and resumes destinations that had definitely failed or never started. A repeated request with an unresolved receipt points back to the original operation. For an all-contact operation created before saved-contact verification, check the original receipt and select recipients in a new request. Group creation is settled only when WhatsApp returns the exact response for that creation request, including the group ID.

When one owner turn repeats a send to the same account and recipient, `duplicate` points to the original operation and shows its current receipt. Matching phone and LID addresses requires an unambiguous pair in the sending account's synced contacts.

While a send is unconfirmed, a later request with the same verified recipient and content points to the original operation. Unlinking one account removes its data from that operation. The operation ID still shows receipts for accounts that remain linked, and retries stay within those accounts and their originally selected recipients. If an older version already removed the plan, the surviving receipts can still be checked by operation ID.

While the gateway is running, temporary disconnects are retried using the existing linked device and the last WhatsApp Web version that connected for that account. A version rejection triggers a new lookup. `hermes whatsapp-control status` shows each account's connection state and any disconnect code. If WhatsApp logs out the device or requires pairing again, run `hermes whatsapp-control repair "Toko Utama"` and scan the QR from the same account. Repair keeps the name, chatbot settings, and history and verifies the identity before replacing the pairing.

## Chatbot behavior

Ordinary chatbot replies use text even when a saved policy previously selected voice output. An enabled store can also send a payment QR or a purchased file. Owner actions can still send media and publish Voice Status.

Ask Hermes to enable or disable automatic DM replies for one contact. Turning on one contact when DMs are off starts an allowlist for that contact alone. Changes to a contact’s DM replies leave group policy and other linked accounts intact. You can still ask Hermes to reply manually to a contact whose automatic replies are off.

You can give one linked account permission to reply to a contact for a limited time. For example, “Di akun shop, balas Rina selama tiga jam” starts a three-hour window when you send the command. “Mulai dua hari lagi, balas Rina selama lima hari” starts 48 hours after you send it and ends 120 hours after that. “Mulai besok” means 24 hours from the command. A start without a duration stays in effect until you change it. If you just say “hari ini saja”, specify how long you want replies to run.

The window uses elapsed time. Control uses the timestamp Hermes assigned to the original user message. For WhatsApp commands it uses the original WhatsApp send time. When that time is unavailable, the owner can send the command again. Processing delays, retries, midnight and worker restarts keep the original deadline. Only new DMs sent within the window qualify. After it ends, automatic replies to that contact stay off, including on an account that replies to everyone. You can ask Hermes to enable the contact again.

DM and group replies start disabled. Set each account's instructions for a personal auto-reply, community FAQ, or store chatbot. DMs and groups can each be set to `off`, `allowlist`, or `all`. The chatbot excludes configured owner identities. Every automatic group reply requires an actual WhatsApp mention of that receiving account, even after a quoted ad or earlier mention. Eligible DMs and group mentions receive replies regardless of topic. A direct request to speak to a person follows the human handoff rule.

On a number shared with the built-in Hermes gateway, Control yields conversations handled by that profile's native WhatsApp account. It leaves the native gateway's permissions and pairing behavior intact. Check `status` for warnings. A different linked number retains its own settings.

By default, when you reply directly from the linked WhatsApp account in a DM, Control pauses that account and chat for 30 minutes from the latest manual reply. The chatbot also recognizes a DM sender asking to speak to a human and pauses it for the duration configured in `handoff_seconds`. You can ask Hermes to show active pauses, pause or extend one, or resume early. New eligible messages can receive replies after the pause ends. [Hermes Plugin LLM API](https://hermes-agent.nousresearch.com/docs/developer-guide/plugin-llm-access)

### Layanan pelanggan dan iklan

Lihat [panduan perintah DM untuk delapan fitur Control](docs/layanan-pelanggan.md). Pemilik bisa mengatur pengambilalihan, ritme balasan, profil gaya, antrean, produk, iklan, tindak lanjut dan rekap. Pemantauan pelanggan dan laporan harian dimulai hanya saat dipilih.

### Penjualan

Lihat [contoh perintah toko dan format integrasi](docs/penjualan.md). Pilih katalog privat atau bersama, harga per akun, sumber stok, cara bayar dan aturan pembelian. Chatbot bisa membaca data siap pakai atau menunggu Dyra memeriksa sumber pilihan pemilik, termasuk catatan percakapan. Hanya informasi publik masuk ke percakapan pelanggan. Dyra menangani pesanan, bukti pembayaran dan penyiapan barang. Control meneruskan hasil ke DM pemesan lewat akun asal. Pemilik memilih pembaruan manual atau otomatis. Uji transaksi memakai simulasi.

### Persona chatbot

Dalam satu perintah, kamu bisa menetapkan instruksi untuk Rina di Toko Utama dan Budi di Cabang. Hermes memilih kontak dari daftar masing-masing akun. Pilihan per akun juga berlaku untuk izin balas DM, jadwal balasan dan daftar DM atau grup yang boleh dibalas.

Atur gaya balasan dari sesi Hermes yang sedang kamu gunakan. Pilih satu atau beberapa kontak, satu atau beberapa grup, atau gabungkan keduanya dalam satu perintah. Pengaturan seluruh DM, seluruh grup, dan seluruh akun juga berlaku untuk chat baru.

- “Untuk semua chat, jawab singkat tanpa emoji. Di DM Rina, pakai bahasa Jawa ngoko.”
- “Kalau di grup Toko dan Gudang, jawab sebagai admin yang profesional.”
- “Untuk Dika dan grup Pembeli, pakai persona ini saja. Jawab santai dalam bahasa Indonesia.”
- “Tambahkan ke persona Rina agar selalu menyapa dengan Mbak.”
- “Samakan persona Dika dengan Rina.” Hermes menyalin instruksi yang berlaku saat itu. Perubahan berikutnya pada Rina tidak ikut mengubah Dika.
- “Persona apa yang berlaku untuk Rina?” atau “Hapus persona khusus Rina.”

Chatbot membaca profil gaya yang diterapkan, instruksi akun, lalu jenis chat, lalu chat tertentu. Arahan yang lebih khusus diutamakan jika bertentangan. Di grup Toko, Rina mendapat gaya balasan grup Toko. Menghapus aturan khusus mengembalikan aturan yang lebih umum. Mengatur persona tetap mempertahankan izin balas, jadwal, syarat mention, dan jeda manual.

### Jadwal WhatsApp

Kirim perintah jadwal lewat kanal Hermes mana pun yang menyediakan `whatsapp_control`. Zona waktu mengikuti pengaturan Hermes atau jam sistem Mac jika profil memakai waktu lokal. Waktu relatif dihitung dari waktu perintah asli di Hermes. Untuk perintah lewat WhatsApp, acuannya waktu kirim pesan WhatsApp.

- “Aktifkan chatbot di grup Proyek selama dua jam.” Balasan berhenti saat interval berakhir. Kamu bisa memilih satu atau beberapa grup/kontak, seluruh grup, seluruh DM, atau keduanya.
- “Jeda balasan DM Rina hari ini pukul 19.30 sampai 21.00.” Di akhir jeda, pesan baru mengikuti pengaturan biasa. Jadwal mingguan seperti “Senin sampai Jumat pukul 08.00–17.00” juga bisa dipakai.
- “Besok pukul delapan, teruskan pesan ini ke grup Proyek.” Kirim pesan, media, dan forward bisa dijadwalkan ke chat pilihan, semua kontak tersinkron, semua grup, atau kedua jenis tujuan. Untuk Status, pilih audiens WhatsApp yang akan melihatnya.
- “Dua jam lagi, unggah gambar ini sebagai Status.” Plugin menyimpan salinan lampiran dan mempertahankan akun serta tujuan saat jadwal dibuat. Jadwal dapat dilihat atau dibatalkan melalui Hermes sebelum mulai.

Jadwal balasan berlaku untuk pesan baru. Jika akun sedang menyambung ulang atau gateway mati saat jadwal kirim jatuh tempo, pengiriman yang belum dimulai tetap antre sampai akun terhubung. Akun lain yang sudah terhubung tetap memproses tujuannya. Jika hasil pengiriman belum pasti, Hermes mengecek tanda terima dari operasi yang sama.

Ask Hermes to change ordinary settings in natural language, or run `configure` while the worker is running. This example enables replies to one example number, keeps group replies off, and pauses for an hour on handoff.

```sh
hermes whatsapp-control configure shop '{"dm_mode":"allowlist","dm_allowlist":["15550100100"],"group_mode":"off","instructions":"Answer shop questions using the information I provide.","history_limit":0,"handoff_seconds":3600}'
```

Use group IDs ending in `@g.us` for `group_allowlist`. Use `set_dm_reply` or `dm_contact_replies` to exclude any number from DMs, even before its first message. Use `add_exclude_chats` or `remove_exclude_chats` to adjust individual groups or ignore a sender across DM and group messages. `exclude_chats` replaces that entire list. Legacy settings for optional mentions or model-selected silence no longer apply. By default, the chatbot remembers the last 20 individual messages from its exchanges in the current account and chat. A guest message and its reply count as two. An explicit `history_limit` still takes precedence, up to 100, with `0` disabling history. `handoff_seconds: 0` disables the legacy silent handoff. An explicit `set_handoff` rule can also pause the chatbot and send a closing message.

If you want photos or voice notes to inform the text reply, use `image_enabled` with a compatible model or `voice_enabled` with a local `stt_command` that reads `{input_path}` and prints the transcript. See [the example policy](examples/chatbot-policy.json).

### Chatbot model

In the profile that runs Control, open `hermes model` → **Configure auxiliary models** → **WhatsApp Control Chatbot**. **Auto** follows the profile's main Hermes model. Choose a provider and model to give automatic replies in that profile a separate route. You can choose another model on the same router or use a different provider already configured in Hermes. Owner conversations use the model selected by Hermes for that conversation. [Hermes Plugin LLM Access](https://hermes-agent.nousresearch.com/docs/developer-guide/plugin-llm-access#task-routed-auxiliary-calls)

The picker saves the choice to the profile's `config.yaml`. For a named custom provider such as 9Router, use the registered provider name and the exact model ID or alias available on that router.

```yaml
auxiliary:
  whatsapp_control_chatbot:
    provider: "custom:9router"
    model: "your-model-alias"
```

Use the picker's reset to **Auto** to follow the main model again. Hermes manages credentials and fallback routing. Under some provider failures, Hermes can fall back to the main model even when the chatbot task has a preferred provider. [Hermes auxiliary fallbacks](https://hermes-agent.nousresearch.com/docs/user-guide/features/fallback-providers#auxiliary-task-fallback)

## Stop, disable, and remove

| Operation | Commands and effect |
| --- | --- |
| Stop Control and retain pairing | `hermes whatsapp-control stop`. To run it again independently, use `hermes whatsapp-control serve`. |
| Disable the plugin | `hermes plugins disable hermes-whatsapp-control`. Follow any Hermes gateway restart instruction. |
| Enable again | `hermes plugins enable hermes-whatsapp-control`. Follow the host's reload instructions for the gateway-hosted worker, or start Control with `hermes whatsapp-control serve`. Valid Control sessions reconnect. |
| Remove one linked account | `hermes whatsapp-control unlink "Toko Utama"` while the worker is running. Verify on the handset if remote unlink is unconfirmed. |
| Remove and retain local sessions | `hermes plugins remove hermes-whatsapp-control`. Hermes keeps the plugin's durable data. |
| Remove and purge local sessions | Run `hermes whatsapp-control cleanup --purge` before removing. While Control is running, purge attempts to unlink each companion before deleting local plugin data. |

If purge reports `remote_unlinked: false`, remove the matching companion in **Linked Devices**. [Hermes durable plugin state](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins#store-durable-state) · [Unlink a WhatsApp device](https://faq.whatsapp.com/834124628020911/?helpref=hc_fnav)

For an unpinned install, use `hermes plugins update hermes-whatsapp-control`. For a pinned install, use `hermes plugins install dhansxd/hermes-whatsapp-control --force --ref NEW_FULL_COMMIT_SHA`. Follow Hermes's reload instructions for the gateway-hosted worker. For a standalone worker, run `hermes whatsapp-control serve` from the updated installation after the old worker stops. When upgrading from a version that used a terminal worker, stop that worker once before handing it to the gateway. [Hermes plugin management](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins#managing-plugins)

**Pinned upgrades on Hermes 1.0.6.** A forced replacement of an enabled plugin can skip Node dependencies. If Control fails to start and the installed plugin has no `node_modules`, run `hermes plugins disable hermes-whatsapp-control`, then `hermes plugins install dhansxd/hermes-whatsapp-control --ref NEW_FULL_COMMIT_SHA --force --enable` in an interactive terminal. Accept the Node dependency prompt. Check `hermes whatsapp-control status` after the gateway reloads. This keeps the existing linked device.

The first v0.2.0 start associates an existing transport database with the profile path. Start it in the original profile first. To use a copy at a different path, keep the original pairing with the original profile, purge the copied plugin data, then set up and link a new companion in the copy. Pending v0.1.0 sends have no stored WhatsApp receipt ID and must be checked in WhatsApp before being sent again.

## Data handling

Pairing creates WhatsApp credentials and Signal keys. Session state, account settings, handoff state, and configured chat history live under `plugin-data/hermes-whatsapp-control` in the Hermes profile. Keep that data, QR codes, and account IDs shown by `status` private.

When a store is configured, the profile also contains product and supplier settings, order snapshots, payment references and fulfillment results. Payment evidence goes through a private Hermes task and any configured document reader. The customer chatbot model receives no attachment from this path. The main Hermes profile, its provider and selected tools may process private order data. Keep the profile and backups private. Unlink removes the account’s order data. The shared catalogue and non-reversible transaction reference digests remain.

For commands received over WhatsApp, Control records the owner chat ID, message ID and send time in its profile data. Pending entries survive a gateway restart. When Hermes processes another observed owner message in that chat, Control drops the timing entry for the previously processed message. The timing records contain no message text.

Owner messages follow the normal Hermes conversation and model settings. When chatbot replies are enabled, Hermes sends the chatbot instructions and eligible conversation input to the provider selected for the chatbot task. Image input can include the original attachment. Configured transcription services may receive the incoming recordings. Use synthetic data when reporting failures.

## Verification before release

- Install a pinned candidate in an empty Hermes profile. Link two test accounts and verify Control's owner authorization, Status visibility on a recipient phone, one media send, and group membership changes.
- Test chatbot settings for eligible and ineligible DMs and groups. Verify manual-reply and sender-requested handoff, a new reply after expiry, and text answers informed by configured photo or voice-note input. Test cancellation during downloads and model execution.
- Run install, enable, disable, re-enable, update, and both removal paths during a real session. Verify process state, local files, and the correct companion on the handset.
- Check the exact Git commit, its history, and any release artifacts for QR codes, account data, credentials, message logs, and media. Use synthetic fixtures in CI.

## Hermes compatibility checks

The owner tool binds the incoming request and execution using the documented `turn_id` from `pre_llm_call` and `tool_execution`. Session identity comes through `get_session_env`. The tool uses the current user row in the `pre_llm_call` history and excludes synthetic rows with a `display_kind`. Native clients and other channels use the Hermes session ID and any channel, chat, thread and actor context supplied by Hermes. WhatsApp commands also require the verified owner DM and `platform_message_id`. This uses the current event when Hermes retains the opening message's routing context for a queued turn. Hermes exposes both documented transcript fields in that hook on the versions tested below. Owner actions stop before contacting the worker if the evidence is absent. [Event hooks](https://hermes-agent.nousresearch.com/docs/user-guide/features/hooks#plugin-hooks) · [Transcript metadata](https://hermes-agent.nousresearch.com/docs/developer-guide/session-storage#messages-table) · [Middleware](https://hermes-agent.nousresearch.com/docs/developer-guide/middleware)

Model calls use the plugin LLM API. CI checks runtime imports against a pinned copy of the upstream public API manifest. [Public plugin API](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins/public-api)

The `0.3.1` audit exercised owner commands with synthetic requests on Hermes v0.23.1 and upstream main at commit `422ad186`. The v0.23.1 validator warns about `agent.file_safety.raise_if_read_blocked`, which exists in that release and was added to the public API list afterward. The plugin uses that helper to apply Hermes's read policy before it handles an attachment. If a host does not provide the helper, attachment operations stop before reading the file. [Hermes attachment policy](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins#check-file-paths-and-read-yaml-with-hermess-own-helpers) · [Upstream API change](https://github.com/NousResearch/hermes-agent/commit/978889969477b49129b1bf285a1166fafb74b82b)

Both tested Hermes loaders can log `provides_middleware` as an unknown manifest field. Hermes's validator requires that declaration, and both loaders register and execute the middleware through `register(ctx)`. [Manifest loader](https://github.com/NousResearch/hermes-agent/blob/422ad1861856dd9b80b947fbad9f39d1580f6b41/hermes_cli/plugins_manifest.py) · [Plugin validator](https://github.com/NousResearch/hermes-agent/blob/422ad1861856dd9b80b947fbad9f39d1580f6b41/hermes_cli/plugin_validate.py)

The lockfile includes GPL-3.0 `libsignal` and LGPL-3.0-or-later `libvips` dependencies installed by npm. The repository ships source and a lockfile. Dependency distributions keep their own license terms.

The code in this repository is licensed under the [MIT License](LICENSE). Dependencies and their transitive dependencies retain their own licenses.
