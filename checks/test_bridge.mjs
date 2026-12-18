import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { cp, mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { createInterface } from 'node:readline';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const fakeBaileys = `
import { EventEmitter } from 'node:events';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { decodeMessageNode, generateWAMessage } from ${JSON.stringify(import.meta.resolve('baileys'))};
export * from ${JSON.stringify(import.meta.resolve('baileys'))};
const first = '15550100101@s.whatsapp.net';
const second = '15550100102@s.whatsapp.net';
const saved = '15550100104@s.whatsapp.net';
const historical = '15550100105@s.whatsapp.net';
const nameless = '15550100106@s.whatsapp.net';
const savedLid = '4021@lid';
const savedLidOnly = '4022@lid';
const legacy = '15550100107@s.whatsapp.net';
const group = '12000000000@g.us';
const other = '12000000001@g.us';
const quoteChat = '15550100103@s.whatsapp.net';
const quoteParticipant = '4065@lid';
const quoteFixtures = process.env.WA_FIXTURE_TEXT_QUOTES;
if (process.env.WA_FIXTURE_CONNECT_DEADLINE === '1') {
  const timer = globalThis.setTimeout;
  globalThis.setTimeout = (callback, delay, ...args) => timer(callback, delay === 35_000 ? 50 : delay, ...args);
}
let sockets = 0;
let stanzas = 0;
let versionLookups = 0;
const compatibleVersion = [2, 3000, 9000000000];
const refreshedVersion = [2, 3000, 9000000001];
const reconnectVersion = process.env.WA_FIXTURE_RECONNECT_VERSION;
export async function fetchLatestBaileysVersion() {
  const lookup = ++versionLookups;
  if (reconnectVersion === '405' && lookup === 2) {
    return { version: refreshedVersion, isLatest: true };
  }
  if (reconnectVersion && lookup > 1) return new Promise(() => {});
  if (process.env.WA_FIXTURE_REQUIRE_WEB_VERSION === '1' && lookup > 1) {
    return { version: [2, 3000, 10], isLatest: false };
  }
  return { version: compatibleVersion, isLatest: true };
}
export default function makeSocket({auth, version}) {
  if (process.env.WA_FIXTURE_REQUIRE_WEB_VERSION === '1' && String(version) !== String(compatibleVersion)) {
    throw Error('Synthetic outdated WhatsApp protocol');
  }
  const ev = new EventEmitter();
  const ws = new EventEmitter();
  const index = ++sockets;
  const expected = reconnectVersion === '405' && index >= 3 ? refreshedVersion : compatibleVersion;
  if (reconnectVersion && String(version) !== String(expected)) {
    throw Error('Unexpected WhatsApp protocol version for this connection attempt');
  }
  const reconnect = process.env.WA_FIXTURE_RECONNECT;
  if ((reconnect === 'temporary-after-close' && index === 2)
      || (reconnect === 'temporary-on-start' && index === 1)) {
    throw Error('Temporary fixture socket construction failure');
  }
  const user = auth.creds.me ?? {id: index === 2 ? second : first};
  const image = {url:'https://example.invalid/image', caption:'original photo'};
  const message = (remoteJid,id,content) => ({key:{remoteJid,id}, message:content, messageTimestamp:1});
  function end() { ev.emit('connection.update',{connection:'close'}); }
  const closeWith = (code) => ev.emit('connection.update', { connection: 'close',
    lastDisconnect: { error: { output: { statusCode: code } } } });
  setImmediate(() => {
    if (reconnectVersion === '405' && index === 2) {
      closeWith(405);
      return;
    }
    if (index === 1 && reconnect === 'silent-on-start') return;
    if (index === 1 && reconnect === 'pairing-required') {
      ev.emit('connection.update', { qr: 'synthetic-new-pairing-required' });
      return;
    }
    if (!auth.creds.me) ev.emit('connection.update',{qr:'synthetic-test-token'});
    auth.creds.me = user;
    ev.emit('creds.update',{});
    ev.emit('connection.update',{connection:'open'});
    const closeCode = reconnect === 'temporary-after-close' ? 408 : Number(reconnect);
    if (reconnectVersion && (index === 1 || (reconnectVersion === '405' && index === 3))) {
      setImmediate(() => closeWith(408));
    } else if (index === 1 && Number.isFinite(closeCode)) {
      setImmediate(() => closeWith(closeCode));
    }
    ev.emit('contacts.upsert', [
      { id: saved, name: 'Saved contact' },
      { id: savedLidOnly, lid: savedLidOnly, name: 'Saved LID-only contact' },
      { id: nameless },
      { id: user.id, name: 'Own account' },
      ...(process.env.WA_FIXTURE_RESYNC === '1' ? [{ id: legacy, name: 'Resynced contact' }] : []),
    ]);
    ev.emit('messaging-history.set', { contacts: [
      { id: historical, name: 'History only' },
      { id: saved, name: 'Historical display name' },
      { id: savedLid, phoneNumber: saved, name: 'Historical alias' },
      { id: '1234567890123456789012345@lid', phoneNumber: saved, name: 'Malformed alias' },
    ] });
    if (process.env.WA_FIXTURE_SAVED_ALIASES === '1') {
      const authoritative = '15550100108@s.whatsapp.net';
      const conflicting = '15550100109@s.whatsapp.net';
      const mapped = '15550100110@s.whatsapp.net';
      ev.emit('contacts.upsert', [
        { id: authoritative, phoneNumber: authoritative, lid: '4024@lid', name: 'Authoritative PN' },
        { id: '4024@lid', name: 'Authoritative LID' },
        { id: conflicting, lid: '4025@lid', name: 'Conflicting PN' },
        { id: '4025@lid', name: 'Conflicting LID' },
        { id: '4026@lid', name: 'Mapped LID' },
        { id: '4027@lid', name: 'Unambiguous event mapping' },
      ]);
      ev.emit('lid-mapping.update', { lid: '4025@lid', pn: mapped });
      ev.emit('lid-mapping.update', { lid: '4026@lid', pn: mapped });
      ev.emit('lid-mapping.update', { lid: '4027@lid', pn: '15550100111@s.whatsapp.net' });
      ev.emit('messaging-history.set', { contacts: [
        { id: savedLidOnly, phoneNumber: historical, name: 'History-supplied phone' },
        { id: '4024@lid', phoneNumber: historical, name: 'Stale phone for confirmed alias' },
      ] });
    }
    if (process.env.WA_FIXTURE_HANDOFF === '1') {
      const ownMessage = (chat, id) => {
        const event = message(chat, id, { conversation: 'manual fixture' });
        event.key.fromMe = true;
        return event;
      };
      ev.emit('lid-mapping.update', { lid: savedLid, pn: saved });
      // A linked-device stanza can carry the sender's phone and recipient's LID simultaneously.
      const { fullMessage: manual } = decodeMessageNode({attrs:{
        id:'MANUAL_A1', from:'9031:1@lid', recipient:savedLid, sender_pn:user.id, peer_recipient_pn:saved,
      }}, user.id, '9031@lid');
      manual.message = { conversation: 'manual fixture' };
      ev.emit('messages.upsert',{type:'notify',messages:[manual, ownMessage(group,'OWNER_GROUP')]});
      const forwarded = ownMessage(savedLid, 'FORWARDED');
      forwarded.message = {extendedTextMessage: {text:'someone else', contextInfo:{isForwarded:true}}};
      const long = ownMessage(saved, 'LONG');
      long.message = {conversation:'a '.repeat(255) + '?'};
      ev.emit('messages.upsert',{type:'notify',messages:[forwarded, long]});
      ev.emit('messages.upsert',{type:'append',messages:[ownMessage(saved,'HISTORY_A1')]});
      if (auth.creds.me && process.env.WA_FIXTURE_HANDOFF_RECONNECT === '1') {
        ev.emit('messages.upsert',{type:'notify',messages:[ownMessage(saved,'OUTBOUND_A1')]});
      }
    }
    if (process.env.WA_FIXTURE_FLOW) {
      ws.emit('CB:message', {attrs:{offline:'1', from:savedLid, sender_pn:saved, type:'media', t:'101'}});
      ev.emit('connection.update',{receivedPendingNotifications:true});
      ev.emit('presence.update',{ id:group, presences:{ [quoteParticipant]:{lastKnownPresence:'recording'} } });
    }
    if (process.env.WA_FIXTURE_NO_MESSAGES !== '1') ev.emit('messages.upsert',{type:'notify',messages:[
      message(group,'IMAGE_ID',{imageMessage:image}),
      message(other,'SLIP_ID',{documentMessage:{mimetype:'application/pdf',caption:'slip',contextInfo:{stanzaId:'INVOICE_A'}}}),
      message(group,'QUOTE_IMAGE_ID',{extendedTextMessage:{text:'what is this?', contextInfo:{stanzaId:'IMAGE_ID',quotedMessage:{imageMessage:image}}}}),
      message(other,'SPOOF_IMAGE_ID',{extendedTextMessage:{text:'wrong chat', contextInfo:{remoteJid:group,stanzaId:'IMAGE_ID',quotedMessage:{imageMessage:image}}}}),
      message(group,'PRIVATE_IMAGE_ID',{imageMessage:{...image,viewOnce:true}}),
      message(group,'TEXT_ID',{conversation:'synthetic forward'}),
      ...(quoteFixtures && user.id === first ? [
        message(quoteChat, 'DM_QUOTE_ID', { conversation: 'original in the DM' }),
        {
          ...message(group, 'GROUP_QUOTE_ID', { extendedTextMessage: { text: 'original in the group' } }),
          key: { remoteJid: group, id: 'GROUP_QUOTE_ID', fromMe: false,
            participant: quoteFixtures === 'collision' ? '4066@lid' : quoteParticipant, participantAlt: quoteChat },
        },
      ] : []),
    ]});
  });
  return {ev,ws,user,end:async()=>end(),logout:async()=>end(),
    async readMessages([key]) {
      if (key.id !== 'GROUP_QUOTE_ID' || key.remoteJid !== group || key.participant !== quoteParticipant || key.fromMe)
        throw Error('Wrong key for read');
    },
    async sendPresenceUpdate(state, chat) {
      if (chat !== group || !['composing','paused'].includes(state)) throw Error('Wrong chat presence');
    },
    generateMessageTag: () => 'synthetic-stanza-' + (++stanzas),
    async query(node) {
      const id = node.attrs.id;
      const create = node.content[0];
      if (node.tag !== 'iq' || node.attrs.xmlns !== 'w:g2' || node.attrs.to !== '@g.us' ||
          node.attrs.type !== 'set' || create.tag !== 'create' || !create.attrs.key) {
        throw Error('Unexpected group creation request');
      }
      const subject = create.attrs.subject;
      const groupNode = { tag:'group', attrs:{ id:'12000000002', subject }, content:create.content };
      if (subject === 'Wrong receipt') {
        const frame = { tag:'iq', attrs:{ id:'not-the-right-stanza', type:'result' }, content:[groupNode] };
        ws.emit('CB:iq', frame);
        return frame;
      }
      const frame = subject === 'Refused group'
        ? { tag:'iq', attrs:{ id, type:'error' }, content:[{ tag:'error', attrs:{ code:'403' } }] }
        : { tag:'iq', attrs:{ id, type:'result' }, content:[groupNode] };
      if (subject === 'Delayed group') {
        setTimeout(() => ws.emit('CB:iq', frame), 60);
        return undefined;
      }
      ws.emit('CB:iq', frame);
      if (subject === 'Refused group') throw Object.assign(new Error('protocol error'), {data:403});
      return frame;
    },
    async sendMessage(chat, content, options) {
      const {messageId:id} = options;
      const attrs = {id,from:chat};
      if (id === 'FLOW_REACTION' || id === 'FLOW_EDIT') {
        const generated = await generateWAMessage(chat, content, { ...options, userJid:user.id });
        const reaction = generated.message.reactionMessage;
        const protocol = generated.message.protocolMessage;
        const valid = id === 'FLOW_REACTION'
          ? reaction?.text === '👍' && reaction.key.id === 'GROUP_QUOTE_ID' && reaction.key.participant === quoteParticipant
            && reaction.key.remoteJid === group && !reaction.key.fromMe
          : protocol?.key.id === 'FLOW_ORIGINAL' && protocol.key.fromMe && protocol.key.remoteJid === chat
            && protocol.editedMessage?.extendedTextMessage?.text === 'Corrected';
        if (!valid) attrs.error = '422';
        ws.emit('CB:ack,class:message',{attrs});
        return generated;
      }
      if (process.env.WA_FIXTURE_SIGNAL_SESSION === '1') {
        const requireBaileys = createRequire(${JSON.stringify(import.meta.resolve('baileys'))});
        const SessionRecord = requireBaileys('libsignal/src/session_record.js');
        new SessionRecord().closeSession({ indexInfo: { closed: -1 } });
      }
      if (chat === 'status@broadcast' && content.audio) {
        if (!options.broadcast || options.statusJidList.length !== 1 || options.statusJidList[0] !== first) {
          throw Error('Voice Status changed the selected audience');
        }
        if (!content.ptt || content.mimetype !== 'audio/ogg; codecs=opus' || !options.backgroundColor) {
          throw Error('Voice Status is missing PTT metadata');
        }
        const file = await readFile(content.audio.url);
        if (file.toString('ascii', 28, 36) !== 'OpusHead') throw Error('Expected the selected voice file');
      }
      if (content.document) {
        if (content.fileName !== 'notice.txt') throw Error('Document name was not preserved');
        if ((await readFile(content.document.url,'utf8')) !== 'synthetic attachment') throw Error('Wrong snapshot');
      }
      if (content.text === 'reject') attrs.error = '403';
      if (content.text === 'ambiguous') {
        end();
        throw Error('socket stopped without acknowledgement');
      }
      if (content.forward) {
        if (content.forward.message?.conversation !== 'synthetic forward' || !content.force) throw Error('Expected a native forward');
      }
      if (content.text === 'Reply to the original') {
        const sent = await generateWAMessage(chat, content, { ...options, userJid: user.id });
        const quote = sent.message.extendedTextMessage?.contextInfo;
        const matches = chat === group
          ? quote?.stanzaId === 'GROUP_QUOTE_ID' && quote.participant === quoteParticipant
            && quote.quotedMessage?.extendedTextMessage?.text === 'original in the group'
          : chat === quoteChat && quote?.stanzaId === 'DM_QUOTE_ID' && quote.participant === quoteChat
            && quote.quotedMessage?.conversation === 'original in the DM';
        if (attrs.error === undefined && (!matches || quote.remoteJid)) attrs.error = '422';
        ws.emit('CB:ack,class:message', { attrs });
        return sent;
      }
      ws.emit('CB:ack,class:message',{attrs});
      const deliveryChat = {
        'check delivery':chat, 'wrong delivery':second, 'verified alias':'4027@lid',
        'conflicting alias':'4025@lid', 'historical alias':savedLid,
      }[content.text];
      if (deliveryChat) {
        ev.emit('messages.update',[{key:{id,remoteJid:deliveryChat,fromMe:true},update:{status:3}}]);
      }
      if (content.text === 'late delivery') {
        for (const id of ['LEGACY_ID','PENDING_ID']) {
          ev.emit('messages.update',[{key:{id,remoteJid:chat,fromMe:true},update:{status:3}}]);
        }
      }
      const sent = {key:{id,remoteJid:chat,fromMe:true},message:{conversation:content.text ?? 'synthetic forwarded'}};
      if (process.env.WA_FIXTURE_HANDOFF === '1') {
        ev.emit('messages.upsert', {type:'notify', messages:[sent]});
      }
      return sent;
    },
    async groupParticipantsUpdate() {
      throw Object.assign(new Error('protocol error'), {data:403});
    },
  };
}
`;

const fakeUrl = `data:text/javascript,${encodeURIComponent(fakeBaileys)}`;
const resolver = `function resolve(s,c,next) { if (s === 'baileys') return next(${JSON.stringify(fakeUrl)},c); return next(s,c); }`;
const loader = `data:text/javascript,${encodeURIComponent(`export ${resolver}`)}`;
const hook = `import * as mod from 'node:module';
if (mod.registerHooks) mod.registerHooks({ resolve: ${resolver} });
else mod.register(${JSON.stringify(loader)});`;
const bridgeScript = fileURLToPath(new URL('../bridge.mjs', import.meta.url));

function bridge(root, env = process.env) {
  const child = spawn(process.execPath, ['--import', `data:text/javascript,${encodeURIComponent(hook)}`, bridgeScript, root],
    { env, stdio: ['pipe', 'pipe', 'inherit'] });
  const closed = new Promise((resolve, reject) => child.on('error', reject).on('close', resolve));
  const pending = new Map();
  const events = [];
  let sequence = 0;
  createInterface({ input: child.stdout }).on('line', (line) => {
    const message = JSON.parse(line);
    if (message.event) events.push(message);
    else pending.get(message.id)?.(message);
  });
  const request = (op, account = 'shop', args = {}) => {
    const id = ++sequence;
    return Promise.race([closed.then((code) => { throw new Error(`bridge exited with ${code}`); }),
      new Promise((resolve) => {
        pending.set(id, (message) => { pending.delete(id); resolve(message); });
        child.stdin.write(JSON.stringify({ id, op, account, args }) + '\n');
      })]);
  };
  const close = async () => { child.stdin.end(); assert.equal(await closed, 0); };
  return { request, events, close };
}

const group = '12000000000@g.us';
const other = '12000000001@g.us';
const target = '15550100103@s.whatsapp.net';
const monoOpus = Buffer.from(
  'T2dnUwACAAAAAAAAAACE1o34AAAAAP4Cp1gBE09wdXNIZWFkAQE4AYC7AAAAAABPZ2dTAAAAAAAAAAAAAITWjfgBAAAABMu8rQE8' +
  'T3B1c1RhZ3MMAAAATGF2ZjYzLjEuMTAyAQAAABwAAABlbmNvZGVyPUxhdmM2My4xLjEwMiBsaWJvcHVzT2dnUwAEeAwAAAAA' +
  'AACE1o34AgAAAGAIrhsEAwMDA/j//vj//vj//g==', 'base64',
);

test('Signal session replacement preserves the JSON send receipt', { timeout: 5000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-signal-receipt-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_SIGNAL_SESSION: '1' });
  try {
    assert.equal((await live.request('pair')).ok, true);
    const messageId = 'SIGNAL_TEST_01';
    const reply = await live.request('send_text', 'shop', { chat: target, text: 'Synthetic', message_id: messageId });
    assert.deepEqual(reply.result, { message_id: messageId, status: 'accepted' });
    assert.equal((await live.request('ping')).ok, true);
  } finally {
    await live.close();
  }
});

