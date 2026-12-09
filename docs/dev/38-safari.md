# 38. Safari extension (macOS, iPhone, iPad)

One `extension/` code base for Chrome, Edge and Safari. The Safari app is a thin Xcode wrapper that
points at `extension/` (no copy of the code).

## What was built (code)

- `background.js` checks for the `contextMenus` API. Safari on iOS has none, and calling it at load
  time would stop the whole background script. Without menus the toolbar button opens `popup.html`
  (Save, Save screenshot, Related saves, Settings); with menus (Chrome, Edge, Safari on macOS) the
  click still saves at once, with no popup. `commands` is checked the same way.
- `popup.html` / `popup.js`: the popup asks the background over `runtime.sendMessage` and shows the
  `{ ok, message }` answer, because on the iPhone the badge is easy to miss.
- Options and comments say "the browser" instead of "Chrome".
- `tests/test_extension.py`: the manifest points only at existing files, has no static popup, and
  `background.js` loads with and without `contextMenus` (run in node with a stub `chrome`).

API support was checked against MDN browser-compat-data: `tabs.captureVisibleTab`, `permissions`,
`optional_host_permissions` (Safari 15.5), `action`, `scripting`, `background.service_worker`
(Safari 15.4) are supported on macOS and iOS; `menus`/`contextMenus` is not supported on iOS.

## Decisions (owner, 2026-12-09)

- Bundle ID `pawelnowak.chilli`, extension `pawelnowak.chilli.extension`.
- Xcode project in `safari/`, referencing `../extension`.
- First release: Mac, iPhone and iPad. Tests and App Store screenshots on the owner's own devices,
  no simulators.

## Done on the owner's MacBook (2026-12-09)

- `xcrun safari-web-extension-converter extension --project-location safari --app-name Chilli
  --bundle-identifier pawelnowak.chilli --swift --no-open --no-prompt` (Xcode 27.2). The project
  file is Xcode's text format `safari/Chilli/Chilli.xcodeproj/project.xcproj`, readable and diffable.
  The converter named the extension `pawelnowak.chilli.Extension`; renamed to the decided
  `pawelnowak.chilli.extension` (project and `ViewController.swift`).
- Team `63N6N6N8KZ` on all targets, automatic signing. Set by picking the team in Xcode: the
  command-line `xcodebuild` from an agent session cannot use the owner's Xcode account, so device
  builds and the first signing happen in the Xcode window (Cmd+B / Cmd+R).
- macOS, tested by the owner against the real server: page, selection, link and screenshot saves
  arrive and are processed. For a quick test without the app, Safari → Settings → Developer → **Add
  Temporary Extension…** loads the `extension/` folder directly (gone after 24 h or a Safari quit).
  Safari asks once per site for access when the extension reads the selection.
- **Safari on iPhone reports a `contextMenus` object, but the menu never shows.** The first build
  therefore saved silently on a tap, with no popup. `background.js` now also asks
  `runtime.getPlatformInfo()`: `os === "ios"` means popup. Test: `menus:ios` variant in
  `tests/test_extension.py`.
- On iPhone and iPad the automatic related lookup is off: Safari showed an "additional permission
  required" banner on every page, because the extension read each page's address. The popup's
  **Related saves** button still works.
- **Share extension** (new target `Chilli Share (iOS)`, bundle ID `pawelnowak.chilli.share`): text,
  links, photos and screenshots from any app's Share sheet, one tap, a card that closes by itself.
  Code: `safari/Chilli/iOS (Share)/` (`ShareViewController.swift`, `SharedContent.swift`) and
  `Shared (Chilli)/` (`ChilliSettings.swift`: address in the App Group's UserDefaults, token in the
  keychain under `group.pawelnowak.chilli`; `ChilliClient.swift`: POST /capture). The iOS app opens
  into `SettingsView.swift` (address, token, Save and test connection). Tested by the owner on
  iPhone: link from X, link from Safari, selected text, screenshot. Selected text shared from Safari
  has no page address (Safari passes only the text).
- Owner's decision: native share extension now, not a Shortcut, because a second, non-technical
  person (with her own Chilli instance) will use it.

- **One setup for app, Share sheet and Safari (iPhone, iPad):** `background.js` asks the app
  (`runtime.sendNativeMessage`, `{"type": "settings"}`) and copies the answer into
  `storage.local`; `SafariWebExtensionHandler.swift` answers from `ChilliSettings` (the Safari
  extension target has the App Group too). Safari needs the `nativeMessaging` permission, Chrome must
  not get it (install warning, new review): Safari uses its own copy
  `safari/Chilli/Shared (Extension)/manifest.json` = the shared manifest plus `nativeMessaging`, and
  `tests/test_extension.py` fails when the two drift apart. The popup shows "Allow access to <your
  server>" when Safari has not granted host access yet. On the Mac the app answers with nothing and
  the options page stays the place for the server and token.

## How to run

- Tests (Chrome stays unchanged): `.venv/bin/pytest -q`.
- Compile check without signing: `xcodebuild -project safari/Chilli/Chilli.xcodeproj -scheme
  "Chilli (iOS)" -sdk iphonesimulator CODE_SIGNING_ALLOWED=NO build` (same with `Chilli (macOS)`).
- Device: open the project in Xcode, scheme `Chilli (iOS)` → the device, Cmd+R.

## Still to do

1. iPad: run on the owner's iPad; check that `getPlatformInfo()` says `ios` there too (popup).
2. Mac: the related-saves badge and list were not confirmed separately; the Mac extension target
   has no outgoing-network sandbox entitlement (fetches run in Safari, which worked in the test).
4. App Store: texts, privacy and review notes in `docs/dev/app-store.md`; screenshots on the
   owner's devices.
5. Version 1.1 (owner's decision, 2026-12-09: submit 1.0 first): Share sheet extension on the Mac
   and a settings screen in the Mac app, so the Mac Safari extension also takes its settings from
   the app.
