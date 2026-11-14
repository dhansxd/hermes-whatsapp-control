import { createDecipheriv, createHmac, randomUUID, timingSafeEqual } from 'node:crypto';
import { chmod, createWriteStream, lstat, mkdir, readdir, rm, rmSync, unlink } from 'node:fs';
import { promisify } from 'node:util';
import path from 'node:path';
import readline from 'node:readline';
import { DatabaseSync } from 'node:sqlite';
import { Readable, Transform } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import makeWASocket, {
  Browsers,
  BufferJSON,
  DisconnectReason,
  getMediaKeys,
  initAuthCreds,
  jidNormalizedUser,
  proto,
} from 'baileys';
import pino from 'pino';
import qrcode from 'qrcode-terminal';

const runtimePath = process.argv[2];
if (!runtimePath || !path.isAbsolute(runtimePath)) {
  throw new Error('Expected an absolute private runtime directory');
}
process.umask(0o077);
const dataDir = path.normalize(runtimePath);
const createDirectory = promisify(mkdir);
const fileInfo = promisify(lstat);
const setMode = promisify(chmod);
const removeFile = promisify(unlink);
const listFiles = promisify(readdir);
const removeTree = promisify(rm);
const mediaDir = path.join(dataDir, 'media');
const scratchDir = path.join(dataDir, 'scratch');
const downloadedFilename = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\.(jpg|png|webp|ogg|bin)$/;
await createDirectory(dataDir, { recursive: true, mode: 0o700 });
await createDirectory(mediaDir, { mode: 0o700 }).catch((error) => {
  if (error.code !== 'EEXIST') throw error;
});
for (const directory of [dataDir, mediaDir]) {
  if (!(await fileInfo(directory)).isDirectory()) throw new Error('Expected a private runtime directory');
  await setMode(directory, 0o700);
}
for (const filename of await listFiles(mediaDir)) {
  if (downloadedFilename.test(filename)) await removeFile(path.join(mediaDir, filename));
}
// The controller owns a per-profile lock. Reclaim only the plugin's scratch directory.
await removeTree(scratchDir, { recursive: true, force: true });
await createDirectory(scratchDir, { mode: 0o700 });
process.env.TMPDIR = scratchDir;
const databasePath = path.join(dataDir, 'transport.sqlite3');
const existingDatabase = await fileInfo(databasePath).catch((error) => {
  if (error.code !== 'ENOENT') throw error;
});
if (existingDatabase && !existingDatabase.isFile()) throw new Error('Invalid transport database');
const db = new DatabaseSync(databasePath);
await setMode(databasePath, 0o600);
db.exec(`
  PRAGMA journal_mode = WAL;
  PRAGMA busy_timeout = 3000;
  PRAGMA secure_delete = ON;
  CREATE TABLE IF NOT EXISTS auth (
    account TEXT NOT NULL,
    kind TEXT NOT NULL,
    id TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (account, kind, id)
  );
  CREATE TABLE IF NOT EXISTS contacts (
    account TEXT NOT NULL,
    id TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (account, id)
  );
`);
const getKey = db.prepare('SELECT value FROM auth WHERE account = ? AND kind = ? AND id = ?');
const putKey = db.prepare(`
  INSERT INTO auth VALUES (?, ?, ?, ?)
  ON CONFLICT (account, kind, id) DO UPDATE SET value = excluded.value
`);
const dropKey = db.prepare('DELETE FROM auth WHERE account = ? AND kind = ? AND id = ?');
const dropAuth = db.prepare('DELETE FROM auth WHERE account = ?');
const getContact = db.prepare('SELECT value FROM contacts WHERE account = ? AND id = ?');
const listContacts = db.prepare('SELECT value FROM contacts WHERE account = ? ORDER BY id');
const putContact = db.prepare(`
  INSERT INTO contacts VALUES (?, ?, ?)
  ON CONFLICT (account, id) DO UPDATE SET value = excluded.value
`);
const dropContacts = db.prepare('DELETE FROM contacts WHERE account = ?');
const sockets = new Map();
const logger = pino({ level: 'silent' });
const maxMediaBytes = 15 * 1024 * 1024;
const maxRecentMedia = 100;
const mediaMaxAgeMs = 10 * 60 * 1000;
const historyTypes = proto.HistorySync.HistorySyncType;
const contactHistory = new Set([
  historyTypes.INITIAL_BOOTSTRAP, historyTypes.RECENT, historyTypes.NON_BLOCKING_DATA,
]);
let shuttingDown = false;

