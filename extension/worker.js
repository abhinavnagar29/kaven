// TRAVO in Chrome. TRAVO runs on this computer; this connects it to a few tabs, and to nothing else (ADR 046).
// The rule that matters is kept here: only tabs in `mine` are ever touched. TRAVO opened them, or you handed them over.
const TRAVO = "127.0.0.1:8000";
const NEVER = /^(Browser|Storage|SystemInfo|Tethering|Extensions)\.|^Network\.(getCookies|getAllCookies|setCookies?|clearBrowser\w+|deleteCookies)$|^Page\.setDownloadBehavior$/;
let socket = null, working = false, queue = Promise.resolve();

const mine = async () => new Set((await chrome.storage.session.get("tabs")).tabs || []);
const remember = (tabs) => chrome.storage.session.set({ tabs: [...tabs] });
const isOn = async () => (await chrome.storage.local.get({ on: true })).on;
const send = (message) => { if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message)); };
const badge = (text, color) => { chrome.action.setBadgeText({ text }); if (color) chrome.action.setBadgeBackgroundColor({ color }); };
const ours = (url) => { try { const u = new URL(url); return ["127.0.0.1", "localhost", "[::1]"].includes(u.hostname) && ["8000", "8080", "8443"].includes(u.port); } catch { return false; } };

async function connect() {
  if (socket || !(await isOn()) || socket) return;
  const ws = socket = new WebSocket(`ws://${TRAVO}/chrome/extension`);
  const beat = setInterval(() => send({ beat: 1 }), 20000);  // also keeps Chrome from putting this worker to sleep
  ws.onopen = () => badge("");
  ws.onmessage = ({ data }) => answer(JSON.parse(data));
  ws.onclose = () => { clearInterval(beat); if (socket === ws) { socket = null; release(); } };
}

async function answer({ id, do: what, tab, session, method, params }) {
  try {
    let result = {};
    if (what === "start") result = await start();
    else if (what === "stop") await release();
    else if (what === "open") result = await inOrder(async () => adopt(await newTab()));
    else {
      if (!working || !(await mine()).has(tab)) throw new Error("not a tab of TRAVO's");
      if (what === "close") await chrome.tabs.remove(tab);
      else {
        if (NEVER.test(method)) throw new Error(`${method} is not allowed`);
        result = await chrome.debugger.sendCommand(session ? { tabId: tab, sessionId: session } : { tabId: tab }, method, params || {});
      }
    }
    send({ id, result: result || {} });
  } catch (error) { send({ id, error: String(error?.message || error) }); }
}

async function newTab() {
  const normal = await chrome.windows.getAll({ windowTypes: ["normal"] });
  if (!normal.length) return (await chrome.windows.create({ url: "about:blank" })).tabs[0].id;  // Chrome can run without a window
  const last = await chrome.windows.getLastFocused({ windowTypes: ["normal"] }).catch(() => normal[0]);
  return (await chrome.tabs.create({ url: "about:blank", active: true, windowId: last.id })).id;
}

const inOrder = (job) => (queue = queue.then(job, job));

async function start() {
  working = true;
  badge("ON", "#2e7d32");
  return inOrder(async () => {
    const tabs = await mine();
    for (const tab of [...tabs]) {
      try { await attach(tab); } catch { tabs.delete(tab); }  // closed meanwhile, or a page Chrome keeps to itself
    }
    await remember(tabs);
    return {};
  });
}

async function attach(tab) {
  if (ours((await chrome.tabs.get(tab)).url)) throw new Error("that is TRAVO's own page");
  await chrome.debugger.attach({ tabId: tab }, "1.3");
  const { targetInfo } = await chrome.debugger.sendCommand({ tabId: tab }, "Target.getTargetInfo");
  delete targetInfo.browserContextId;
  send({ attached: tab, info: targetInfo });
  return { targetId: targetInfo.targetId };
}

async function adopt(tab) {  // put it in the TRAVO group, so you can see which tabs are TRAVO's
  const tabs = await mine();
  let group;
  for (const t of tabs) { try { const g = (await chrome.tabs.get(t)).groupId; if (g > 0) { group = g; break; } } catch { /* closed */ } }
  try {
    group = await chrome.tabs.group({ tabIds: tab, ...(group ? { groupId: group } : {}) });
    await chrome.tabGroups.update(group, { title: "TRAVO", color: "orange" });
  } catch { /* a window without groups */ }
  await remember(tabs.add(tab));
  return working ? attach(tab) : {};
}

async function release() {
  working = false;
  badge("");
  for (const tab of await mine()) { try { await chrome.debugger.detach({ tabId: tab }); } catch { /* not attached */ } }
}

chrome.debugger.onEvent.addListener(({ tabId, sessionId }, method, params) => { if (working) send({ event: method, params, tab: tabId, session: sessionId }); });
chrome.debugger.onDetach.addListener(async ({ tabId }, reason) => {
  send({ detached: tabId });
  if (reason === "canceled_by_user") { send({ stopped: 1 }); release(); }  // Cancel on Chrome's yellow bar means stop
});
chrome.tabs.onRemoved.addListener((tab) => inOrder(async () => { const tabs = await mine(); if (tabs.delete(tab)) await remember(tabs); }));
chrome.tabs.onCreated.addListener((tab) => {  // a tab opened by one of TRAVO's tabs is TRAVO's too
  if (working && tab.openerTabId) inOrder(async () => { const tabs = await mine(); if (tabs.has(tab.openerTabId) && !tabs.has(tab.id)) await adopt(tab.id); }).catch(() => {});
});

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  (async () => {
    if (message.set !== undefined) { await chrome.storage.local.set({ on: message.set }); if (!message.set) { send({ stopped: 1 }); await release(); socket?.close(); socket = null; } }
    if (message.give) {
      if (ours((await chrome.tabs.get(message.give)).url)) return reply({ error: "This is TRAVO's own page." });
      await inOrder(() => adopt(message.give));
    }
    await connect();
    if (socket?.readyState === WebSocket.CONNECTING) await new Promise((done) => { socket.addEventListener("open", done); socket.addEventListener("close", done); });
    reply({ on: await isOn(), connected: socket?.readyState === WebSocket.OPEN, working, tabs: [...(await mine())] });
  })().catch((error) => reply({ error: String(error?.message || error) }));
  return true;
});

chrome.alarms.create("connect", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();
