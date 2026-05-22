// Popup: talks to the content script on the active tab.

async function getActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

async function send(cmd) {
  const tab = await getActiveTab();
  if (!tab?.url?.includes("linkedin.com/in/")) {
    return { error: "Open a LinkedIn profile's /recent-activity/all/ page first." };
  }
  try {
    return await chrome.tabs.sendMessage(tab.id, { cmd });
  } catch (e) {
    return { error: "Content script not loaded — reload the LinkedIn tab." };
  }
}

function setStatus(text) {
  document.getElementById("status").textContent = text;
}

async function refresh() {
  const res = await send("status");
  if (res?.error) {
    setStatus(res.error);
    return;
  }
  setStatus(`${res.running ? "scraping" : "idle"} — ${res.count} posts collected`);
}

document.getElementById("start").onclick = async () => {
  const res = await send("start");
  if (res?.error) return setStatus(res.error);
  setStatus(`scraping — ${res.count} posts so far`);
};

document.getElementById("stop").onclick = async () => {
  const res = await send("stop");
  if (res?.error) return setStatus(res.error);
  setStatus(`stopped — ${res.count} posts collected`);
};

document.getElementById("download").onclick = async () => {
  const res = await send("download");
  if (res?.error) return setStatus(res.error);
  setStatus(`downloaded ${res.count} posts`);
};

document.getElementById("reset").onclick = async () => {
  const res = await send("reset");
  if (res?.error) return setStatus(res.error);
  setStatus("reset");
};

refresh();
setInterval(refresh, 1500);