function transaction(write) {
  db.exec('BEGIN IMMEDIATE');
  try {
    write();
    db.exec('COMMIT');
  } catch (error) {
    db.exec('ROLLBACK');
    throw error;
  }
}

function decode(row) {
  return row ? JSON.parse(row.value, BufferJSON.reviver) : undefined;
}

function authState(account, isCurrent) {
  const creds = decode(getKey.get(account, 'creds', 'current')) ?? initAuthCreds();
  return {
    creds,
    keys: {
      async get(type, ids) {
        const result = Object.create(null);
        if (!isCurrent()) return result;
        for (const id of ids) {
          let value = decode(getKey.get(account, type, id));
          if (value && type === 'app-state-sync-key') {
            value = proto.Message.AppStateSyncKeyData.fromObject(value);
          }
          result[id] = value;
        }
        return result;
      },
      async set(data) {
        if (!isCurrent()) return;
        transaction(() => {
          for (const [type, values] of Object.entries(data)) {
            for (const [id, value] of Object.entries(values)) {
              if (value == null) dropKey.run(account, type, id);
              else putKey.run(account, type, id, JSON.stringify(value, BufferJSON.replacer));
            }
          }
        });
      },
    },
  };
}

function normalized(value, fallback = '') {
  if (typeof value !== 'string' || !value) return fallback;
  return jidNormalizedUser(value) || fallback;
}

function jid(value, domain) {
  const id = typeof value === 'string' && /^\d{5,20}$/.test(value)
    ? `${value}@s.whatsapp.net`
    : value;
  if (typeof id !== 'string' || !/^\d{1,24}(?:-\d{1,24})?@(s\.whatsapp\.net|lid|g\.us)$/.test(id)) {
    throw new Error('Expected a WhatsApp number or JID');
  }
  if (domain && (id.endsWith('@g.us') ? 'group' : 'user') !== domain) {
    throw new Error(`Expected a WhatsApp ${domain} address`);
  }
  return id;
}

function jids(values, domain = 'user') {
  if (!Array.isArray(values) || !values.length) throw new Error('Expected at least one destination');
  return [...new Set(values.map((value) => jid(value, domain)))];
}

function identity(user) {
  if (!user?.id) return null;
  const id = normalized(user.id);
  return {
    id,
    lid: normalized(user.lid, id.endsWith('@lid') ? id : ''),
    phone: normalized(user.phoneNumber, id.endsWith('@s.whatsapp.net') ? id : ''),
    name: typeof user.name === 'string' ? user.name : '',
  };
}

function output(value) {
  if (!shuttingDown) process.stdout.write(`${JSON.stringify(value)}\n`);
}

function accountStatus(entry) {
  return { status: entry.status, identity: entry.identity };
}

function publishStatus(entry, status, code = null) {
  entry.status = status;
  output({ event: 'connection', account: entry.account, ...accountStatus(entry), code });
}

function connectionError(message, code) {
  return Object.assign(new Error(message), { code });
}

function boundSocket(entry, socket) {
  return sockets.get(entry.account) === entry && entry.socket === socket;
}

function settle(entry, error) {
  clearTimeout(entry.deadline);
  const pending = entry.pending;
  entry.pending = null;
  entry.ready = null;
  if (!pending) return;
  if (error) pending.reject(error);
  else pending.resolve(accountStatus(entry));
}

function closeEntry(entry, error) {
  clearTimeout(entry.reconnect);
  const socket = entry.socket;
  entry.socket = null;
  entry.authGeneration = null;
  sockets.delete(entry.account);
  settle(entry, error);
  if (socket) void socket.end(undefined).catch(() => {});
}

function updateContacts(account, changes, confirmed = false) {
  if (!changes?.length) return;
  transaction(() => {
    for (const change of changes) {
      const id = normalized(change.id);
      if (!id.endsWith('@lid') && !id.endsWith('@s.whatsapp.net')) continue;
      const old = decode(getContact.get(account, id));
      const contact = {
        id,
        lid: normalized(change.lid, old?.lid ?? (id.endsWith('@lid') ? id : '')),
        phone: normalized(change.phoneNumber, old?.phone ?? (id.endsWith('@s.whatsapp.net') ? id : '')),
        name: typeof change.name === 'string' ? change.name : (old?.name ?? ''),
        confirmed: confirmed || Boolean(old?.confirmed),
      };
      putContact.run(account, id, JSON.stringify(contact));
    }
  });
}

