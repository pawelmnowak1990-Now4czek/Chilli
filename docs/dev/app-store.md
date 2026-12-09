# App Store listing (Safari extension and iOS app)

Everything needed to publish Chilli in the App Store for Mac, iPhone and iPad. The maintainer does
the steps that need an account; the texts below are ready to paste. The Xcode project is
`safari/Chilli/` (see `docs/dev/38-safari.md`).

## Steps for the maintainer

1. [App Store Connect](https://appstoreconnect.apple.com) → **Apps** → **+** → **New App**:
   platforms iOS and macOS, name (below), primary language English, bundle ID `pawelnowak.chilli`,
   SKU `chilli`.
2. In Xcode: **Product → Archive** with the scheme `Chilli (iOS)` and a real device or "Any iOS
   Device" selected, then **Distribute App → App Store Connect → Upload**. The same with `Chilli
   (macOS)`. Raise `MARKETING_VERSION` / `CURRENT_PROJECT_VERSION` for each new upload.
3. Fill the listing, privacy and review notes as below, add the screenshots, **Add for Review**.
4. After approval: add the App Store link to `docs/guides/browser-extension.md`,
   `docs/guides/ios-shortcuts.md`, the README and `docs/guides/beginners.md`.

## Listing

- **Name** (max 30): Chilli Knowledge Base (chosen by the owner, available on 2026-12-09). On the
  home screen and in the Share sheet the app is still called "Chilli".
- **Subtitle** (max 30): Save anything, recall with AI
- **Category:** Productivity (secondary: Utilities)
- **Price:** Free. No in-app purchases.
- **Keywords** (max 100, comma separated, no spaces):
  `knowledge base,second brain,self-hosted,bookmarks,read later,notes,MCP,Claude,screenshot,clipper`
- **Promotional text** (max 170): Save a page, a selection, a link or a screenshot to your own
  Chilli server in one tap. Your AI describes it; your assistant finds it again when you need it.
- **Description:**

```
Chilli is a free, open-source knowledge base you host yourself. This app sends what you are looking
at to your own Chilli server in one tap; the AI model you chose describes it there, and your AI
assistant (Claude, Cursor and other MCP clients) can search it later.

On iPhone and iPad
• Share sheet: select text, a link, a photo or a screenshot in any app, tap Share → Chilli. A small
  card says "Saved" and closes by itself. No folders, tags or titles.
• Safari extension: save the page or the selected text, take a screenshot of the page, and see the
  saves you already have about it.

On Mac
• Safari extension: one click on the toolbar icon saves the selection or the page; the right-click
  menu saves a link, a selection or a screenshot of the tab. The icon shows how many related saves
  you already have for the page.

Requires your own Chilli server (Docker, a small VPS or a home machine). Setup guide:
https://github.com/pawelmnowak1990-Now4czek/chilli

Privacy: Chilli talks only to the server address you enter. No accounts, no analytics, no tracking,
nothing is sent to the developer.
```

- **Support URL:** https://github.com/pawelmnowak1990-Now4czek/chilli/issues
- **Marketing URL:** https://github.com/pawelmnowak1990-Now4czek/chilli
- **Privacy policy URL:**
  https://github.com/pawelmnowak1990-Now4czek/chilli/blob/main/docs/extension-privacy.md
- **Copyright:** 2026 Paweł Nowak
- **Age rating:** answer "None" everywhere (4+).

## App Privacy

**Data Not Collected.** Apple counts data as collected when the developer or a third party can access
it. Chilli sends saves only to the server the user runs and configures; the developer never receives
anything, and there are no analytics or crash-reporting SDKs.

Export compliance: the app uses only the system's HTTPS (`ITSAppUsesNonExemptEncryption` = NO in both
app targets), so no documentation is needed.

## Screenshots

Taken on the maintainer's own devices (no simulators), in light mode, with demo data:

| Device | Size (portrait) | Screens |
| --- | --- | --- |
| iPhone 6.9" (required) | 1320 × 2868 | Share sheet with Chilli, "Saved" card, Safari popup, app settings |
| iPad 13" (required for iPad) | 2064 × 2752 | the same four |
| Mac | 2880 × 1800 | toolbar save with ✓, right-click menu, related saves list, options |

A device screenshot at native resolution already has the right size for its class; other iPhone and
iPad sizes are scaled down from these by App Store Connect.

## Notes for the reviewer

```
Chilli needs the user's own self-hosted server. For review, use the demo server:

Server address: https://<demo server address>
Capture token: <demo token>

iPhone/iPad: open the Chilli app, enter the address and token, tap "Save and test connection"
(it shows "Connected"). Then in Safari select some text, tap Share → Chilli; a card shows
"Saved to Chilli". Safari extension: Settings → Apps → Safari → Extensions → Chilli, then in Safari
tap the extensions button → Chilli → Save to Chilli.

Mac: Safari → Settings → Extensions → turn on Chilli → Settings, enter the same address and token,
click Save and Test connection, then click the Chilli toolbar icon on any page.

The extension asks for host access only to the server address the user enters, because every user
runs their own server at their own address.
```

The demo instance (`/opt/chilli-demo` on the maintainer's VPS, also used for the Edge review) must
stay up until both reviews are done. The maintainer fills in its address and a token himself.
