# LLM UI smells: audit and remediation plan

Checked against "LLM UI Smells & How to Avoid Them"
(https://gist.github.com/birep/bb865b2799d3f86d55fde62d7911afbb). The gist
lists eight smells: eyebrows, context leakage, fake badges, purple or aurora
styling, nested or tabbed cards, emoji decoration, marketing copy, and the
"tasteful AI" look. Its comments add three more: arrows used as icons,
hand-drawn logos, and frosted-glass styling.

Scope: the Telegram and Signal bot messages (`bot/`),
the web templates (`web/templates/`) and the stylesheets (`web/static/*.css`).

## Summary

| Smell | Where | Severity | Phase |
|---|---|---|---|
| Emoji on buttons and labels | `bot/approval.py` approval keyboards | High | 1 |
| Emoji as status marks (✓, ⚠️, 📖, ☕) | `bot/timelimits.py`, `bot/commands.py` | Medium | 2 |
| Arrow used as an icon (`📚 → Edu`, `→ {category}`) | `bot/approval.py` | Medium | 1 |
| Internals shown to users (database, cache, server, callback, profile ID) | bot strings | Medium | 2 |
| Frosted glass and 135° gradients | `web/static/style.css` header, `.btn-primary`, `.request-status-badge` | Low | 3 |
| Small uppercase letter-spaced labels | `.section-title`, `.sidebar-title`, `.stat-label`, `.hero-channel`, `.avatar-dd-label` | Low | 3 |
| Marketing copy, fake badges, monospace eyebrows, the "tasteful AI" look | none found | n/a | n/a |

Kept on purpose: the pulsing `.time-critical` bar. It shows real state (the
child's time is running out), which is the one case where the gist allows
animation.

## Phase 1: approval messages (done)

Steps 1–4 and 6 are done. Step 5 (sentence-case status headers) was not
attempted and is still open.

Every new-request notification carries 7 or 8 buttons, each starting with an
emoji: ▶️ ⚡ 📚 🎮 🚫 🔒. The follow-up keyboard after approving adds ↩️, plus
a toggle labelled only by an emoji and an arrow (`📚 → Edu`). On Signal the
buttons become text lines (`A 12 = 🎮 Approve Fun`), so the emoji also clutter
the reply-code list there.

Changes, all in `bot/approval.py` unless noted:

1. **Remove the emoji from every button label** (lines 79–99, 204, 255–257,
   357–359). The words already carry the meaning.
2. **Spell out the shortened labels.** "Allow Ch Edu" and "Allow Ch Fun"
   become "Allow channel (Edu)" and "Allow channel (Fun)". Telegram shows two
   buttons per row comfortably at that length.
3. **Give the category toggle a verb.** Replace `📚 → Edu` with
   `tr("Move to {category}")`, and the `→ {category}` toast with
   `tr("Moved to {category}")`.
4. **Stop checking the translated text to decide what to do.** Line 353 tests
   `status_label.startswith(self.tr("APPROVED"))`, which breaks if a
   translation changes. Set a variable when the action is chosen (for example
   `approved = True`) and branch on that instead.
5. **Optional: replace the all-caps status headers** ("APPROVED",
   "DENIED + CHANNEL BLOCKED") with sentence case, for example
   "Approved (Fun)" or "Denied, channel blocked". This is a judgment call:
   all caps does make the outcome easy to spot.
6. **Tests:** update any label assertions in `tests/test_signal_bot.py` and
   `tests/test_callback_router.py`. Add one test that builds each approval
   keyboard and checks that no button text contains emoji, so they don't
   creep back in.

Done when a request notification on Telegram and on Signal shows plain-text
buttons and all tests pass.

## Phase 2: other bot copy (done)

Steps 1–3 are done. The "Buy me a coffee" link is removed from `/help`, and
the "Full command reference" link now points to this fork's docs. Step 4 (log messages) was left as
planned.

1. **Status marks in `bot/timelimits.py`** (18 lines):
   - `✓ **Schedule configured**` and similar headers become a bold header
     without the mark.
   - `Start: 08:00 ✓` becomes `Start: 08:00`.
   - `Done ✓` becomes `Done`.
   - The `⚠️ You have…` warnings become a plain sentence. The next line
     already explains what will happen.
2. **`/help` footer in `bot/commands.py:222` and `:267`:** drop 📖 and ☕.
   Also decide whether the "Buy me a coffee" link to the upstream author's
   Ko-fi page belongs in this fork's bot. Credit could live in the README
   instead.
3. **Internals shown to parents.** Rewrite these strings in terms of what the
   parent sees:
   - "Invalid callback." becomes "This button is no longer valid."
   - "Video not found — it may have been removed from the database." becomes
     "That video is no longer in the list."
   - "Profile ID conflict with '{name}'…" becomes "A profile named like
     '{name}' already exists — try a different name."
   - In the `/shorts` and `/autoload` help, change "next cache refresh",
     "fetched from the server" and "without server requests" to say what the
     parent will notice, such as "within a few minutes" or "filters respond
     instantly".
4. **Log messages** in `main.py` and `bot/telegram_bot.py` use → in
   `logger.info` lines. Only operators read these, so leave them.

## Phase 3: web styles (done)

Steps 1–4 are done. `h3.section-title` is a size smaller than `h2` so that
sub-headings still read as such without capitals. The plan's scan missed the
mobile search button, which was a 🔍 written as an HTML entity. It is now a
line icon in the same style as the menu icons, with an accessible label.

Still open:
- The "Hide" pill buttons (`.section-collapse-btn`) are still small uppercase
  letter-spaced text.
- The ⏰ on the time's-up screens (`timesup.html`, `watch.html`) and the emoji
  in the toddler pages were left alone. Children see these screens.
- The hero banner (`.hero-channel`) didn't render with the sample data, so
  that change was not checked on screen.

The web UI copy is plain and specific, with no marketing language, so only
the styles need work.

1. **`header`** (`style.css:49`): replace the 135° translucent gradient and
   the `backdrop-filter: blur(16px)` with a solid `var(--bg-base)` and a
   bottom border.
2. **`.btn-primary`** (`style.css:157`): replace the 135° accent gradient with
   a solid `var(--accent)`, and use `var(--accent-dark)` on hover.
3. **`.request-status-badge`** (`style.css:501`): remove the backdrop blur.
   A solid background is easier to read over thumbnails.
4. **Uppercase letter-spaced labels:** review each one.
   - `.stat-label` is a real data label above a number, so it can stay.
   - `.hero-channel` and `.avatar-dd-label` are decorative and can go to
     normal case.
   - `.section-title` and `.sidebar-title` should become normal-case headings
     that rely on weight and size.
5. **Leave the palette alone.** Dark navy with a pink-red accent is not the
   gist's indigo/violet default.

Done when the pages look the same apart from the changes above. Compare
screenshots of home, search, watch, requests and time's-up before and after.

## Translations

Only English is in scope. The Norwegian file (`i18n/locales/nb.py`) is not
updated by this plan. Changed or new strings have no Norwegian entry, so
`i18n.t()` shows them in English, and the entries for the old strings are
simply no longer used.

## Not audited

- Cards nested inside cards in the web layout (gist smell 5). This needs a
  visual review of the rendered pages, not a search of the source.
- The toddler mode pages (`toddler_*.html`, `toddler.css`). Larger icons may
  be intended for a non-reading audience.
