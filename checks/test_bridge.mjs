import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { cp, mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { createInterface } from 'node:readline';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const fakeBaileys = `
import { EventEmitter } from 'node:events';
import { readFile } from 'node:fs/promises';
export * from ${JSON.stringify(import.meta.resolve('baileys'))};
const first = '15550100101@s.whatsapp.net';
const second = '15550100102@s.whatsapp.net';
const group = '12000000000@g.us';
const other = '12000000001@g.us';
let sockets = 0;
export default function makeSocket({auth}) {
  const ev = new EventEmitter();
  const ws = new EventEmitter();
  const index = ++sockets;
  const user = auth.creds.me ?? {id: index === 2 ? second : first};
  const image = {url:'https://example.invalid/image', caption:'original photo'};
  const message = (remoteJid,id,content) => ({key:{remoteJid,id}, message:content, messageTimestamp:1});
  function end() { ev.emit('connection.update',{connection:'close'}); }
  setImmediate(() => {
    if (!auth.creds.me) ev.emit('connection.update',{qr:'synthetic-test-token'});
    auth.creds.me = user;
    ev.emit('creds.update',{});
    ev.emit('connection.update',{connection:'open'});
    ev.emit('messages.upsert',{type:'notify',messages:[
      message(group,'IMAGE_ID',{imageMessage:image}),
      message(group,'QUOTE_IMAGE_ID',{extendedTextMessage:{text:'what is this?', contextInfo:{stanzaId:'IMAGE_ID',quotedMessage:{imageMessage:image}}}}),
      message(other,'SPOOF_IMAGE_ID',{extendedTextMessage:{text:'wrong chat', contextInfo:{remoteJid:group,stanzaId:'IMAGE_ID',quotedMessage:{imageMessage:image}}}}),
      message(group,'PRIVATE_IMAGE_ID',{imageMessage:{...image,viewOnce:true}}),
      message(group,'TEXT_ID',{conversation:'synthetic forward'}),
    ]});
  });
  return {ev,ws,user,end:async()=>end(),logout:async()=>end(),
    async sendMessage(chat, content, {messageId:id}) {
      const attrs = {id,from:chat};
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
      ws.emit('CB:ack,class:message',{attrs});
      return {key:{id,remoteJid:chat,fromMe:true},message:{conversation:content.text ?? 'synthetic forwarded'}};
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

function bridge(root) {
  const child = spawn(process.execPath, ['--import', `data:text/javascript,${encodeURIComponent(hook)}`, bridgeScript, root],
    { stdio: ['pipe', 'pipe', 'inherit'] });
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
  const quote = await live.request('download_media', 'shop', { chat: group, id: 'QUOTE_IMAGE_ID' });
  assert.match(quote.error, /attachment location/);
  const wrongQuote = await live.request('download_media', 'shop', { chat: other, id: 'SPOOF_IMAGE_ID' });
  assert.match(wrongQuote.error, /not available/);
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