test('pairing uses the resolved WhatsApp web version and retains it after a lookup failure', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-pair-version-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_REQUIRE_WEB_VERSION: '1' });
  try {
    const first = await live.request('pair', 'shop');
    assert.equal(first.ok, true, first.error);
    const second = await live.request('pair', 'personal');
    assert.equal(second.ok, true, second.error);
    assert.equal(live.events.filter(({ event }) => event === 'qr').length, 2);
  } finally {
    await live.close();
  }
});

async function waitForConnection(live, predicate) {
  const deadline = Date.now() + 7000;
  let connections = [];
  while (Date.now() < deadline) {
    connections = live.events.filter(({ event }) => event === 'connection');
    if (predicate(connections)) break;
    await new Promise((resolve) => setTimeout(resolve, 25));
  }
  return connections;
}

for (const scenario of [
  { mode: 'offline-lookup', codes: [408], connections: 2 },
  { mode: '405', codes: [408, 405, 408], connections: 3 },
]) {
  test(`reuses a linked device protocol version through reconnects (${scenario.mode})`, { timeout: 10000 }, async (t) => {
    const temp = await mkdtemp(path.join(tmpdir(), 'wa-reconnect-version-'));
    t.after(() => rm(temp, { recursive: true, force: true }));
    const live = bridge(temp, { ...process.env, WA_FIXTURE_RECONNECT_VERSION: scenario.mode });
    try {
      const paired = await live.request('pair');
      assert.equal(paired.ok, true, paired.error);
      const states = await waitForConnection(live,
        (events) => events.filter(({ status }) => status === 'connected').length === scenario.connections);
      assert.deepEqual(states.filter(({ status }) => status === 'reconnecting').map(({ code }) => code), scenario.codes);
      assert.equal(states.filter(({ status }) => status === 'connected').length, scenario.connections);
      const status = (await live.request('status')).result;
      assert.equal(status.status, 'connected');
      assert.deepEqual(status.identity, paired.result.identity);
      assert.equal(live.events.filter(({ event }) => event === 'qr').length, 1);
    } finally {
      await live.close();
    }
  });
}