function chatContent(message) {
  let content = message;
  // Normal disappearing messages still have live chat content. Other wrappers
  // include quoted, edited, view-once, and Status data, which are separate events.
  for (let level = 0; level < 5 && content?.ephemeralMessage; level++) {
    content = content.ephemeralMessage.message;
  }
  return content;
}

function handleMessages(entry, { messages, type, requestId }) {
  for (const message of messages) {
    const key = message.key;
    const chat = normalized(key?.remoteJid);
    const isGroup = chat.endsWith('@g.us');
    if (!key?.id || (!isGroup && !chat.endsWith('@lid') && !chat.endsWith('@s.whatsapp.net'))) continue;
    const content = chatContent(message.message);
    if (!content || content.viewOnceMessage || content.viewOnceMessageV2 || content.viewOnceMessageV2Extension) continue;
    const image = content.imageMessage;
    const audio = content.audioMessage;
    if (image?.viewOnce || audio?.viewOnce) continue;
    const media = image ? { type: 'image', mime: image.mimetype || 'image/jpeg', view_once: false }
      : audio?.ptt ? { type: 'voice', mime: audio.mimetype || 'audio/ogg', view_once: false }
        : null;
    const text = content.conversation ?? content.extendedTextMessage?.text ?? image?.caption ?? '';
    if (!text && !media) continue;
    const sender = normalized(isGroup ? key.participant : key.remoteJid);
    const senderAlt = normalized(isGroup ? key.participantAlt : key.remoteJidAlt);
    const context = content.extendedTextMessage?.contextInfo ?? image?.contextInfo ?? audio?.contextInfo;
    const live = type === 'notify' && !requestId;
    if (media && live && !key.fromMe) {
      const mediaKey = JSON.stringify([chat, key.id]);
      entry.recentMedia.set(mediaKey, { attachment: image ?? audio, media, storedAt: Date.now() });
      if (entry.recentMedia.size > maxRecentMedia) entry.recentMedia.delete(entry.recentMedia.keys().next().value);
    }
    output({
      event: 'message', account: entry.account, chat, id: key.id,
      sender, sender_alt: senderAlt, text, mentions: (context?.mentionedJid ?? []).map((id) => normalized(id)),
      is_group: isGroup, chat_type: isGroup ? 'group' : 'dm', from_me: Boolean(key.fromMe), live, media,
      self_ids: [entry.identity?.id, entry.identity?.lid, entry.identity?.phone].filter(Boolean),
      timestamp: Number(message.messageTimestamp ?? 0),
    });
  }
}

