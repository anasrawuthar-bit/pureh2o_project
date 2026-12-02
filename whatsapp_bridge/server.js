/* PureH2O's deliberately small WhatsApp Web bridge. Run `npm install` once,
 * then `npm start`. Session data and chat metadata stay local in .wwebjs_auth. */
const express = require('express');
const qrcode = require('qrcode');
const { Client, LocalAuth } = require('whatsapp-web.js');
const app = express(); app.use(express.json({ limit: '1mb' }));
const port = Number(process.env.WA_BRIDGE_PORT || 3001);
let qrDataUrl = '', lastError = '', state = 'initializing', connected = false;
let queue = Promise.resolve(); const chats = new Map();
const client = new Client({ authStrategy: new LocalAuth({ clientId: 'pureh2o' }), puppeteer: { headless: process.env.WA_HEADLESS !== 'false', args: ['--no-sandbox', '--disable-setuid-sandbox'] } });
function iso(ts) { return new Date((Number(ts) || Date.now() / 1000) * 1000).toISOString(); }
const phoneByChat = new Map();

function phoneFromId(id) {
    const match = /^(\d{5,15})@c\.us$/.exec(String(id || ''));
    return match ? '+' + match[1] : '';
}

async function resolvePhone(chatId) {
    const direct = phoneFromId(chatId);
    if (direct) return direct;
    if (phoneByChat.has(chatId)) return phoneByChat.get(chatId);
    if (!connected || !String(chatId).endsWith('@lid')) return '';
    if (client.getContactLidAndPhone) {
        try {
            const [mapping] = await client.getContactLidAndPhone([chatId]);
            const phone = phoneFromId(mapping?.pn || '');
            if (phone) {
                phoneByChat.set(chatId, phone);
                return phone;
            }
        } catch {
            // Some linked contacts do not have a phone mapping in this session.
        }
    }
    try {
        const contact = await client.getContactById(chatId);
        const phone = phoneFromId(contact?.id?._serialized);
        if (phone) {
            phoneByChat.set(chatId, phone);
            return phone;
        }
    } catch {}
    return '';
}

function formatBody(raw) {
    const text = String(raw?.body || '').trim();
    if (text) return text;
    if (raw?.hasMedia) return `[${raw.type || 'Media'}]`;
    return '';
}

function messageKey(id) {
    if (id?._serialized) return id._serialized;
    const remote = typeof id?.remote === 'string' ? id.remote : id?.remote?._serialized;
    return remote && id.id ? [id.fromMe, remote, id.id].join('_') : '';
}

function addMessage(raw, status) {
    const chatId = raw.fromMe ? raw.to : raw.from;
    const id = messageKey(raw.id);
    if (!chatId || !id || chatId === 'status@broadcast' || chatId.endsWith('@g.us')) return;
    const ignoredTypes = ['e2e_notification', 'notification_template', 'protocol', 'ciphertext', 'revoked'];
    if (ignoredTypes.includes(raw.type)) return;
    const body = formatBody(raw);
    if (!body) return;
    const chat = chats.get(chatId) || {
        id: chatId,
        name: raw._data?.notifyName || raw._data?.pushname || phoneFromId(chatId) || phoneByChat.get(chatId) || 'WhatsApp contact',
        messages: [],
    };
    const existing = chat.messages.find(message => message.id === id);
    if (existing) {
        const ticks = ['pending', 'sent', 'delivered', 'read'];
        if (ticks.indexOf(status) > ticks.indexOf(existing.status)) existing.status = status;
        return;
    }
    const message = {
        id, body, fromMe: !!raw.fromMe, timestamp: iso(raw.timestamp),
        status: status || (raw.fromMe ? 'sent' : 'received'),
    };
    chat.messages.push(message);
    chat.messages.sort((left, right) => left.timestamp.localeCompare(right.timestamp));
    chat.messages = chat.messages.slice(-300);
    const latest = chat.messages[chat.messages.length - 1];
    chat.lastMessage = latest.body;
    chat.lastTimestamp = latest.timestamp;
    chats.set(chatId, chat);
    if (chatId.endsWith('@lid') && !phoneByChat.has(chatId)) {
        resolvePhone(chatId).catch(() => {});
    }
}

let syncingChats = false;
async function syncRecentChats() {
    if (!connected || syncingChats) return;
    syncingChats = true;
    try {
        // Serializing every chat through getChats() also loads group metadata.
        // Read the linked session's direct chats independently of those requests.
        const recent = await client.pupPage.evaluate(() =>
            window.require('WAWebCollections').Chat.getModelsArray()
                .filter(chat => ['c.us', 'lid'].includes(chat.id?.server))
                .map(chat => ({
                    id: chat.id._serialized,
                    name: chat.name || chat.contact?.pushname || '',
                    phoneId: chat.contact?.phoneNumber?._serialized,
                    messages: chat.msgs.getModelsArray().slice(-300).map(msg => ({
                        id: { _serialized: msg.id.toString() },
                        fromMe: msg.id.fromMe, to: chat.id._serialized, from: chat.id._serialized,
                        type: msg.type, body: msg.type === 'chat' ? msg.body : msg.caption,
                        hasMedia: ['image', 'video', 'document', 'audio', 'ptt', 'sticker'].includes(msg.type),
                        timestamp: msg.t, ack: msg.ack,
                    })),
                })));
        for (const chat of recent) {
            const phone = phoneFromId(chat.phoneId);
            if (phone) phoneByChat.set(chat.id, phone);
            for (const message of chat.messages) {
                addMessage(message, message.fromMe ? ackStatus(message.ack) : 'received');
            }
            const existing = chats.get(chat.id);
            if (existing && chat.name) existing.name = chat.name;
        }
    } catch (e) {
        console.error('WhatsApp chat sync failed:', e.message);
    } finally {
        syncingChats = false;
    }
}

