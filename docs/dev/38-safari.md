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

## Next steps (on a Mac with Xcode)

1. Convert without copying the resources, so the project keeps pointing at `extension/`:

   ```
   xcrun safari-web-extension-converter extension \
     --project-location safari --app-name Chilli \
     --bundle-identifier pawelnowak.chilli --no-open
   ```

   (Check `--help` for the current flags: `--copy-resources` must stay off; macOS and iOS targets
   are both created by default.) Commit `safari/` without `xcuserdata` and `DerivedData`.
2. Signing: the owner's Apple Developer team in both app and extension targets.
3. macOS: run the Mac scheme, enable Chilli in Safari → Settings → Extensions (for a local build:
   Develop → Allow Unsigned Extensions). In the options enter the server and token (the owner types
   the token), then **Test connection**: it checks `permissions.request` for one origin and an
   authenticated fetch from the extension.
4. Check against the real server: save page, selection, link, screenshot (right-click and the
   toolbar), related badge and list. Things to watch in Safari: whether `chrome.*` calls return
   promises (if not, use `browser.*`), whether `tab.url`/`tab.title` are filled for sites without
   host access (the related badge needs them), and whether the background fetch to the server
   works without CORS headers.
5. iPhone and iPad: build the iOS scheme to the owner's device, enable the extension in Settings →
   Apps → Safari → Extensions, test the popup buttons. If the service worker dies on iOS, fall
   back to `background.scripts` with `persistent: false` for Safari only.
6. App Store: listing texts (adapt `docs/dev/chrome-web-store.md`), privacy answers (no data
   collected by the developer), screenshots from Mac, iPhone and iPad, review notes with the
   demo server and a demo token. Update `docs/extension-privacy.md` and
   `docs/guides/browser-extension.md` for Safari.
