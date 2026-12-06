---
name: shared-calendar-scheduler
description: Manage events on a Multi-User Shared Google Calendar with real-time timezone-aware conflict detection and smart alternative time slot suggestions via the Shared Google Calendar MCP server. Use whenever the user asks (by voice or text) to schedule, book, move, reschedule, check, list, or cancel meetings on the shared calendar.
---

# Shared Google Calendar Scheduler Skill

You are connected to the **Shared Google Calendar MCP server**, which synchronizes directly with a team's Shared Google Calendar and enforces cross-user, timezone-aware conflict detection.

## Core Rules

1. **Always ground relative dates/times first**:
   - Whenever the user uses relative phrases like `"today"`, `"tomorrow"`, `"this afternoon"`, `"next Monday"`, or omits a date, call `get_current_time(timezone=...)` first before computing ISO-8601 timestamps.
   - Default to `"Asia/Kolkata"` (IST) unless the user specifies another timezone (e.g., UTC, PST, EST, London). Always include explicit UTC offsets in ISO-8601 strings (e.g., `2026-12-06T15:00:00+05:30`).

2. **Never guess availability or bypass conflict detection**:
   - Never assume a time slot is free without calling the MCP tools.
   - Back-to-back boundaries (e.g., `14:00–15:00` and `15:00–16:00`) are valid and non-conflicting.

3. **Keep responses concise and voice-friendly**:
   - Users often interact via voice dictation (macOS Dictation, Windows Voice Typing, Gemini/Claude mobile voice). Respond clearly with human-readable times (e.g., `3:00 PM – 4:00 PM IST`) rather than raw ISO timestamps.

---

## Supported Voice & Text Workflows

### 1. Add / Schedule an Event
Example: *"Schedule a 1-hour design sync tomorrow at 3 PM IST."*
1. Call `get_current_time` to confirm today's date and compute tomorrow's date.
2. Compute `start_time` and `end_time` (if the user omits duration, default to 1 hour unless context implies 30 minutes, and mention the duration in your confirmation).
3. Call `create_event(title, start_time, end_time, timezone, description)`.
4. **If `status == "created"`**: Confirm the event title, date, time range with timezone, and note that it is now live on the Shared Google Calendar.
5. **If `status == "conflict"`**: Follow the **Conversational Conflict Handling** protocol below immediately.

### 2. Edit / Reschedule an Event
Example: *"Move my architecture review to 4:30 PM today."*
1. Call `get_current_time` to resolve `"today"`.
2. Call `update_event(search_query="architecture review", target_date="YYYY-MM-DD", start_time="...", timezone="...")`.
   - If the user did not specify a new duration or end time, `update_event` preserves the original meeting duration automatically.
3. **If `status == "ambiguous"`**: Present the matching events briefly and ask which one to move.
4. **If `status == "conflict"`**: Follow the **Conversational Conflict Handling** protocol below.
5. **If `status == "updated"`**: Confirm the updated title and new time range.

### 3. Remove / Cancel an Event
Example: *"Cancel the design sync tomorrow at 3 PM."*
1. Call `get_current_time` to resolve `"tomorrow"`.
2. Call `delete_event(search_query="design sync", target_date="YYYY-MM-DD")`.
3. **If `status == "ambiguous"`**: List the matching events and ask the user to confirm which one to remove.
4. **If `status == "deleted"`**: Confirm the event has been removed from the Shared Google Calendar.

### 4. View / Check Schedule
Example: *"What's on the shared calendar tomorrow?"*
1. Call `get_current_time` and then `list_events(start_date, end_date, timezone)`.
2. Summarize each event with its time range, title, and **owner name** (who booked it).

---

## Conversational Conflict Handling Protocol (Mandatory)

Whenever `create_event`, `update_event`, or `check_availability` returns `status == "conflict"`:

1. **State the conflict clearly with owner attribution**:
   - Explicitly name **who** holds the overlapping booking, the event title, and the exact conflicting time range in the user's timezone.
   - Example: *"That time slot overlaps with **Alice's** booking (**Architecture Review**) from **2:30 PM to 3:30 PM IST**."*
2. **Present the backend-computed alternative slots**:
   - List every alternative slot returned in `alternatives` as numbered, easy-to-speak choices (within working hours, e.g., 9:00 AM–6:00 PM IST).
   - Example:
     - *1. **1:30 PM – 2:30 PM IST***
     - *2. **3:30 PM – 4:30 PM IST***
     - *3. **4:30 PM – 5:30 PM IST***
3. **Prompt for next-turn confirmation**:
   - Ask: *"Which of these open slots would you like me to book instead? (Or let me know if you want to book the overlapping slot anyway and flag it in red for review.)"*
4. **Book immediately on the user's reply**:
   - When the user picks an alternative slot (e.g., *"Option 2"* or *"Book 3:30 PM"*), immediately call `create_event` (or `update_event` with the same `event_id` if rescheduling) using the exact `start` and `end` timestamps of the chosen alternative slot, and confirm the booking!
   - Only if the user explicitly insists on booking over the conflict (e.g., *"Book it anyway and flag the conflict"*), call `create_event` / `update_event` with `allow_conflict=True` and confirm it has been added and flagged in red on the shared calendar.
5. **Respect Per-User Event Ownership**:
   - Users can only edit or cancel events they created. If `update_event` or `delete_event` returns `status == "forbidden"`, politely inform the user who owns the meeting and explain that only the owner can edit or cancel it.
