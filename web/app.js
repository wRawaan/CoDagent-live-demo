'use strict';
const REPO_URL = '';                       // put your GitHub URL here to show a "View the code" link in the About box
const QUICK_TEXTS = ['yes', 'cancel', 'change address', 'online', 'cod', 'any discount?', 'where is my parcel?'];

const $ = (selector) => document.querySelector(selector);
const rupees = (n) => '\u20b9' + Number(n).toLocaleString('en-IN');
const clock = (iso) => new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
const stamp = (iso) => new Date(iso).toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
let engine = null, state = null, phone = null, scenarioKey = null, language = 'english', shownLines = 0, pending = null;

function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name === 'class') node.className = value;
    else if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? '' : value);
  }
  for (const child of children.flat()) if (child !== undefined && child !== null && child !== false) node.append(child);
  return node;
}
function toast(text) {
  const box = $('#toast'); box.textContent = text; box.className = 'show';
  clearTimeout(toast.t); toast.t = setTimeout(() => { box.className = ''; }, 3200);
}
function fail(error) {
  $('#spin').hidden = true; $('#ltitle').textContent = 'The demo could not start'; $('#lmsg').textContent = ''; $('#lerr').textContent = error.message || String(error);
}
async function run(op, args) {
  try { return await engine.call(op, args); } catch (error) { toast(error.message); throw error; }
}

/* ---------- the customer pickers and the phone ---------- */
function renderPicker() {
  $('#picker').replaceChildren(...state.scenarios.map((s) => h('button', { class: 'scn' + (s.key === scenarioKey ? ' on' : ''), onclick: () => startScenario(s.key) },
    h('b', {}, s.name), h('span', {}, s.title), h('em', {}, 'Order ' + rupees(s.price) + ' \u2192'))));
}
function renderChips() {
  $('#chips').replaceChildren(...(phone ? QUICK_TEXTS.map((text) => h('button', { type: 'button', onclick: () => sendText(text) }, text)) : []));
}
async function renderPhone() {
  const chat = $('#chat');
  if (!phone) { $('#ostrip').hidden = true; return; }
  const conversation = await run('conversation', { phone });
  const customer = state.customers.find((c) => c.phone === phone);
  $('#pname').textContent = customer ? customer.name : phone; $('#pnum').textContent = '+' + phone.slice(0, 2) + ' ' + phone.slice(2, 7) + ' ' + phone.slice(7);
  $('#av').textContent = (customer ? customer.name : '?')[0];
  const last = conversation.orders[conversation.orders.length - 1];
  const strip = $('#ostrip');
  if (last) {
    strip.replaceChildren(...[h('span', {}, 'Order #' + last.id + ' \u00b7 ' + last.item + ' \u00b7 ' + rupees(last.total_inr)),
      h('span', { class: 'chip ' + (last.payment_method === 'PREPAID' ? 'good' : '') }, last.payment_method === 'PREPAID' ? 'prepaid' : 'cash on delivery'),
      h('span', { class: 'chip ' + ({ CONFIRMED: 'good', CANCELLED: 'bad', PLACED: 'warn' }[last.status] || '') }, last.status.toLowerCase()),
      conversation.orders.length > 1 ? h('span', { style: 'color:var(--muted)' }, '+' + (conversation.orders.length - 1) + ' earlier') : null].filter(Boolean));
    strip.hidden = false;
  } else strip.hidden = true;
  chat.replaceChildren(...conversation.lines.map(messageNode));
  if (conversation.lines.length !== shownLines) { chat.scrollTop = chat.scrollHeight; shownLines = conversation.lines.length; }
}
function messageNode(line) {
  const mine = line.dir === 'in';
  const buttons = (line.buttons || []).map((b) => h('button', { class: 'wabtn', type: 'button', onclick: () => sendButton(b.id, b.title) }, b.title));
  if (line.pay) {
    if (line.pay.state === 'PAYMENT_PENDING' || line.pay.state === 'OFFERED') buttons.push(h('button', { class: 'wabtn pay', type: 'button', onclick: () => openPay(line.pay) }, 'Pay ' + rupees(line.pay.amount_inr)));
    else if (line.pay.state === 'PAID') buttons.push(h('div', { class: 'wabtn done' }, 'Paid \u2713'));
  }
  return h('div', { class: 'msg ' + (mine ? 'in' : 'out') + (line.template === 'agent.reply' ? ' agent' : '') },
    h('div', { class: 'bubble' }, line.text), h('div', { class: 'time' }, clock(line.at)), buttons.length ? h('div', { class: 'btns' }, buttons) : null);
}
async function refresh() {
  state = await run('snapshot');
  const stamped = stamp(state.now); $('#clock').textContent = 'demo time: ' + stamped;
  renderPicker(); await renderPhone(); refreshConsole();
}
function refreshConsole() {
  const frame = $('#console').contentWindow;
  if (frame && typeof frame.load === 'function') frame.load();
}
async function startScenario(key) {
  const result = await run('start_scenario', { key });
  phone = result.phone; scenarioKey = key; shownLines = 0;
  const spec = state.scenarios.find((s) => s.key === key);
  $('#story').replaceChildren(h('b', {}, 'What to try: '), spec.story); $('#story').hidden = false;
  renderChips(); await refresh();
  if (spec.key === 'rahul') toast('Nothing has been sent about a discount yet: it is waiting in the shop console');
}
async function sendButton(id, title) { await run('send', { phone, button_id: id, button_title: title }); await refresh(); }
async function sendText(text) { if (!phone || !text.trim()) return; await run('send', { phone, text }); await refresh(); }

