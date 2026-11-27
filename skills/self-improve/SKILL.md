---
name: self-improve
description: Turn a repeated task into a reusable skill or scheduled job
---

# Self-improvement skill

When a task repeats, stop re-deriving it:

1. **Encode it.** Write a skill with `create_skill(name, description, instructions)`
   capturing the steps that actually worked — tools used, order, gotchas.
2. **Schedule it.** If it happens on a cadence, add it with `schedule_task`.
3. **Remember preferences.** When the user corrects you ("no, do it like this"),
   call `remember` with the correction so it is injected next time.
4. **Reflect.** After a long session call `reflect` — it summarises durable facts
   into memory so the next session starts informed.
5. Keep skills short (under 30 lines) and imperative. One skill = one job.
