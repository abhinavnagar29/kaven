const $ = (id) => document.getElementById(id);
let on = true, tab = null;

async function ask(message = {}) {
  const now = await chrome.runtime.sendMessage(message);
  if (now.error) { $("state").textContent = now.error; return; }
  on = now.on;
  $("state").textContent = !on ? "Turned off." : now.working ? "TRAVO is working in its tabs." : now.connected ? "Connected to TRAVO." : "TRAVO is not running. Start it first.";
  $("switch").textContent = !on ? "Turn on" : now.working ? "Stop TRAVO and turn off" : "Turn off";
  const has = now.tabs.includes(tab?.id);
  $("give").textContent = has ? "TRAVO may use this tab" : "Let TRAVO use this tab";
  $("give").disabled = !on || has || !/^https?:/.test(tab?.url || "");
}

$("switch").onclick = () => ask({ set: !on });
$("give").onclick = () => ask({ give: tab.id });
chrome.tabs.query({ active: true, currentWindow: true }).then(([t]) => { tab = t; ask(); });