for (const failure of ['temporary-after-close', '500']) {
  test(`automatically reconnects a saved session after ${failure}`, { timeout: 10000 }, async (t) => {
    const temp = await mkdtemp(path.join(tmpdir(), 'wa-saved-reconnect-'));
    t.after(() => rm(temp, { recursive: true, force: true }));
    const live = bridge(temp, { ...process.env, WA_FIXTURE_RECONNECT: failure });
    try {
      const paired = await live.request('pair');
      assert.equal(paired.ok, true, paired.error);
      const states = await waitForConnection(live,
        (events) => events.filter(({ status }) => status === 'connected').length === 2);
      const status = (await live.request('status')).result;
      assert.equal(status.status, 'connected', JSON.stringify(states.map(({ status, code }) => [status, code])));
      assert.deepEqual(status.identity, paired.result.identity);
      assert.equal(live.events.filter(({ event }) => event === 'qr').length, 1);
    } finally {
      await live.close();
    }
  });
}

for (const deadline of [false, true]) {
  const scenario = deadline ? 'past the connection request deadline' : 'after opening fails at startup';
  test(`automatically reconnects a saved session ${scenario}`, { timeout: 10000 }, async (t) => {
    const temp = await mkdtemp(path.join(tmpdir(), 'wa-startup-reconnect-'));
    t.after(() => rm(temp, { recursive: true, force: true }));
    const original = bridge(temp);
    const paired = await original.request('pair');
    await original.close();
    assert.equal(paired.ok, true, paired.error);
    const restarted = bridge(temp, { ...process.env,
      WA_FIXTURE_RECONNECT: deadline ? 'silent-on-start' : 'temporary-on-start',
      WA_FIXTURE_CONNECT_DEADLINE: deadline ? '1' : '0' });
    try {
      const connect = restarted.request('connect');
      if (deadline) assert.equal((await connect).code, 'timeout');
      const states = await waitForConnection(restarted,
        (events) => events.some(({ status }) => status === 'connected'));
      const status = (await restarted.request('status')).result;
      assert.equal(status.status, 'connected', JSON.stringify(states.map(({ status, code }) => [status, code])));
      assert.deepEqual(status.identity, paired.result.identity);
      if (!deadline) assert.equal((await connect).ok, true);
      assert.equal(restarted.events.filter(({ event }) => event === 'qr').length, 0);
    } finally {
      await restarted.close();
    }
  });
}

