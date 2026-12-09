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

// How long the green "✓ Saved" stays before the popup closes by itself.
const CLOSE_AFTER_MS = 2000;

// The tapped button itself shows the progress and the result, where the eye already is:
// "Saving…", then a green "✓ Saved" and the popup closes. An error goes below the buttons and
// the popup stays open, so the message can be read.
async function run(action, button) {
  const tab = await activeTab();
  if (!tab) return show("No open tab", false);
  const label = button.textContent;
  buttons.forEach((b) => (b.disabled = true));
  show("", true);
  button.textContent = action === "related" ? "Opening…" : "Saving…";
  let result;
  try {
    result = await chrome.runtime.sendMessage({ type: "chilli-popup", action, tabId: tab.id });
  } catch (error) {
    result = { ok: false, message: `Error: ${error.message}` };
  }
  if (result && result.ok) {
    if (action === "related") return window.close();
    button.textContent = "✓ Saved";
    button.classList.add("saved");
    setTimeout(() => window.close(), CLOSE_AFTER_MS);
    return; // the buttons stay disabled: the popup is about to close
  }
  button.textContent = label;
  buttons.forEach((b) => (b.disabled = false));
  show(result ? result.message : "No answer from the extension", false);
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

for (const action of ["save", "screenshot", "related"]) {
  const button = document.getElementById(action);
  button.addEventListener("click", () => run(action, button));
}
document.getElementById("options").addEventListener("click", (event) => {
  event.preventDefault();
  chrome.runtime.openOptionsPage();
  window.close();
});
