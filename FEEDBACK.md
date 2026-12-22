# Leadfinder: feedback (2026-12-11)

From Nitin and Claude, after reading the code. Nitin tracks these items. Leadfinder is already solid: Places search,
Instagram handle discovery, profile scoring, assignment to interns, statuses, notes, activity and spending caps. What's
missing is **the outreach step itself**. The plan for next week: marketing interns reach out **personally** to selected
businesses, especially ones doing something good (Oddbox is the example), and offer a free ad. Targeted and one at a
time: no bulk, no automation of sending.

Items 1-3 are wanted before the interns start; 4-5 can follow.

## 1. Draft a message, then open it in WhatsApp (the intern presses Send)

- A **Draft** button on the lead page. Haiku writes a short personal opener from the business's name, bio and recent post
  captions (`ig_views` already has them), plus the intern's "why them" note (item 2). The intern edits it in a text box.
- **Open in WhatsApp**: `window.open("https://web.whatsapp.com/send?phone=<intl digits>&text=<url-encoded>", "whatsapp")`.
  The fixed window name reuses one WhatsApp tab instead of opening a new one each time. WhatsApp opens the chat with the
  text typed in; **the intern presses Send.** This is WhatsApp's own click-to-chat, which is fine. Never script the Send:
  automating web.whatsapp.com breaks WhatsApp's terms and gets numbers banned.
- On open: save the message text as an "Our action" note and set the status to *contacted*.
- **Bug to fix first: the phone format.** We store Google's `nationalPhoneNumber` (`098765 43210`), but WhatsApp links need
  the international digits (`919876543210`). Add `places.internationalPhoneNumber` to `PLACES_FIELDS` (same Places price
  band), store it, and build the link from it: digits only, no `+`.
- **Instagram-first businesses:** Instagram DMs can't be pre-filled, so add a **Copy message** button, then open
  `https://ig.me/m/<handle>`.
- Use the channel the business invites. In India, "WhatsApp us" on a listing or bio is common and welcome. For US, UK and
  Australian businesses, prefer email or an Instagram DM.

## 2. "Why them": the selection rule

The score measures reach and need (followers, fresh posts, engagement, few reels), not "doing something good", which is
how we actually choose. Add a one-line **Why we chose them** field on the lead, written by the intern, with an optional
Haiku suggestion from the bio. It feeds the opener (item 1), and over time it shows which kinds of stories become
customers.

## 3. The free ad, tracked

- Free-ad states: not made, made, preview sent, accepted. Store the portal's **preview link** on the lead.
- **One free ad per business**: the tool refuses a second one.
- Add **ad sent** and **customer** to `STATUSES`, so the board measures results, not just replies.
- The ad stays private (a preview link only) until the owner says yes. Nothing is posted publicly without their approval.

## 4. One follow-up, on a date

When a lead is marked *contacted*, set "follow up on" (default +5 days) and give each intern a **Due today** list. Only one
follow-up; after that the lead closes itself if there's no reply.

## 5. Pacing that protects the numbers

- Show each intern's contacts today, with a soft limit (about 20 a day).
- Every message names something specific about the business. Identical pasted texts read as spam and get the number
  reported.
- *Not interested* means never contacted again.
- Interns use **company numbers** on WhatsApp Business with an adtwist profile, not their personal numbers, so the
  conversations stay with the company.

## Instagram token (known, no action now)

The tool borrows the dev Meta token from `~/.config/advert-tv/meta.json`. That's fine for now: it's only for Kaushal to
make quick progress. **Before anyone outside the team uses Leadfinder, this token is retired for marketing** and the tool
gets its own system user under the Adtwist app (Nitin, 2026-12-11).