test('explicit logout stops reconnect and preserves saved credentials for repair', { timeout: 10000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-logged-out-reconnect-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_RECONNECT: '401' });
  try {
    const paired = await live.request('pair');
    assert.equal(paired.ok, true, paired.error);
    const states = await waitForConnection(live, (events) => events.some(({ code }) => code === 401));
    const logout = states.find(({ code }) => code === 401);
    assert.ok(logout, 'A logout connection update reached the client');
    assert.notEqual(logout.status, 'reconnecting');
    const status = (await live.request('status')).result;
    assert.notEqual(status.status, 'connected');
    assert.deepEqual(status.identity, paired.result.identity);
    assert.equal(live.events.filter(({ event }) => event === 'qr').length, 1);
  } finally {
    await live.close();
  }
});

test('an explicit QR challenge on a saved session reports that pairing is required', { timeout: 10000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-reconnect-requires-pairing-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const original = bridge(temp);
  try {
    assert.equal((await original.request('pair')).ok, true);
  } finally {
    await original.close();
  }
  const restarted = bridge(temp, { ...process.env, WA_FIXTURE_RECONNECT: 'pairing-required',
    WA_FIXTURE_CONNECT_DEADLINE: '1' });
  try {
    assert.equal((await restarted.request('connect')).code, 'unpaired');
    assert.equal(restarted.events.find(({ event }) => event === 'connection')?.status, 'unpaired');
    assert.equal(restarted.events.filter(({ event }) => event === 'qr').length, 0);
  } finally {
    await restarted.close();
  }
});

test('unlinking one Control companion preserves a stock session for the same number and another Control link', async (t) => {
  const home = await mkdtemp(path.join(tmpdir(), 'wa-companions-'));
  t.after(() => rm(home, { recursive: true, force: true }));
  const stock = path.join(home, 'platforms', 'whatsapp', 'session');
  const control = path.join(home, 'plugin-data', 'hermes-whatsapp-control', 'bridge');
  await mkdir(stock, { recursive: true });
  const credentials = JSON.stringify({ me: { id: '15550100101:7@s.whatsapp.net' } });
  await writeFile(path.join(stock, 'creds.json'), credentials);
  const live = bridge(control);
  try {
    assert.equal((await live.request('pair', 'first')).result.identity.phone, '15550100101@s.whatsapp.net');
    assert.equal((await live.request('pair', 'second')).result.identity.phone, '15550100102@s.whatsapp.net');
    assert.equal((await live.request('logout', 'first')).result.unlink_requested, true);
    assert.equal((await live.request('remove_account', 'first')).result.removed, true);
    assert.equal((await live.request('status', 'second')).result.status, 'connected');
  } finally {
    await live.close();
  }
  const reopened = bridge(control);
  try {
    assert.equal((await reopened.request('status', 'first')).result.status, 'unpaired');
    assert.equal((await reopened.request('connect', 'second')).result.identity.phone, '15550100102@s.whatsapp.net');
  } finally {
    await reopened.close();
  }
  assert.equal(await readFile(path.join(stock, 'creds.json'), 'utf8'), credentials);
});