function openSocket(entry) {
  const generation = Symbol();
  entry.authGeneration = generation;
  const auth = authState(entry.account, () => {
    return sockets.get(entry.account) === entry && entry.authGeneration === generation;
  });
  const socket = makeWASocket({
    auth,
    browser: Browsers.macOS('Chrome'),
    logger,
    syncFullHistory: false,
    shouldSyncHistoryMessage: ({ syncType }) => contactHistory.has(syncType),
    markOnlineOnConnect: false,
    getMessage: async () => undefined,
  });
  entry.socket = socket;
  socket.ev.on('creds.update', () => {
    if (!boundSocket(entry, socket)) return;
    putKey.run(entry.account, 'creds', 'current', JSON.stringify(auth.creds, BufferJSON.replacer));
  });
  socket.ev.on('lid-mapping.update', ({ lid, pn }) => {
    if (!boundSocket(entry, socket)) return;
    updateContacts(entry.account, [{ id: lid, phoneNumber: pn }, { id: pn, lid }]);
  });
  socket.ev.on('contacts.upsert', (contacts) => {
    if (boundSocket(entry, socket)) updateContacts(entry.account, contacts, true);
  });
  socket.ev.on('contacts.update', (contacts) => {
    if (boundSocket(entry, socket)) updateContacts(entry.account, contacts);
  });
  socket.ev.on('messaging-history.set', ({ contacts }) => {
    if (boundSocket(entry, socket)) updateContacts(entry.account, contacts?.filter((contact) => contact.name));
  });
  socket.ev.on('messages.upsert', (data) => {
    if (boundSocket(entry, socket)) handleMessages(entry, data);
  });
  socket.ev.on('connection.update', ({ connection, qr, lastDisconnect }) => {
    if (!boundSocket(entry, socket)) return;
    if (qr && entry.pairing) {
      publishStatus(entry, 'pairing');
      qrcode.generate(qr, { small: true }, (terminal) => output({ event: 'qr', account: entry.account, terminal }));
    }
    if (connection === 'open') {
      entry.identity = identity(socket.user ?? auth.creds.me);
      if (!entry.identity?.id) {
        publishStatus(entry, 'disconnected', 'identity_unavailable');
        closeEntry(entry, connectionError('WhatsApp did not provide the paired account identity', 'identity_unavailable'));
        return;
      }
      entry.pairing = false;
      entry.failures = 0;
      publishStatus(entry, 'connected');
      settle(entry);
    }
    if (connection !== 'close') return;
    entry.socket = null;
    entry.authGeneration = null;
    const code = lastDisconnect?.error?.output?.statusCode;
    if (entry.loggingOut) return;
    if (code === DisconnectReason.loggedOut || code === DisconnectReason.connectionReplaced
        || code === DisconnectReason.badSession || code === DisconnectReason.multideviceMismatch) {
      publishStatus(entry, 'disconnected', code);
      closeEntry(entry, connectionError('WhatsApp session is unavailable. Check Linked Devices and pair again if needed.', 'session_unavailable'));
      return;
    }
    if (!entry.pairing && !auth.creds.me?.id) {
      publishStatus(entry, 'unpaired');
      closeEntry(entry, connectionError('Pair this account before connecting', 'unpaired'));
      return;
    }
    publishStatus(entry, 'reconnecting', code);
    const delay = code === DisconnectReason.restartRequired ? 0 : Math.min(30_000, 1_000 * 2 ** Math.min(entry.failures++, 5));
    entry.reconnect = setTimeout(() => {
      if (sockets.get(entry.account) !== entry) return;
      try {
        openSocket(entry);
      } catch {
        publishStatus(entry, 'disconnected', 'connection_failed');
        closeEntry(entry, connectionError('Could not reconnect to WhatsApp', 'connection_failed'));
      }
    }, delay);
  });
}

async function connect(account, pairing = false) {
  const current = sockets.get(account);
  if (current?.status === 'connected') return accountStatus(current);
  if (current) return current.ready ?? accountStatus(current);
  const saved = decode(getKey.get(account, 'creds', 'current'));
  if (!pairing && !saved?.me?.id) throw connectionError('Pair this account before connecting', 'unpaired');
  const entry = {
    account, status: 'connecting', identity: identity(saved?.me), pairing,
    recentMedia: new Map(), socket: null, failures: 0,
  };
  sockets.set(account, entry);
  const ready = new Promise((resolve, reject) => { entry.pending = { resolve, reject }; });
  entry.ready = ready;
  entry.deadline = setTimeout(() => {
    publishStatus(entry, 'disconnected', 'timeout');
    closeEntry(entry, connectionError('Timed out connecting to WhatsApp', 'timeout'));
  }, pairing ? 120_000 : 35_000);
  try {
    openSocket(entry);
  } catch {
    closeEntry(entry, connectionError('Could not open WhatsApp connection', 'connection_failed'));
  }
  return ready;
}

async function localMedia(args) {
  if (typeof args.path !== 'string' || !path.isAbsolute(args.path)) throw new Error('Expected an absolute attachment path');
  if (!(await fileInfo(args.path)).isFile()) throw new Error('Expected a regular attachment file');
  const source = { url: args.path };
  const mime = typeof args.mime === 'string' ? args.mime : undefined;
  const caption = typeof args.caption === 'string' ? args.caption : undefined;
  switch (args.type) {
    case 'image': return { image: source, caption, mimetype: mime };
    // Baileys shells out to ffmpeg for video thumbnails using an unquoted path.
    // Supply an explicit (empty) thumbnail and let WhatsApp render the preview.
    case 'video': return { video: source, caption, mimetype: mime, jpegThumbnail: Buffer.alloc(0) };
    case 'voice': return { audio: source, mimetype: 'audio/ogg; codecs=opus', ptt: true };
    case 'audio': return { audio: source, mimetype: mime || 'audio/mpeg', ptt: Boolean(args.ptt) };
    case 'document':
      return { document: source, mimetype: mime || 'application/octet-stream', fileName: path.basename(args.filename || args.path), caption };
    default: throw new Error('Unsupported media type');
  }
}

