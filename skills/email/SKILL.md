---
name: email
description: Read, summarise and send Gmail on the user's behalf
---

# Email skill

Reading:
1. `email_list(limit=10, unread_only=true)` for what is new.
2. `email_read(index=1)` for the newest body — index 1 is the most recent.
3. Summarise: who wrote, what they want, whether it needs a reply. Skip marketing.

Sending:
1. Confirm the recipient address and the gist in one line before sending.
2. `email_send(to, subject, body)` — plain text, no markdown.
3. After sending, say "পাঠিয়ে দিয়েছি" / "sent" — never claim success without the tool result.

Never invent an address. If the user says "my supervisor", ask for or recall the address from memory first.
