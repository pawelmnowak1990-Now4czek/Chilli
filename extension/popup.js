// Popup for Safari on iPhone and iPad, where there is no right-click menu and no keyboard shortcuts.
// background.js turns it on only there; in Chrome, Edge and Safari on macOS the toolbar button
// keeps saving in one click, without this popup.
//
// The popup only asks: background.js does the saving (the same code as the menu and the button)
// and answers with { ok, message }, shown here because on the iPhone the badge is easy to miss.

const statusBox = document.getElementById("status");
const buttons = document.querySelectorAll("button");

function show(message, ok) {
  statusBox.textContent = message;
  statusBox.className = ok ? "ok" : "error";
}

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

async function run(action) {
  const tab = await activeTab();
  if (!tab) return show("No open tab", false);
  buttons.forEach((button) => (button.disabled = true));
  show(action === "related" ? "Opening…" : "Saving…", true);
  try {
    const result = await chrome.runtime.sendMessage({ type: "chilli-popup", action, tabId: tab.id });
    if (action === "related" && result && result.ok) return window.close();
    show(result ? result.message : "No answer from the extension", Boolean(result && result.ok));
  } catch (error) {
    show(`Error: ${error.message}`, false);
  } finally {
    buttons.forEach((button) => (button.disabled = false));
  }
}

// Before the first save: is the server set (in the Chilli app or the options), and has Safari
// given access to it? The access button calls permissions.request straight from the tap, because
// browsers show the permission prompt only in response to a user gesture.
const accessButton = document.getElementById("access");
let serverOrigin = null;

async function checkAccess() {
  let status;
  try {
    status = await chrome.runtime.sendMessage({ type: "chilli-popup", action: "access" });
  } catch {
    return;
  }
  if (!status || !status.configured) {
    return show("Open the Chilli app (or Settings below) and enter your server and token", false);
  }
  if (!status.granted) {
    serverOrigin = status.origin;
    accessButton.textContent = `Allow access to ${new URL(status.origin).host}`;
    accessButton.hidden = false;
  }
}

accessButton.addEventListener("click", async () => {
  if (!serverOrigin) return;
  const granted = await chrome.permissions.request({ origins: [`${serverOrigin}/*`] }).catch(() => false);
  if (granted) {
    accessButton.hidden = true;
    show("Access granted: you can save now", true);
  } else {
    show("Without access to your server Chilli cannot save", false);
  }
});

checkAccess();

document.getElementById("save").addEventListener("click", () => run("save"));
document.getElementById("screenshot").addEventListener("click", () => run("screenshot"));
document.getElementById("related").addEventListener("click", () => run("related"));
document.getElementById("options").addEventListener("click", (event) => {
  event.preventDefault();
  chrome.runtime.openOptionsPage();
  window.close();
});