function textArgument(value, label) {
  if (typeof value !== 'string' || !value.trim()) throw new Error(`Expected ${label}`);
  return value;
}

function requireSocket(account) {
  const entry = sockets.get(account);
  if (!entry?.socket || entry.status !== 'connected' || entry.loggingOut || shuttingDown) {
    throw connectionError('WhatsApp account is not connected', 'offline');
  }
  return entry;
}

function groupSummary(group) {
  return {
    id: group.id,
    subject: group.subject,
    description: group.desc ?? '',
    announce: Boolean(group.announce),
    restrict: Boolean(group.restrict),
    participants: (group.participants ?? []).map(({ id, lid, phoneNumber, admin }) => ({
      id, lid, phone: phoneNumber, admin: admin ?? null,
    })),
  };
}

async function download(entry, { chat, id }) {
  const key = JSON.stringify([jid(chat), textArgument(id, 'a message ID')]);
  const cached = entry.recentMedia.get(key);
  if (!cached || Date.now() - cached.storedAt > mediaMaxAgeMs) throw new Error('Incoming media is not available');
  const { media, attachment } = cached;
  // Only fetch from the WhatsApp CDN. Message senders provide attachment metadata.
  let mediaUrl;
  if (typeof attachment.directPath === 'string' && /^\/(?![\/\\])[^\\\s]*$/.test(attachment.directPath)) {
    mediaUrl = new URL(attachment.directPath, 'https://mmg.whatsapp.net');
  } else if (attachment.url) {
    mediaUrl = new URL(attachment.url);
  }
  if (!mediaUrl || mediaUrl.protocol !== 'https:' || !mediaUrl.hostname.endsWith('.whatsapp.net')
      || mediaUrl.username || mediaUrl.password || mediaUrl.port) {
    throw new Error('Invalid WhatsApp attachment location');
  }
  if (Number(attachment.fileLength) > maxMediaBytes) throw new Error('Incoming media is too large');
  const extensions = { 'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp', 'audio/ogg': '.ogg' };
  const filename = path.join(mediaDir, randomUUID() + (extensions[media.mime.split(';')[0]] || '.bin'));
  const socket = entry.socket;
  const signal = AbortSignal.timeout(30_000);
  let size = 0;
  let total = 0;
  const macLength = 10;
  let tail = Buffer.alloc(0);
  const { iv, cipherKey, macKey } = await getMediaKeys(attachment.mediaKey, media.type === 'voice' ? 'audio' : 'image');
  const verifier = createHmac('sha256', macKey).update(iv);
  const cipher = createDecipheriv('aes-256-cbc', cipherKey, iv);
  const decrypt = new Transform({
    transform(chunk, _encoding, done) {
      total += chunk.length;
      if (total > maxMediaBytes + 16 + macLength) {
        done(new Error('Incoming media is too large'));
        return;
      }
      const data = Buffer.concat([tail, chunk]);
      const end = Math.max(0, data.length - macLength);
      tail = data.subarray(end);
      try {
        const encrypted = data.subarray(0, end);
        verifier.update(encrypted);
        const clear = cipher.update(encrypted);
        size += clear.length;
        done(null, clear);
      } catch (error) {
        done(error);
      }
    },
    flush(done) {
      try {
        const expected = verifier.digest().subarray(0, macLength);
        if (tail.length !== macLength || !timingSafeEqual(expected, tail)) {
          throw new Error('Incoming media failed integrity verification');
        }
        const clear = cipher.final();
        size += clear.length;
        if (size > maxMediaBytes) throw new Error('Incoming media is too large');
        done(null, clear);
      } catch (error) {
        done(error);
      }
    },
  });
  try {
    const response = await fetch(mediaUrl, {
      signal, redirect: 'error', headers: { Origin: 'https://web.whatsapp.com' },
    });
    if (!response.ok || !response.body) {
      await response.body?.cancel();
      throw new Error('Incoming media is not available');
    }
    await pipeline(Readable.fromWeb(response.body), decrypt, createWriteStream(filename, { flags: 'wx', mode: 0o600 }), { signal });
    if (!size || !boundSocket(entry, socket)) throw new Error('Incoming media is no longer available');
    return { path: filename, ...media };
  } catch (error) {
    await removeFile(filename).catch(() => {});
    throw error;
  }
}