test('contact roster distinguishes saved names from history and empty upserts', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-contacts-test-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const legacy = '15550100107@s.whatsapp.net';
  const legacyLid = '4023@lid';
  const old = new DatabaseSync(path.join(temp, 'transport.sqlite3'));
  try {
    old.exec('CREATE TABLE contacts (account TEXT, id TEXT, value TEXT, PRIMARY KEY (account, id))');
    old.prepare('INSERT INTO contacts VALUES (?, ?, ?)').run('shop', legacy, JSON.stringify({
      id: legacy, phone: legacy, lid: legacyLid, name: 'Legacy contact name', confirmed: true,
    }));
  } finally {
    old.close();
  }
  const live = bridge(temp);
  try {
    assert.equal((await live.request('pair')).ok, true);
    const { result } = await live.request('contacts');
    assert.deepEqual(result.map(({ phone, name, lid, saved }) => ({ phone, name, lid, saved }))
      .sort((a, b) => (a.phone || a.lid).localeCompare(b.phone || b.lid)), [
      { phone: '15550100104@s.whatsapp.net', name: 'Saved contact', lid: '4021@lid', saved: true },
      { phone: '15550100105@s.whatsapp.net', name: 'History only', lid: '', saved: false },
      { phone: legacy, name: 'Legacy contact name', lid: legacyLid, saved: false },
      { phone: '', name: 'Saved LID-only contact', lid: '4022@lid', saved: true },
    ]);
  } finally {
    await live.close();
  }
  const restarted = bridge(temp, { ...process.env, WA_FIXTURE_RESYNC: '1' });
  try {
    assert.equal((await restarted.request('connect')).ok, true);
    const { result } = await restarted.request('contacts');
    assert.deepEqual(result.find(({ id }) => id === legacy), {
      id: legacy, phone: legacy, lid: legacyLid, name: 'Resynced contact', saved: true,
    });
  } finally {
    await restarted.close();
  }
});

test('saved contact query keeps original addresses and only unambiguous confirmed aliases', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-saved-aliases-test-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_SAVED_ALIASES: '1' });
  try {
    assert.equal((await live.request('pair')).ok, true);
    const { result } = await live.request('contacts', 'shop', { saved_only: true });
    assert.deepEqual(result.map(({ id, phone, lid, saved }) => [id, phone, lid, saved]), [
      ['15550100104@s.whatsapp.net', '15550100104@s.whatsapp.net', '', true],
      ['15550100108@s.whatsapp.net', '15550100108@s.whatsapp.net', '4024@lid', true],
      ['15550100109@s.whatsapp.net', '15550100109@s.whatsapp.net', '', true],
      ['4022@lid', '', '4022@lid', true],
      ['4024@lid', '15550100108@s.whatsapp.net', '4024@lid', true],
      ['4025@lid', '', '4025@lid', true],
      ['4026@lid', '', '4026@lid', true],
      ['4027@lid', '15550100111@s.whatsapp.net', '4027@lid', true],
    ]);
  } finally {
    await live.close();
  }
});

test('device receipts require the destination or its verified account alias', async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-delivery-test-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_SAVED_ALIASES: '1' });
  t.after(live.close);
  assert.equal((await live.request('pair')).ok,true);
  for (const [id,chat,text,delivered] of [
    ['WRONG_CHAT',target,'wrong delivery',false],
    ['MAPPED_PN','15550100111@s.whatsapp.net','verified alias',true],
    ['CONFLICTED','15550100110@s.whatsapp.net','conflicting alias',false],
    ['HISTORICAL','15550100104@s.whatsapp.net','historical alias',false],
  ]) {
    const args = {chat,text,message_id:id};
    assert.equal((await live.request('send_text','shop',args)).result.status,'accepted');
    const receipt = (await live.request('send_result','shop',args)).result;
    assert.equal(Boolean(receipt.delivered_at),delivered,text);
  }
});

test('previous send destinations persist across restart and old outgoing rows stay readable', async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-delivery-restart-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const file = path.join(temp,'transport.sqlite3');
  const legacy = new DatabaseSync(file);
  legacy.exec(`CREATE TABLE outgoing (account TEXT, id TEXT, status TEXT, rejection_status INTEGER, PRIMARY KEY (account,id));
               INSERT INTO outgoing VALUES ('shop','LEGACY_ID','accepted',NULL)`);
  legacy.close();
  const live = bridge(temp);
  t.after(live.close);
  await live.request('pair');
  await live.request('send_text','shop',{chat:target,text:'pending',message_id:'PENDING_ID'});
  await live.close();
  const rollback = new DatabaseSync(file);
  rollback.exec("INSERT INTO outgoing VALUES ('shop','ROLLBACK_ID','accepted',NULL)");
  rollback.close();
  const restarted = bridge(temp);
  t.after(restarted.close);
  await restarted.request('connect');
  await restarted.request('send_text','shop',{chat:target,text:'late delivery',message_id:'TRIGGER_ID'});
  for (const message_id of ['LEGACY_ID','ROLLBACK_ID']) {
    assert.deepEqual((await restarted.request('send_result','shop',{message_id})).result,{message_id,status:'accepted'});
  }
  assert.ok((await restarted.request('send_result','shop',{message_id:'PENDING_ID'})).result.delivered_at > 0);
});

