"use client";

import {
  AlertTriangle,
  Calendar,
  CalendarX2,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  Globe,
  Loader2,
  Lock,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { ConflictBanner } from "@/components/ConflictBanner";
import {
  ApiError,
  checkConflicts,
  ConflictApiError,
  createEvent,
  deleteEvent,
  updateEvent,
} from "@/lib/api";
import { getInitials, getUserColorTheme } from "@/lib/colors";
import {
  buildLocalDateTimeString,
  extractTimeHHMM,
  formatTime12hFromParts,
  getZonedParts,
  parseDateKey,
  SUPPORTED_TIMEZONES,
} from "@/lib/datetime";
import type {
  AlternativeSlot,
  CalendarEvent,
  ConflictDetailResponse,
} from "@/types/calendar";

interface EventModalProps {
  accessToken: string;
  currentUserEmail: string;
  currentUserName: string;
  defaultTimezone: string;
  initialEvent?: CalendarEvent | null;
  initialDateKey?: string;
  initialStartHour?: number;
  initialConfirmCancel?: boolean;
  onClose: () => void;
  onSaved: (
    action: "created" | "updated" | "deleted",
    eventTitle: string,
    flaggedConflict?: boolean
  ) => void;
}

const DURATION_PRESETS = [
  { label: "30 min", minutes: 30 },
  { label: "45 min", minutes: 45 },
  { label: "1 hr", minutes: 60 },
  { label: "1.5 hr", minutes: 90 },
  { label: "2 hr", minutes: 120 },
];

function timeToMinutes(hhmm: string): number {
  const [h, m] = hhmm.split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}

function minutesToTime(totalMin: number): string {
  const clamped = Math.min(Math.max(totalMin, 0), 23 * 60 + 59);
  const h = Math.floor(clamped / 60);
  const m = clamped % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

function formatDurationLabel(minutes: number): string {
  if (minutes <= 0) return "";
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h === 0) return `${m} min`;
  if (m === 0) return h === 1 ? "1 hr" : `${h} hrs`;
  return `${h}h ${m}m`;
}

export function EventModal({
  accessToken,
  currentUserEmail,
  currentUserName,
  defaultTimezone,
  initialEvent,
  initialDateKey,
  initialStartHour,
  initialConfirmCancel = false,
  onClose,
  onSaved,
}: EventModalProps) {
  const isEditing = Boolean(initialEvent);

  const ownerEmail = (initialEvent?.owner_email || currentUserEmail).toLowerCase();
  const ownerName = initialEvent?.owner_name || currentUserName;
  const ownerTheme = getUserColorTheme(ownerEmail);

  // Per-user ownership enforcement: only the creator can edit or delete their event
  const isOwner =
    !isEditing ||
    !initialEvent?.owner_email ||
    ownerEmail === "unknown@calendar.google.com" ||
    ownerEmail === currentUserEmail.trim().toLowerCase();

  const initTimezone = initialEvent?.timezone || defaultTimezone;
  const initDate = initialEvent
    ? getZonedParts(initialEvent.start, initTimezone).dateKey
    : initialDateKey || getZonedParts(new Date(), defaultTimezone).dateKey;

  const pad2 = (n: number) => String(n).padStart(2, "0");
  const defaultStartHour = initialStartHour ?? 10;
  const initStart = initialEvent
    ? extractTimeHHMM(initialEvent.start, initTimezone)
    : `${pad2(defaultStartHour)}:00`;
  const initEnd = initialEvent
    ? extractTimeHHMM(initialEvent.end, initTimezone)
    : `${pad2(Math.min(defaultStartHour + 1, 23))}:00`;

  const [title, setTitle] = useState(initialEvent?.title || "");
  const [dateKey, setDateKey] = useState(initDate);
  const [startTime, setStartTime] = useState(initStart);
  const [endTime, setEndTime] = useState(initEnd);
  const [timezone, setTimezone] = useState(initTimezone);
  const [description, setDescription] = useState(initialEvent?.description || "");

  const [conflict, setConflict] = useState<ConflictDetailResponse | null>(null);
  const [isCheckingConflict, setIsCheckingConflict] = useState(false);
  const [slotVerifiedFree, setSlotVerifiedFree] = useState(false);
  const [appliedSlotNote, setAppliedSlotNote] = useState<string | null>(null);

  const [isSaving, setIsSaving] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(initialConfirmCancel);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const activeDurationMin = useMemo(() => {
    if (!startTime || !endTime) return 0;
    return timeToMinutes(endTime) - timeToMinutes(startTime);
  }, [startTime, endTime]);

  const humanSummary = useMemo(() => {
    if (!dateKey || !startTime || !endTime || activeDurationMin <= 0) return null;
    const d = parseDateKey(dateKey);
    const dayStr = d.toLocaleDateString("en-US", {
      weekday: "long",
      month: "short",
      day: "numeric",
    });
    const [sh, sm] = startTime.split(":").map(Number);
    const [eh, em] = endTime.split(":").map(Number);
    const tzShort =
      SUPPORTED_TIMEZONES.find((z) => z.value === timezone)?.short || timezone;
    return `${dayStr} · ${formatTime12hFromParts(sh, sm)} – ${formatTime12hFromParts(
      eh,
      em
    )} (${formatDurationLabel(activeDurationMin)}, ${tzShort})`;
  }, [dateKey, startTime, endTime, activeDurationMin, timezone]);

  // Real-time debounced conflict check (only needed when user can edit/create)
  useEffect(() => {
    if (!isOwner) return;
    if (!dateKey || !startTime || !endTime) return;
    if (endTime <= startTime) {
      setConflict(null);
      setSlotVerifiedFree(false);
      return;
    }

    let cancelled = false;
    const timer = setTimeout(async () => {
      setIsCheckingConflict(true);
      try {
        const res = await checkConflicts(accessToken, {
          start: buildLocalDateTimeString(dateKey, startTime),
          end: buildLocalDateTimeString(dateKey, endTime),
          timezone,
          exclude_event_id: initialEvent?.id,
        });
        if (!cancelled) {
          if (res.conflict) {
            setConflict(res);
            setSlotVerifiedFree(false);
            setAppliedSlotNote(null);
          } else {
            setConflict(null);
            setSlotVerifiedFree(true);
          }
        }
      } catch {
        // Authoritative conflict check still runs on Save
      } finally {
        if (!cancelled) setIsCheckingConflict(false);
      }
    }, 280);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [isOwner, accessToken, dateKey, startTime, endTime, timezone, initialEvent?.id]);

  const handleStartTimeChange = (nextStart: string) => {
    const prevDuration = activeDurationMin > 0 ? activeDurationMin : 60;
    setStartTime(nextStart);
    setEndTime(minutesToTime(timeToMinutes(nextStart) + prevDuration));
    setAppliedSlotNote(null);
  };

  const handleApplyDuration = (minutes: number) => {
    if (!startTime) return;
    setEndTime(minutesToTime(timeToMinutes(startTime) + minutes));
    setAppliedSlotNote(null);
  };

  const handleApplyAlternative = (slot: AlternativeSlot) => {
    const startParts = getZonedParts(slot.start, slot.timezone);
    const endParts = getZonedParts(slot.end, slot.timezone);
    setDateKey(startParts.dateKey);
    setStartTime(
      `${String(startParts.hour).padStart(2, "0")}:${String(
        startParts.minute
      ).padStart(2, "0")}`
    );
    setEndTime(
      `${String(endParts.hour).padStart(2, "0")}:${String(
        endParts.minute
      ).padStart(2, "0")}`
    );
    setTimezone(slot.timezone);
    setConflict(null);
    setErrorMsg(null);
    setSlotVerifiedFree(true);
    setAppliedSlotNote(`Applied open slot: ${slot.label}`);
  };

  const submitEvent = async (allowConflict: boolean) => {
    setErrorMsg(null);

    if (!title.trim()) {
      setErrorMsg("Please enter a title for your event.");
      return;
    }
    if (endTime <= startTime) {
      setErrorMsg("End time needs to be later than the start time.");
      return;
    }

    setIsSaving(true);
    try {
      const payload = {
        title: title.trim(),
        start: buildLocalDateTimeString(dateKey, startTime),
        end: buildLocalDateTimeString(dateKey, endTime),
        timezone,
        description: description.trim(),
        allow_conflict: allowConflict,
      };

      if (isEditing && initialEvent) {
        const updated = await updateEvent(accessToken, initialEvent.id, payload);
        onSaved("updated", payload.title, Boolean(updated.has_conflict));
      } else {
        const created = await createEvent(accessToken, payload);
        onSaved("created", payload.title, Boolean(created.has_conflict));
      }
    } catch (err) {
      if (err instanceof ConflictApiError) {
        setConflict(err.conflict);
        setSlotVerifiedFree(false);
        setAppliedSlotNote(null);
      } else if (err instanceof ApiError) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg("Something went wrong while saving. Please try again.");
      }
    } finally {
      setIsSaving(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await submitEvent(false);
  };

  const handleDelete = async () => {
    if (!initialEvent) return;
    setIsDeleting(true);
    setErrorMsg(null);
    try {
      await deleteEvent(accessToken, initialEvent.id);
      onSaved("deleted", initialEvent.title);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Could not delete this event."
      );
      setIsDeleting(false);
    }
  };

  // =========================================================================
  // Read-Only View when viewing a meeting scheduled by ANOTHER team member
  // =========================================================================
  if (isEditing && !isOwner && initialEvent) {
    const tzLabel =
      SUPPORTED_TIMEZONES.find((z) => z.value === timezone)?.label || timezone;
    const agenda = (initialEvent.description || "").trim();

    return (
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="event-modal-title"
        className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-[2px] p-4"
        onClick={onClose}
      >
        <div
          className="w-full max-w-lg rounded-2xl bg-white shadow-2xl border border-slate-200 overflow-hidden max-h-[92vh] flex flex-col"
          onClick={(e) => e.stopPropagation()}
        >
          {/* Header */}
          <div className="flex items-start justify-between gap-3 px-6 py-4 border-b border-slate-200/80">
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2
                  id="event-modal-title"
                  className="text-lg font-bold text-slate-900 break-words"
                >
                  {initialEvent.title}
                </h2>
                {initialEvent.has_conflict && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-red-600 text-white text-xs font-bold">
                    <AlertTriangle className="h-3 w-3" />
                    Overlap
                  </span>
                )}
              </div>
              {humanSummary && (
                <p className="text-sm font-medium text-indigo-700 mt-1 flex items-center gap-1.5">
                  <Calendar className="h-4 w-4 shrink-0" />
                  <span>{humanSummary}</span>
                </p>
              )}
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close dialog"
              className="h-9 w-9 inline-flex items-center justify-center rounded-xl text-slate-500 hover:text-slate-900 hover:bg-slate-100 transition shrink-0"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          <div className="p-6 space-y-4 overflow-y-auto">
            {/* Conflict Overlap Warning if this meeting overlaps another */}
            {initialEvent.has_conflict && (
              <div
                role="alert"
                className="rounded-xl border border-red-300 bg-red-50 p-3.5 text-sm text-red-900 flex items-start gap-2.5"
              >
                <AlertTriangle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" />
                <div>
                  <div className="font-bold text-red-950">Overlapping Schedule</div>
                  {initialEvent.conflict_with && initialEvent.conflict_with.length > 0 ? (
                    <p className="text-xs text-red-800 mt-0.5">
                      Overlaps with: {initialEvent.conflict_with.join(", ")}
                    </p>
                  ) : (
                    <p className="text-xs text-red-800 mt-0.5">
                      This event overlaps another booking on the shared calendar.
                    </p>
                  )}
                </div>
              </div>
            )}

            {/* Owner Attribution */}
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 flex items-center justify-between gap-3">
              <div className="flex items-center gap-3 min-w-0">
                <span
                  className={`h-9 w-9 rounded-full flex items-center justify-center text-xs font-bold shrink-0 ${ownerTheme.badgeBg} ${ownerTheme.badgeText}`}
                >
                  {getInitials(ownerName, ownerEmail)}
                </span>
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-slate-900 truncate">
                    Scheduled by {ownerName}
                  </div>
                  <div className="text-xs text-slate-600 truncate">{ownerEmail}</div>
                </div>
              </div>
              <div className="flex items-center gap-1.5 text-xs text-slate-500 shrink-0">
                <Globe className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">{tzLabel.split(" (")[0]}</span>
              </div>
            </div>

            {/* Meeting Agenda / Notes */}
            <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600">
                <FileText className="h-3.5 w-3.5 text-indigo-600" />
                <span>Meeting Agenda &amp; Notes</span>
              </div>
              {agenda ? (
                <p className="text-sm text-slate-800 whitespace-pre-wrap leading-relaxed">
                  {agenda}
                </p>
              ) : (
                <p className="text-sm text-slate-400 italic">
                  No agenda or notes were added for this meeting.
                </p>
              )}
            </div>

            {/* Ownership Lock Notice */}
            <div className="rounded-xl bg-slate-100/80 border border-slate-200 px-3.5 py-2.5 flex items-center gap-2 text-xs text-slate-700">
              <Lock className="h-3.5 w-3.5 text-slate-500 shrink-0" />
              <span>
                View only — only <strong>{ownerName}</strong> ({ownerEmail}) can edit
                or cancel this meeting.
              </span>
            </div>
          </div>

          <div className="px-6 py-4 border-t border-slate-200/80 flex items-center justify-between gap-3 bg-slate-50/50">
            <div>
              {initialEvent.html_link && (
                <a
                  href={initialEvent.html_link}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-sm font-semibold text-indigo-600 hover:text-indigo-800 hover:underline"
                >
                  <span>Open in Google Calendar</span>
                  <ExternalLink className="h-4 w-4" />
                </a>
              )}
            </div>
            <button
              type="button"
              onClick={onClose}
              className="h-10 px-5 text-sm font-semibold text-slate-800 bg-white border border-slate-300 hover:bg-slate-50 rounded-xl transition"
            >
              Close
            </button>
          </div>
        </div>
      </div>
    );
  }

  // =========================================================================
  // Editable Create / Edit Form (New Event or Own Event)
  // =========================================================================
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="event-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-[2px] p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl rounded-2xl bg-white shadow-2xl border border-slate-200 overflow-hidden max-h-[92vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200/80">
          <div>
            <h2
              id="event-modal-title"
              className="text-lg font-bold text-slate-900"
            >
              {isEditing ? "Edit Your Event" : "Schedule an Event"}
            </h2>
            {humanSummary ? (
              <p className="text-xs sm:text-sm font-medium text-indigo-700 mt-0.5 flex items-center gap-1.5">
                <Calendar className="h-3.5 w-3.5 shrink-0" />
                <span>{humanSummary}</span>
              </p>
            ) : (
              <p className="text-xs text-slate-600 mt-0.5">
                Pick a title, date, time, and optional agenda below.
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="h-9 w-9 inline-flex items-center justify-center rounded-xl text-slate-500 hover:text-slate-900 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Form Body */}
        <form onSubmit={handleSubmit} className="p-6 space-y-5 overflow-y-auto">
          {/* Event Title */}
          <div>
            <label
              htmlFor="event-title"
              className="block text-sm font-semibold text-slate-800 mb-1.5"
            >
              Event title <span className="text-rose-600">*</span>
            </label>
            <input
              id="event-title"
              type="text"
              required
              autoFocus
              placeholder="e.g., Design Sync, Client Demo, Sprint Review"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full h-11 rounded-xl border border-slate-300 px-3.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-600/30 focus:border-indigo-600 transition"
            />
          </div>

          {/* Date, Start & End Time */}
          <div className="space-y-2.5">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <label
                  htmlFor="event-date"
                  className="block text-sm font-semibold text-slate-800 mb-1.5"
                >
                  Date
                </label>
                <input
                  id="event-date"
                  type="date"
                  required
                  value={dateKey}
                  onChange={(e) => {
                    setDateKey(e.target.value);
                    setAppliedSlotNote(null);
                  }}
                  className="w-full h-11 rounded-xl border border-slate-300 px-3 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600/30 focus:border-indigo-600"
                />
              </div>
              <div>
                <label
                  htmlFor="event-start"
                  className="block text-sm font-semibold text-slate-800 mb-1.5"
                >
                  Starts
                </label>
                <input
                  id="event-start"
                  type="time"
                  required
                  value={startTime}
                  onChange={(e) => handleStartTimeChange(e.target.value)}
                  className="w-full h-11 rounded-xl border border-slate-300 px-3 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600/30 focus:border-indigo-600"
                />
              </div>
              <div>
                <label
                  htmlFor="event-end"
                  className="block text-sm font-semibold text-slate-800 mb-1.5"
                >
                  Ends
                </label>
                <input
                  id="event-end"
                  type="time"
                  required
                  value={endTime}
                  onChange={(e) => {
                    setEndTime(e.target.value);
                    setAppliedSlotNote(null);
                  }}
                  className="w-full h-11 rounded-xl border border-slate-300 px-3 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600/30 focus:border-indigo-600"
                />
              </div>
            </div>

            {/* Quick Duration Presets */}
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              <span className="inline-flex items-center gap-1 text-xs font-medium text-slate-600 mr-1">
                <Clock className="h-3.5 w-3.5 text-slate-400" />
                Duration:
              </span>
              {DURATION_PRESETS.map((preset) => {
                const isActive = activeDurationMin === preset.minutes;
                return (
                  <button
                    key={preset.minutes}
                    type="button"
                    onClick={() => handleApplyDuration(preset.minutes)}
                    className={`px-2.5 py-1 rounded-lg text-xs font-semibold border transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                      isActive
                        ? "bg-indigo-600 text-white border-indigo-600 shadow-sm"
                        : "bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100 hover:border-slate-300"
                    }`}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Live Availability Feedback */}
          <div>
            {endTime <= startTime && (
              <div className="rounded-xl bg-rose-50 border border-rose-200 px-3.5 py-2.5 text-xs sm:text-sm font-medium text-rose-800">
                End time must be after start time.
              </div>
            )}

            {isCheckingConflict && endTime > startTime && (
              <div className="inline-flex items-center gap-2 text-xs sm:text-sm text-slate-600">
                <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
                <span>Checking if everyone is free...</span>
              </div>
            )}

            {!isCheckingConflict &&
              !conflict &&
              slotVerifiedFree &&
              endTime > startTime && (
                <div className="inline-flex items-center gap-2 text-xs sm:text-sm font-semibold text-emerald-800 bg-emerald-50 border border-emerald-200 rounded-xl px-3.5 py-2">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                  <span>
                    {appliedSlotNote ||
                      "This time slot is open — no conflicts found."}
                  </span>
                </div>
              )}
          </div>

          {/* Conflict Banner with One-Click Alternatives + Schedule Anyway (Red Flag) */}
          {conflict && (
            <ConflictBanner
              conflict={conflict}
              onApplyAlternative={handleApplyAlternative}
              onBookAnyway={() => submitEvent(true)}
              isBookingAnyway={isSaving}
            />
          )}

          {/* Timezone & Owner Row */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="event-tz"
                className="block text-sm font-semibold text-slate-800 mb-1.5"
              >
                Time zone
              </label>
              <select
                id="event-tz"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                className="w-full h-11 rounded-xl border border-slate-300 px-3 text-sm text-slate-900 bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/30 focus:border-indigo-600"
              >
                {SUPPORTED_TIMEZONES.map((tz) => (
                  <option key={tz.value} value={tz.value}>
                    {tz.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <span className="block text-sm font-semibold text-slate-800 mb-1.5">
                {isEditing ? "Booked by" : "Booking as"}
              </span>
              <div className="h-11 flex items-center justify-between gap-2 rounded-xl bg-slate-50 border border-slate-200 px-3">
                <div className="flex items-center gap-2 min-w-0">
                  <span
                    className={`h-6 w-6 rounded-full flex items-center justify-center text-[11px] font-bold shrink-0 ${ownerTheme.badgeBg} ${ownerTheme.badgeText}`}
                  >
                    {getInitials(ownerName, ownerEmail)}
                  </span>
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-900 truncate">
                      {ownerName}
                    </div>
                    <div className="text-[11px] text-slate-600 truncate">
                      {ownerEmail}
                    </div>
                  </div>
                </div>
                {initialEvent?.html_link && (
                  <a
                    href={initialEvent.html_link}
                    target="_blank"
                    rel="noreferrer"
                    title="Open in Google Calendar"
                    className="p-1 text-indigo-600 hover:text-indigo-800 shrink-0"
                  >
                    <ExternalLink className="h-4 w-4" />
                  </a>
                )}
              </div>
            </div>
          </div>

          {/* Meeting Agenda / Notes */}
          <div>
            <label
              htmlFor="event-desc"
              className="block text-sm font-semibold text-slate-800 mb-1.5"
            >
              Meeting agenda &amp; notes{" "}
              <span className="font-normal text-slate-500">(visible on calendar)</span>
            </label>
            <textarea
              id="event-desc"
              rows={3}
              placeholder="Write the meeting purpose, agenda points, or link..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-600/30 focus:border-indigo-600 resize-none"
            />
          </div>

          {errorMsg && (
            <div
              role="alert"
              className="rounded-xl bg-rose-50 border border-rose-200 px-3.5 py-2.5 text-sm font-medium text-rose-800"
            >
              {errorMsg}
            </div>
          )}

          {/* Cancel Meeting Confirmation Callout */}
          {isEditing && confirmDelete && (
            <div
              role="alert"
              className="rounded-xl bg-rose-50 border-2 border-rose-300 p-4 flex flex-wrap items-center justify-between gap-3"
            >
              <div className="min-w-0 flex-1">
                <p className="text-sm font-bold text-rose-950">
                  Cancel &ldquo;{initialEvent?.title}&rdquo;?
                </p>
                <p className="text-xs text-rose-800 mt-0.5">
                  This removes the meeting from the shared Google Calendar for everyone.
                </p>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => setConfirmDelete(false)}
                  className="px-3 py-2 text-xs font-semibold text-slate-700 bg-white border border-slate-300 hover:bg-slate-50 rounded-lg transition"
                >
                  Keep meeting
                </button>
                <button
                  type="button"
                  onClick={handleDelete}
                  disabled={isDeleting}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-white bg-rose-600 hover:bg-rose-700 disabled:opacity-60 rounded-lg shadow-sm transition"
                >
                  {isDeleting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  <span>Yes, cancel meeting</span>
                </button>
              </div>
            </div>
          )}

          {/* Footer Buttons */}
          <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-slate-200/80">
            <div>
              {isEditing && !confirmDelete && (
                <button
                  type="button"
                  onClick={() => setConfirmDelete(true)}
                  disabled={isSaving || isDeleting}
                  className="inline-flex items-center gap-1.5 h-10 px-3.5 text-sm font-semibold text-rose-700 bg-rose-50 hover:bg-rose-100 border border-rose-200 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 transition"
                >
                  <CalendarX2 className="h-4 w-4" />
                  <span>Cancel meeting</span>
                </button>
              )}
            </div>

            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={onClose}
                className="h-10 px-4 text-sm font-semibold text-slate-700 bg-white border border-slate-300 hover:bg-slate-50 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
              >
                Close
              </button>
              <button
                type="submit"
                disabled={isSaving || isDeleting || endTime <= startTime}
                className="inline-flex items-center gap-2 h-10 px-5 text-sm font-semibold text-white bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 rounded-xl shadow-sm shadow-indigo-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 focus-visible:ring-offset-2 transition"
              >
                {isSaving && <Loader2 className="h-4 w-4 animate-spin" />}
                <span>{isEditing ? "Save changes" : "Book event"}</span>
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