// WhatsApp hydrates its local history asynchronously after the ready event.
setInterval(syncRecentChats, 15000).unref();

client.on('qr', async qr => { state = 'qr'; connected = false; qrDataUrl = await qrcode.toDataURL(qr, { margin: 1, width: 320 }); });
client.on('authenticated', () => { state = 'authenticated'; });
client.on('ready', () => { state = 'connected'; connected = true; qrDataUrl = ''; lastError = ''; syncRecentChats(); });
client.on('auth_failure', e => { state = 'initialize_failed'; lastError = String(e); connected = false; });
client.on('disconnected', e => { state = 'disconnected'; lastError = String(e || 'Disconnected'); connected = false; });
client.on('message_create', message => addMessage(message));
function ackStatus(ack) { return ack >= 3 ? 'read' : ack >= 2 ? 'delivered' : ack >= 1 ? 'sent' : 'pending'; }
client.on('message_ack', (message, ack) => addMessage(message, ackStatus(ack)));
function status() { return { ok:true, mode:'whatsapp-web.js', connected, initialized:state !== 'initializing', initializing:state === 'initializing', status:state, qrAvailable:!!qrDataUrl, qrDataUrl, lastError }; }
app.get('/api/health', (_, res) => res.json({ ok:true })); app.get('/api/session/status', (_, res) => res.json(status()));
app.post('/api/session/restart', async (_, res) => { try { await client.destroy(); connected=false; qrDataUrl=''; state='initializing'; client.initialize(); res.json(status()); } catch(e) { lastError=String(e); res.status(500).json(status()); } });
app.post('/api/session/logout', async (_, res) => { try { await client.logout(); connected=false; qrDataUrl=''; state='initializing'; client.initialize(); res.json(status()); } catch(e) { lastError=String(e); res.status(500).json(status()); } });

app.get('/api/conversations', (_, res) => {
    const conversations = [...chats.values()].map(c => ({
        id: c.id, name: c.name, phone: phoneFromId(c.id) || phoneByChat.get(c.id) || '',
        lastMessage: c.lastMessage, lastTimestamp: c.lastTimestamp,
    })).sort((a, b) => String(b.lastTimestamp).localeCompare(String(a.lastTimestamp)));
    res.json({ ok: true, conversations });
});

app.get('/api/conversations/:id/messages', async (req, res) => {
    const id = req.params.id;
    res.json({ ok: true, phone: await resolvePhone(id), messages: chats.get(id)?.messages || [] });
});

app.post('/api/messages/send', async (req, res) => {
    const to = String(req.body.to || '').trim();
    const message = String(req.body.message || '').trim();
    const chatId = /^\d{5,20}@(lid|c\.us)$/.test(to) ? to : null;
    const digits = /^[+\d\s().-]+$/.test(to) ? to.replace(/\D/g, '') : '';
    if ((!chatId && !/^\d{5,15}$/.test(digits)) || !message) {
        return res.status(400).json({ ok: false, message: 'Select a WhatsApp contact or enter a valid international phone number.' });
    }
    if (!connected) return res.status(409).json({ ok: false, message: 'WhatsApp is not connected.' });
    const delay = Math.max(2, Math.min(120, Number(req.body.delaySeconds) || 6));
    const jitter = Math.max(0, Math.min(60, Number(req.body.jitterSeconds) || 0));
    const sending = queue.then(async () => {
        await new Promise(resolve => setTimeout(resolve, (delay + Math.random() * jitter) * 1000));
        if (chatId) return client.sendMessage(chatId, message);
        const recipient = await client.getNumberId(digits);
        if (!recipient) throw new Error('Recipient is not registered on WhatsApp.');
        return client.sendMessage(recipient._serialized, message);
    });
    queue = sending.catch(() => {});
    try {
        const sent = await sending;
        if (!sent) throw new Error('WhatsApp returned no message.');
        addMessage(sent, 'sent');
        const phone = chatId ? phoneFromId(chatId) || phoneByChat.get(chatId) || '' : '+' + digits;
        const messageId = messageKey(sent.id);
        return res.json({ ok: true, id: messageId, messageId, phone });
    } catch (error) {
        console.error('WhatsApp send failed:', error.message);
        const detail = error.message === 'Recipient is not registered on WhatsApp.'
            ? error.message : 'WhatsApp could not send this message. Check the chat before retrying.';
        return res.status(502).json({ ok: false, message: detail });
    }
});
client.initialize(); app.listen(port, '127.0.0.1', () => console.log(`PureH2O WhatsApp bridge on ${port}`));