// The fake socket drives real bridge framing, cache and SQLite; no QR or message leaves the test.
test('re-pair, forward, quoted image, receipts, and copied-profile guard', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-bridge-test-'));
  const original = path.join(temp, 'original');
  const copy = path.join(temp, 'copied');
  t.after(() => rm(temp, { recursive: true, force: true }));
  const media = path.join(original, 'media');
  const stale = path.join(media, 'speech-test0001');
  await mkdir(stale, { recursive: true });
  await writeFile(path.join(stale, 'reply.txt'), 'synthesis fixture');
  const live = bridge(original);
  t.after(live.close);
  assert.equal((await live.request('ping')).ok, true);
  assert.deepEqual(await readdir(media), []);
  assert.equal((await live.request('pair')).result.identity.phone, '15550100101@s.whatsapp.net');
  assert(live.events.some((event) => event.event === 'qr'));
  const messages = (await live.request('recent_messages', 'shop', { chat: group })).result;
  assert.deepEqual(messages.map(({id}) => id), ['TEXT_ID', 'QUOTE_IMAGE_ID', 'IMAGE_ID']);
  assert.equal(live.events.find(({ id }) => id === 'QUOTE_IMAGE_ID')?.media?.unavailable, false);
  assert.equal(live.events.find(({ id }) => id === 'SPOOF_IMAGE_ID')?.media?.unavailable, true);
  assert.equal(live.events.find(({id}) => id === 'SLIP_ID')?.media?.type,'document');
  assert.equal(live.events.find(({id}) => id === 'SLIP_ID')?.quote_id,'INVOICE_A');
  const quote = await live.request('download_media', 'shop', { chat: group, id: 'QUOTE_IMAGE_ID' });
  assert.match(quote.error, /attachment location/);
  const wrongQuote = await live.request('download_media', 'shop', { chat: other, id: 'SPOOF_IMAGE_ID' });
  assert.match(wrongQuote.error, /not available/);
  const delivery = { chat:target, text:'check delivery', message_id:'DELIVERY_A1' };
  await live.request('send_text','shop',delivery);
  const device = (await live.request('send_result','shop',delivery)).result;
  assert.equal(device.status,'accepted');
  assert.ok(device.delivered_at > 0);
  const forward = { chat: target, source_chat: group, source_id: 'TEXT_ID', message_id: 'FORWARD_A1' };
  assert.deepEqual((await live.request('forward_message', 'shop', forward)).result, { message_id: 'FORWARD_A1', status: 'accepted' });
  assert.equal((await live.request('forward_message', 'shop', { ...forward, source_chat: other })).code, 'invalid');
  assert.equal((await live.request('forward_message', 'shop', { ...forward, source_id: 'PRIVATE_IMAGE_ID' })).code, 'invalid');
  const attachment = path.join(temp, 'notice.txt');
  await writeFile(attachment, 'synthetic attachment');
  const digest = createHash('sha256').update('synthetic attachment').digest('hex');
  const mediaSend = { chat: target, type: 'document', path: attachment, message_id: 'DOCUMENT_A1', expected_sha256: digest };
  assert.equal((await live.request('send_media', 'shop', mediaSend)).result.status, 'accepted');
  await writeFile(attachment, 'synthetic changed attachment');
  assert.equal((await live.request('send_media', 'shop', { ...mediaSend, message_id: 'DOCUMENT_A2' })).code, 'invalid');
  assert.deepEqual(await readdir(path.join(original, 'scratch')), []);
  const refused = await live.request('send_text', 'shop', { chat: target, text: 'reject', message_id: 'REJECTED_A1' });
  assert.equal(refused.code, 'rejected');
  assert.equal(refused.status, 403);
  const groupFailure = await live.request('group_members', 'shop', { chat: group, participants:[target], action:'add' });
  assert.equal(groupFailure.code, 'rejected');
  assert.equal(groupFailure.status, 403);
  const uncertain = await live.request('send_text', 'shop', { chat: target, text: 'ambiguous', message_id: 'UNKNOWN_A1' });
  assert.equal(uncertain.code, 'unknown');
  await live.request('disconnect');
  assert.equal((await live.request('repair')).code, 'identity_mismatch');
  assert.equal((await live.request('status')).result.identity.phone, '15550100101@s.whatsapp.net');
  assert.equal((await live.request('repair')).result.identity.phone, '15550100101@s.whatsapp.net');
  await mkdir(stale);
  await writeFile(path.join(stale, 'reply.txt'), 'more synthetic data');
  await live.close();
  await assert.rejects(() => readFile(path.join(stale, 'reply.txt')), { code: 'ENOENT' });
  await cp(original, copy, { recursive: true });
  const wrong = bridge(copy);
  t.after(wrong.close);
  assert.equal((await wrong.request('ping')).code, 'profile_mismatch');
  await wrong.close();
  const restarted = bridge(original);
  t.after(restarted.close);
  assert.equal((await restarted.request('ping')).ok, true);
  assert.equal((await restarted.request('send_result', 'shop', { message_id: 'UNKNOWN_A1' })).result.status, 'unknown');
  assert.deepEqual((await restarted.request('send_result', 'shop', { message_id: 'REJECTED_A1' })).result,
    { message_id: 'REJECTED_A1', status: 'rejected', rejection_status: 403 });
  assert.equal((await restarted.request('send_result', 'shop', { message_id: 'FORWARD_A1' })).result.status, 'accepted');
  await restarted.close();
});

test('flow preserves sender presence and native keys for read, reaction and own message edit', async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-flow-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_TEXT_QUOTES:'1', WA_FIXTURE_FLOW:'1' });
  try {
    assert.equal((await live.request('pair')).ok, true);
    assert.ok(live.events.some(e => e.event === 'sync_ready' && e.account === 'shop'));
    const hint = live.events.findIndex(e => e.event === 'activity' && e.chat === '4021@lid' && e.timestamp === 101);
    assert.ok(hint >= 0 && hint < live.events.findIndex(e => e.event === 'sync_ready'));
    assert.ok(live.events.some(e => e.event === 'presence' && e.chat === group &&
      e.sender === '4065@lid' && e.state === 'recording' && e.account === 'shop'));
    const source = {chat:group, source_id:'GROUP_QUOTE_ID'};
    assert.ok((await live.request('mark_read','shop',source)).ok);
    for (const state of ['composing', 'paused']) {
      assert.ok((await live.request('presence','shop',{chat:group, state})).ok);
    }
    assert.equal((await live.request('react','shop',{...source,text:'👍',message_id:'FLOW_REACTION'})).result?.status,'accepted');
    assert.equal((await live.request('react','shop',{...source,chat:other,text:'👍'})).ok,false);
    assert.equal((await live.request('edit_text','shop',{...source,text:'not mine'})).ok,false);
    assert.ok((await live.request('send_text','shop',{chat:target,text:'Original',message_id:'FLOW_ORIGINAL'})).ok);
    const edit = {chat:target,source_id:'FLOW_ORIGINAL',text:'Corrected',message_id:'FLOW_EDIT'};
    assert.equal((await live.request('edit_text','shop',edit)).result?.status,'accepted');
    const recent = await live.request('recent_messages','shop',{chat:target,message_id:'FLOW_ORIGINAL'});
    assert.equal(recent.result[0].text,'Corrected');
  } finally {
    await live.close();
  }
});