async function send(entry, chat, content, messageId, options = {}) {
  if (messageId != null && (typeof messageId !== 'string' || !/^[A-Za-z0-9_-]{8,80}$/.test(messageId))) {
    throw new Error('Invalid message ID');
  }
  if (requireSocket(entry.account) !== entry) throw connectionError('WhatsApp connection changed', 'offline');
  if (messageId) options = { ...options, messageId };
  let sent;
  try {
    sent = await entry.socket.sendMessage(chat, content, options);
  } catch (error) {
    const status = Number(error.output?.statusCode);
    if ([400, 401, 403, 404, 405, 413, 415, 429].includes(status)) throw error;
    throw connectionError('WhatsApp did not confirm the send result', 'unknown');
  }
  if (!sent?.key?.id) throw connectionError('WhatsApp did not return a message ID', 'unknown');
  return { message_id: sent.key.id };
}

async function execute({ op, account, args = {} }) {
  if (op === 'ping') return { ready: true };
  if (typeof account !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(account)) {
    throw new Error('Invalid account identifier');
  }
  if (op === 'pair' || op === 'connect') return connect(account, op === 'pair');
  if (op === 'status') {
    const entry = sockets.get(account);
    if (entry) return accountStatus(entry);
    const saved = identity(decode(getKey.get(account, 'creds', 'current'))?.me);
    return { status: saved ? 'disconnected' : 'unpaired', identity: saved };
  }
  if (op === 'disconnect') {
    const entry = sockets.get(account);
    if (entry) closeEntry(entry, connectionError('WhatsApp connection stopped', 'offline'));
    return { status: 'disconnected' };
  }
  if (op === 'remove_account') {
    if (sockets.has(account)) throw new Error('Disconnect this account before removing local data');
    transaction(() => { dropAuth.run(account); dropContacts.run(account); });
    db.exec('PRAGMA wal_checkpoint(TRUNCATE)');
    return { removed: true };
  }
  if (op === 'discard_media') {
    if (typeof args.path !== 'string' || path.dirname(args.path) !== mediaDir
        || !downloadedFilename.test(path.basename(args.path))) throw new Error('Invalid temporary media path');
    await removeFile(args.path).catch((error) => { if (error.code !== 'ENOENT') throw error; });
    return { removed: true };
  }
  if (op === 'contacts') {
    const contacts = new Map();
    const own = sockets.get(account)?.identity ?? identity(decode(getKey.get(account, 'creds', 'current'))?.me);
    const ownIds = new Set([own?.id, own?.phone, own?.lid].filter(Boolean));
    for (const row of listContacts.all(account)) {
      const contact = decode(row);
      if ((!contact.confirmed && !contact.name) || [contact.id, contact.phone, contact.lid].some((id) => ownIds.has(id))) continue;
      const key = contact.phone || contact.id;
      if (!contacts.has(key) || contact.name) {
        const { confirmed: _confirmed, ...publicContact } = contact;
        contacts.set(key, publicContact);
      }
    }
    return [...contacts.values()];
  }
  if (op === 'logout') {
    const entry = requireSocket(account);
    entry.loggingOut = true;
    try {
      await entry.socket.logout();
      return { local_disconnected: true, unlink_requested: true, remote_unlink_confirmed: false };
    } finally {
      closeEntry(entry, connectionError('WhatsApp connection stopped', 'offline'));
    }
  }
  const entry = requireSocket(account);
  const socket = entry.socket;
  switch (op) {
    case 'send_text':
      return send(entry, jid(args.chat), { text: textArgument(args.text, 'message text') }, args.message_id);
    case 'send_media':
      return send(entry, jid(args.chat), await localMedia(args), args.message_id);
    case 'post_status': {
      const recipients = jids(args.audience);
      const content = args.type === 'text'
        ? { text: textArgument(args.text, 'Status text') }
        : await localMedia(args);
      if (!['text', 'image', 'video'].includes(args.type)) throw new Error('Unsupported Status media type');
      return send(entry, 'status@broadcast', content, args.message_id, {
        broadcast: true, statusJidList: recipients, backgroundColor: '#303030', font: 0,
      });
    }
    case 'group_list':
      return Object.values(await socket.groupFetchAllParticipating()).map(groupSummary);
    case 'group_metadata':
      return groupSummary(await socket.groupMetadata(jid(args.chat, 'group')));
    case 'group_create':
      return groupSummary(await socket.groupCreate(
        textArgument(args.subject, 'a group subject'),
        Array.isArray(args.participants) && !args.participants.length ? [] : jids(args.participants),
      ));
    case 'group_members': {
      if (!['add', 'remove', 'promote', 'demote'].includes(args.action)) throw new Error('Unsupported participant action');
      const changes = await socket.groupParticipantsUpdate(jid(args.chat, 'group'), jids(args.participants), args.action);
      return changes.map((change) => ({ id: change.jid, status: change.status }));
    }
    case 'group_settings': {
      const chat = jid(args.chat, 'group');
      const subject = args.subject === undefined ? undefined : textArgument(args.subject, 'a group subject');
      if ((args.description !== undefined && typeof args.description !== 'string')
          || (args.announce !== undefined && typeof args.announce !== 'boolean')
          || (args.restrict !== undefined && typeof args.restrict !== 'boolean')) {
        throw new Error('Invalid group setting value');
      }
      const updated = [];
      const apply = async (field, operation) => {
        if (requireSocket(account).socket !== socket) throw connectionError('WhatsApp connection changed', 'offline');
        await operation();
        updated.push(field);
      };
      try {
        if (subject !== undefined) await apply('subject', () => socket.groupUpdateSubject(chat, subject));
        if (typeof args.description === 'string') await apply('description', () => socket.groupUpdateDescription(chat, args.description));
        if (typeof args.announce === 'boolean') await apply('announce', () => socket.groupSettingUpdate(chat, args.announce ? 'announcement' : 'not_announcement'));
        if (typeof args.restrict === 'boolean') await apply('restrict', () => socket.groupSettingUpdate(chat, args.restrict ? 'locked' : 'unlocked'));
      } catch (error) {
        if (!updated.length) throw error;
        return { updated, incomplete: true };
      }
      if (!updated.length) throw new Error('Expected at least one group setting');
      return { updated };
    }
    case 'download_media': return download(entry, args);
    default: throw new Error('Unsupported bridge operation');
  }
}