/* ---------- paying ---------- */
function openPay(pay) {
  pending = pay;
  $('#payamt').textContent = rupees(pay.amount_inr); $('#payorder').textContent = 'Order #' + pay.order_id;
  $('#paydlg').showModal();
}
async function pay(amount) {
  $('#paydlg').close();
  const result = await run('pay', { order_id: pending.order_id, amount_inr: amount });
  toast({ applied: 'Payment received: the order is now prepaid and confirmed', duplicate: 'That payment was already processed', ignored: 'Nothing to do for that payment' }[result.status] || result.status);
  await refresh();
}
$('#payok').addEventListener('click', () => pay(pending.amount_inr));
$('#paycancel').addEventListener('click', () => $('#paydlg').close());

/* ---------- the header: time, language, restart, about ---------- */
for (const button of document.querySelectorAll('[data-skip]')) button.addEventListener('click', async () => {
  const result = await run('advance', { hours: Number(button.dataset.skip) });
  toast(result.messages ? result.messages + ' new message' + (result.messages > 1 ? 's' : '') + ' sent' : 'Time moved forward: nothing was due');
  await refresh();
});
for (const button of document.querySelectorAll('#lang button')) button.addEventListener('click', async () => {
  language = button.dataset.lang; await run('language', { language });
  for (const b of document.querySelectorAll('#lang button')) b.classList.toggle('on', b === button);
  toast(language === 'english' ? 'New messages will be in English' : 'New messages will be in Hinglish');
});
$('#reset').addEventListener('click', async () => {
  if (!confirm('Restart the demo? This clears everything in your sandbox.')) return;
  state = await run('init', { now: new Date().toISOString(), language }); phone = null; scenarioKey = null; shownLines = 0;
  $('#story').hidden = true; $('#chat').replaceChildren(h('div', { class: 'empty' }, 'Choose a customer above to place their order.'));
  $('#pname').textContent = 'Pick a customer above'; $('#pnum').textContent = 'their conversation with the shop appears here'; $('#av').textContent = '?';
  renderChips(); await refresh();
});
$('#aboutbtn').addEventListener('click', () => $('#aboutdlg').showModal()); $('#aboutclose').addEventListener('click', () => $('#aboutdlg').close());
if (REPO_URL) { const link = $('#repolink'); link.href = REPO_URL; link.hidden = false; }
$('#composer').addEventListener('submit', async (event) => { event.preventDefault(); const box = $('#msg'); const text = box.value; box.value = ''; await sendText(text); });
for (const button of document.querySelectorAll('#mtabs button')) button.addEventListener('click', () => {
  $('#app').dataset.pane = button.dataset.pane; for (const b of document.querySelectorAll('#mtabs button')) b.classList.toggle('on', b === button);
});

/* ---------- start ---------- */
(async function boot() {
  try {
    engine = await createEngine((message) => { $('#lmsg').textContent = message; });
    state = await engine.call('init', { now: new Date().toISOString(), language });
  } catch (error) { fail(error); return; }
  window.__liveDemo = {                    // the shop console calls this instead of a server; what the shop does may change the customer's phone
    api: async (method, path, body) => {
      const out = await engine.call('api', { method, path, body });
      if (method !== 'GET') { state = await engine.call('snapshot'); await renderPhone(); }
      return out;
    },
  };
  $('#console').src = 'console.html';
  $('#loader').hidden = true; $('#app').hidden = false; $('#clockbox').hidden = false;
  renderPicker(); renderChips(); $('#clock').textContent = 'demo time: ' + stamp(state.now);
})();