test('style samples exclude guest, automation and history and keep DM and group separate', async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-style-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_HANDOFF: '1' });
  try {
    assert.ok((await live.request('pair')).ok);
    assert.ok((await live.request('send_text', 'shop', {
      chat: '4021@lid', text: 'bot fixture', message_id: 'SYNTHETIC_BOT',
    })).ok);
    const samples = async chats => (await live.request('style_samples', 'shop', {chats})).result;
    const dm = await samples(['4021@lid']);
    assert.deepEqual(dm.map(row => row.id), ['MANUAL_A1']);
    assert.equal(dm[0].text, 'manual fixture');
    const saved = '15550100104@s.whatsapp.net';
    assert.equal(dm[0].phone, saved);
    assert.ok((await samples([saved]))[0].text.endsWith('?'));
    assert.ok((await live.request('edit_text','shop',{chat:'4021@lid',source_id:'MANUAL_A1',
      message_id:'EDIT_MANUAL',text:'generated by automation'})).ok);
    assert.deepEqual(await samples(['4021@lid']), []);
    assert.deepEqual((await samples([group])).map(row => row.id), ['OWNER_GROUP']);
    assert.deepEqual(await samples([other]), []);
    const event = id => live.events.find(e => e.id === id);
    assert.equal(event('OWNER_GROUP').manual_group, true);
    assert.equal(event('QUOTE_IMAGE_ID').quote_id, 'IMAGE_ID');
    assert.equal(event('SPOOF_IMAGE_ID').quote_id, undefined);
  } finally {
    await live.close();
  }
});

test('only live owner DM sends unknown to Control are marked as manual', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-manual-handoff-test-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_HANDOFF: '1' });
  try {
    assert.equal((await live.request('pair')).ok, true);
    assert.equal((await live.request('send_text', 'shop', {
      chat: target, text: 'automatic fixture', message_id: 'OUTBOUND_A1',
    })).ok, true);
    const event = (id) => live.events.find((item) => item.event === 'message' && item.id === id);
    assert.equal(event('MANUAL_A1').manual_outbound, true);
    assert.equal(event('MANUAL_A1').chat, '4021@lid');
    assert.equal(event('MANUAL_A1').sender_alt, '15550100104@s.whatsapp.net');
    for (const id of ['OWNER_GROUP', 'HISTORY_A1', 'OUTBOUND_A1']) {
      assert.equal(event(id).manual_outbound, false);
    }
  } finally {
    await live.close();
  }
  const restarted = bridge(temp, { ...process.env, WA_FIXTURE_HANDOFF: '1', WA_FIXTURE_HANDOFF_RECONNECT: '1' });
  try {
    assert.equal((await restarted.request('connect')).ok, true);
    assert.equal(restarted.events.find(({ id }) => id === 'OUTBOUND_A1').manual_outbound, false);
  } finally {
    await restarted.close();
  }
});

test('text replies carry the original message and author in a native WhatsApp quote', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-text-quote-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_TEXT_QUOTES: 'original' });
  t.after(live.close);
  assert.equal((await live.request('pair')).ok, true);
  const text = 'Reply to the original';
  const dm = { chat: target, text, quote_id: 'DM_QUOTE_ID',
    quote_key: { from_me: false, participant: null }, message_id: 'DM_REPLY_1' };
  const quoted = { chat: group, text, quote_id: 'GROUP_QUOTE_ID',
    quote_key: { from_me: false, participant: '4065@lid' }, message_id: 'GROUP_REPLY_1' };
  for (const args of [dm, quoted]) {
    const outcome = await live.request('send_text', 'shop', args);
    assert.equal(outcome.ok, true, outcome.error);
    assert.deepEqual(outcome.result, {
      message_id: args.message_id, status: 'accepted',
    });
  }
});

test('quoted text uses only the prepared original and preserves an accepted receipt without the cache', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-quote-receipt-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp, { ...process.env, WA_FIXTURE_TEXT_QUOTES: 'original' });
  t.after(live.close);
  assert.equal((await live.request('pair')).ok, true);
  assert.equal((await live.request('pair', 'personal')).ok, true);
  const dm = { chat: target, text: 'Reply to the original', quote_id: 'DM_QUOTE_ID',
    quote_key: { from_me: false, participant: null }, message_id: 'MISSING_QUOTE' };
  const expectMissing = async (transport, account, args) => {
    const outcome = await transport.request('send_text', account, args);
    assert.equal(outcome.code, 'invalid');
    assert.match(outcome.error, /quoted message.*not available/i);
    assert.equal((await transport.request('send_result', account, args)).result.status, 'unknown');
  };
  await expectMissing(live, 'shop', { ...dm, chat: other });
  await expectMissing(live, 'personal', dm);
  await expectMissing(live, 'shop', { ...dm, quote_id: 'STILL_MISSING' });
  await expectMissing(live, 'shop', { ...dm, chat: group, quote_id: 'TEXT_ID' });
  const cached = { ...dm, message_id: 'CACHED_REPLY_1' };
  const original = await live.request('send_text', 'shop', cached);
  assert.equal(original.result.status, 'accepted');
  await live.close();

  const restarted = bridge(temp, { ...process.env, WA_FIXTURE_TEXT_QUOTES: 'collision' });
  t.after(restarted.close);
  assert.equal((await restarted.request('connect')).ok, true);
  await expectMissing(restarted, 'shop', { ...dm, chat: group, quote_id: 'GROUP_QUOTE_ID',
    quote_key: { from_me: false, participant: '4065@lid' } });
  await restarted.close();
  const empty = bridge(temp, { ...process.env, WA_FIXTURE_TEXT_QUOTES: '' });
  t.after(empty.close);
  assert.equal((await empty.request('connect')).ok, true);
  assert.deepEqual((await empty.request('recent_messages', 'shop', { chat: target })).result, []);
  assert.deepEqual((await empty.request('send_text', 'shop', cached)).result, original.result);
});