const exposedErrors = new Set([
  'Expected an absolute attachment path', 'Expected a regular attachment file', 'Invalid account identifier',
  'Invalid message ID', 'Invalid temporary media path', 'Unsupported bridge operation', 'Unsupported media type',
  'Unsupported Status media type', 'Unsupported participant action', 'Incoming media is not available',
  'Incoming media is too large', 'Incoming media is no longer available',
  'Disconnect this account before removing local data', 'Expected a WhatsApp number or JID',
  'Expected a WhatsApp user address', 'Expected a WhatsApp group address', 'Expected at least one destination',
  'Expected at least one group setting', 'Expected a message ID', 'Expected message text', 'Expected Status text',
  'Expected a group subject',
  'Invalid group setting value', 'Invalid WhatsApp attachment location',
  'Incoming media failed integrity verification',
]);

const input = readline.createInterface({ input: process.stdin });
input.on('line', async (line) => {
  let request;
  try {
    request = JSON.parse(line);
    if (request?.id == null) return;
    const result = await execute(request);
    output({ id: request.id, ok: true, result });
  } catch (error) {
    if (request?.id == null) return;
    const safeCode = ['offline', 'unpaired', 'timeout', 'connection_failed', 'session_unavailable', 'identity_unavailable', 'unknown'].includes(error.code);
    const safeMessage = safeCode || exposedErrors.has(error.message);
    const status = Number(error.output?.statusCode);
    const code = safeCode ? error.code : status >= 400 && status < 600 ? String(status) : 'operation_failed';
    output({ id: request.id, ok: false, error: safeMessage ? error.message : 'WhatsApp operation failed', code });
  }
});

function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  for (const entry of sockets.values()) closeEntry(entry, connectionError('WhatsApp bridge stopped', 'offline'));
  db.close();
  try {
    rmSync(scratchDir, { recursive: true, force: true });
  } catch {
    // A killed process can leave scratch behind. The next start reclaims it.
  }
  process.exit(0);
}
input.on('close', shutdown);
process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