test('scheduled forwards and native quotes keep only their selected originals across restart', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-scheduled-originals-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const schedule_id = 'SCHEDULE_ORIGINALS_1';
  const live = bridge(temp, { ...process.env, WA_FIXTURE_TEXT_QUOTES: 'original' });
  try {
    assert.equal((await live.request('pair')).ok, true);
    assert.equal((await live.request('pair', 'personal')).ok, true);
    for (const id of ['TEXT_ID', 'GROUP_QUOTE_ID']) {
      assert.equal((await live.request('stage_message', 'shop', { schedule_id, chat: group, id })).ok, true);
    }
    const privateMedia = await live.request('stage_message', 'shop', { schedule_id, chat: group, id: 'PRIVATE_IMAGE_ID' });
    assert.equal(privateMedia.code, 'invalid');
  } finally {
    await live.close();
  }

  const restarted = bridge(temp, { ...process.env, WA_FIXTURE_NO_MESSAGES: '1' });
  try {
    assert.equal((await restarted.request('connect')).ok, true);
    assert.equal((await restarted.request('connect', 'personal')).ok, true);
    assert.deepEqual((await restarted.request('recent_messages', 'shop', { chat: group })).result, []);
    const forward = { schedule_id, chat: target, source_chat: group, source_id: 'TEXT_ID', message_id: 'SCHEDULE_FORWARD_1' };
    for (const [account, params] of [
      ['personal', forward],
      ['shop', { ...forward, source_chat: other }],
      ['shop', { ...forward, schedule_id: 'OTHER_SCHEDULE' }],
    ]) {
      const refused = await restarted.request('forward_message', account, params);
      assert.equal(refused.code, 'invalid');
    }
    const forwarded = await restarted.request('forward_message', 'shop', forward);
    assert.deepEqual(forwarded.result, { message_id: forward.message_id, status: 'accepted' });

    const quote = { schedule_id, chat: group, quote_id: 'GROUP_QUOTE_ID', text: 'Reply to the original',
      quote_key: { from_me: false, participant: '4065@lid' }, message_id: 'SCHEDULE_QUOTE_1' };
    const wrongAuthor = await restarted.request('send_text', 'shop', { ...quote,
      quote_key: { from_me: false, participant: '4066@lid' } });
    assert.equal(wrongAuthor.code, 'invalid');
    const quoted = await restarted.request('send_text', 'shop', quote);
    assert.deepEqual(quoted.result, { message_id: quote.message_id, status: 'accepted' });

    assert.equal((await restarted.request('release_scheduled_messages', 'shop', { schedule_id })).ok, true);
    const released = await restarted.request('forward_message', 'shop', { ...forward, message_id: 'SCHEDULE_FORWARD_2' });
    assert.equal(released.code, 'invalid');
    assert.deepEqual((await restarted.request('send_result', 'shop', { message_id: forward.message_id })).result, forwarded.result);
    assert.deepEqual((await restarted.request('send_text', 'shop', quote)).result, quoted.result);
  } finally {
    await restarted.close();
  }
});

test('group creation reconciles only exact IQ responses and keeps receipts across restart', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-group-receipt-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const live = bridge(temp);
  t.after(live.close);
  assert.equal((await live.request('pair')).ok, true);
  const request = (subject, request_id) => live.request('group_create', 'shop', { subject, participants:[target], request_id });
  const lookup = (request_id, account = 'shop') => live.request('group_create_result', account, { request_id });

  assert.equal((await request('Wrong receipt', 'GROUP_WRONG01')).result.status, 'unknown');
  assert.equal((await lookup('GROUP_WRONG01')).result.status, 'unknown');
  assert.deepEqual((await request('Refused group', 'GROUP_REFUSED01')).result,
    { request_id:'GROUP_REFUSED01', status:'rejected', rejection_status:403 });
  assert.equal((await request('Delayed group', 'GROUP_DELAYED01')).result.status, 'unknown');
  // The first request is unresolved and its repeated request ID must not trigger a new IQ.
  assert.equal((await request('Immediate duplicate', 'GROUP_DELAYED01')).result.status, 'unknown');
  const end = Date.now() + 1000;
  let result;
  do {
    result = (await lookup('GROUP_DELAYED01')).result;
    if (result.status !== 'unknown') break;
    await new Promise((resolve) => setTimeout(resolve, 20));
  } while (Date.now() < end);
  assert.equal(result.status, 'accepted');
  assert.equal(result.group.id, '12000000002@g.us');
  assert.equal(result.group.subject, 'Delayed group');
  assert.equal(result.group.participants[0].id, target);
  assert.equal((await lookup('GROUP_DELAYED01', 'other')).result.status, 'unknown');

  await live.close();
  const restarted = bridge(temp);
  t.after(restarted.close);
  assert.deepEqual((await restarted.request('group_create_result', 'shop', { request_id:'GROUP_DELAYED01' })).result, result);
  assert.equal((await restarted.request('remove_account')).ok, true);
  assert.equal((await restarted.request('group_create_result', 'shop', { request_id:'GROUP_DELAYED01' })).result.status, 'unknown');
  await restarted.close();
});

test('Voice Status uses the selected audience and rejects incompatible media before dispatch', { timeout: 20000 }, async (t) => {
  const temp = await mkdtemp(path.join(tmpdir(), 'wa-voice-status-test-'));
  const live = bridge(path.join(temp, 'profile'));
  t.after(async () => {
    await live.close();
    await rm(temp, { recursive: true, force: true });
  });
  assert.equal((await live.request('pair')).ok, true);
  const voice = path.join(temp, 'sample.ogg');
  await writeFile(voice, monoOpus);
  const audience = ['15550100101'];
  const base = { type: 'voice', path: voice, audience, message_id: 'VOICE_STATUS_1' };
  const valid = await live.request('post_status', 'shop', { ...base, expected_sha256: createHash('sha256').update(monoOpus).digest('hex') });
  assert.deepEqual(valid.result, { message_id: base.message_id, status: 'accepted' });
  const invalid = { ...base, message_id: 'VOICE_STATUS_2' };
  const stereoOpus = Buffer.from(monoOpus);
  stereoOpus[37] = 2;
  await writeFile(voice, stereoOpus);
  const rejected = await live.request('post_status', 'shop', invalid);
  assert.equal(rejected.code, 'invalid');
  assert.match(rejected.error, /mono Ogg Opus/);
  // A corrected file can use the same wire ID because the invalid file never reached the socket.
  await writeFile(voice, monoOpus);
  assert.equal((await live.request('post_status', 'shop', invalid)).result.status, 'accepted');
  assert.deepEqual(await readdir(path.join(temp, 'profile', 'scratch')), []);
});
