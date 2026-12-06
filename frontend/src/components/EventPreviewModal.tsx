"use client";

import {
  AlertTriangle,
  AlignLeft,
  Calendar,
  CalendarX2,
  CheckCircle2,
  ExternalLink,
  Loader2,
  Lock,
  MessageSquare,
  Pencil,
  Send,
  Trash2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import {
  deleteEvent,
  deleteOverlapMessage,
  fetchOverlapMessages,
  postOverlapMessage,
} from "@/lib/api";
import { formatOwnerDisplayName, getUserColorTheme } from "@/lib/colors";
import {
  formatEventTimeRange,
  getZonedParts,
  SUPPORTED_TIMEZONES,
} from "@/lib/datetime";
import type { CalendarEvent, OverlapMessage } from "@/types/calendar";

export interface PopoverAnchorRect {
  top: number;
  left: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

interface EventPreviewModalProps {
  event: CalendarEvent;
  allEvents: CalendarEvent[];
  anchorRect?: PopoverAnchorRect | null;
  accessToken: string;
  currentUserEmail: string;
  timezone: string;
  duplicateNameSet: Set<string>;
  initialConfirmCancel?: boolean;
  onClose: () => void;
  onEdit: (event: CalendarEvent) => void;
  onDeleted: (eventTitle: string) => void;
}

const POPOVER_GAP = 12;
const VIEWPORT_MARGIN = 12;
const DEFAULT_CARD_WIDTH = 450;
const DEFAULT_CARD_HEIGHT = 320;

function computePopoverPosition(
  anchor: PopoverAnchorRect | null | undefined,
  cardWidth: number,
  cardHeight: number
): { top: number; left: number } {
  const vw = typeof window !== "undefined" ? window.innerWidth : 1280;
  const vh = typeof window !== "undefined" ? window.innerHeight : 800;

  if (!anchor) {
    return {
      top: Math.max(VIEWPORT_MARGIN, Math.round((vh - cardHeight) / 2)),
      left: Math.max(VIEWPORT_MARGIN, Math.round((vw - cardWidth) / 2)),
    };
  }

  let left = anchor.right + POPOVER_GAP;
  if (left + cardWidth + VIEWPORT_MARGIN > vw) {
    const leftCandidate = anchor.left - cardWidth - POPOVER_GAP;
    if (leftCandidate >= VIEWPORT_MARGIN) {
      left = leftCandidate;
    } else {
      left = Math.max(VIEWPORT_MARGIN, vw - cardWidth - VIEWPORT_MARGIN);
    }
  }

  let top = anchor.top - 12;
  if (top + cardHeight + VIEWPORT_MARGIN > vh) {
    top = vh - cardHeight - VIEWPORT_MARGIN;
  }
  top = Math.max(VIEWPORT_MARGIN, top);

  return { top: Math.round(top), left: Math.round(left) };
}

function formatShortTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString([], {
      hour: "numeric",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export function EventPreviewModal({
  event,
  allEvents,
  anchorRect,
  accessToken,
  currentUserEmail,
  timezone,
  duplicateNameSet,
  initialConfirmCancel = false,
  onClose,
  onEdit,
  onDeleted,
}: EventPreviewModalProps) {
  const [confirmCancel, setConfirmCancel] = useState(initialConfirmCancel);
  const [isDeleting, setIsDeleting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Human-to-human Overlap Coordination Notes (only active when overlapping)
  const [messages, setMessages] = useState<OverlapMessage[]>([]);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [draftNote, setDraftNote] = useState("");
  const [sendingNote, setSendingNote] = useState(false);
  const [noteError, setNoteError] = useState<string | null>(null);

  const cardRef = useRef<HTMLDivElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const [coords, setCoords] = useState<{ top: number; left: number }>(() =>
    computePopoverPosition(anchorRect, DEFAULT_CARD_WIDTH, DEFAULT_CARD_HEIGHT)
  );

  const normalizedMe = currentUserEmail.trim().toLowerCase();
  const ownerEmail = (event.owner_email || "").trim().toLowerCase();
  const isOwner =
    !ownerEmail ||
    ownerEmail === "unknown@calendar.google.com" ||
    ownerEmail === normalizedMe;

  const isConflicting = Boolean(event.has_conflict);
  const nowMs = Date.now();
  const isCompleted = new Date(event.end).getTime() <= nowMs;
  const isInProgress =
    !isCompleted &&
    new Date(event.start).getTime() <= nowMs &&
    nowMs < new Date(event.end).getTime();
  const relatedIds = useMemo(
    () => (Array.isArray(event.conflict_event_ids) ? event.conflict_event_ids : []),
    [event.conflict_event_ids]
  );

  // If viewing another user's overlapping event, find OUR OWN overlapping event so we can act on it directly
  const myOverlappingEvent = useMemo(() => {
    if (!isConflicting || isOwner || relatedIds.length === 0) return null;
    const relatedSet = new Set(relatedIds);
    return (
      allEvents.find(
        (ev) =>
          relatedSet.has(ev.id) &&
          (ev.owner_email || "").trim().toLowerCase() === normalizedMe
      ) || null
    );
  }, [isConflicting, isOwner, relatedIds, allEvents, normalizedMe]);

  const loadMessages = useCallback(
    async (silent = false) => {
      if (!isConflicting || !accessToken) return;
      if (!silent) setLoadingMessages(true);
      try {
        const list = await fetchOverlapMessages(accessToken, event.id, relatedIds);
        setMessages(Array.isArray(list) ? list : []);
      } catch {
        // Keep current list on transient polling errors
      } finally {
        if (!silent) setLoadingMessages(false);
      }
    },
    [isConflicting, accessToken, event.id, relatedIds]
  );

  // Load overlap coordination notes + live-refresh every 4s while popup stays open
  useEffect(() => {
    if (!isConflicting) return;
    loadMessages(false);
    const interval = setInterval(() => {
      if (document.visibilityState === "visible") {
        loadMessages(true);
      }
    }, 4000);
    return () => clearInterval(interval);
  }, [isConflicting, loadMessages]);

  // Keep popover positioned cleanly beside the meeting block whenever content height changes
  useLayoutEffect(() => {
    const updatePosition = () => {
      const rect = cardRef.current?.getBoundingClientRect();
      const width = rect?.width || DEFAULT_CARD_WIDTH;
      const height = rect?.height || DEFAULT_CARD_HEIGHT;
      setCoords(computePopoverPosition(anchorRect, width, height));
    };

    updatePosition();
    window.addEventListener("resize", updatePosition);
    return () => window.removeEventListener("resize", updatePosition);
  }, [anchorRect, event.id, confirmCancel, messages.length]);

  const theme = getUserColorTheme(ownerEmail);
  const isDup = duplicateNameSet.has((event.owner_name || "").trim().toLowerCase());
  const ownerDisplay = formatOwnerDisplayName(event.owner_name, ownerEmail, isDup);

  const startParts = getZonedParts(event.start, timezone);
  const fullDayLabel = new Date(
    startParts.year,
    startParts.month - 1,
    startParts.day,
    12,
    0,
    0
  ).toLocaleDateString("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
  });
  const timeRange = formatEventTimeRange(event.start, event.end, timezone);
  const tzShort =
    SUPPORTED_TIMEZONES.find((z) => z.value === timezone)?.short || timezone;

  const agendaText = (event.description || "").trim();

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const handleConfirmCancel = async () => {
    setIsDeleting(true);
    setErrorMsg(null);
    try {
      await deleteEvent(accessToken, event.id);
      onDeleted(event.title);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Could not cancel this meeting."
      );
      setIsDeleting(false);
    }
  };

  const handleSendNote = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = draftNote.trim();
    if (!cleaned || sendingNote) return;

    setSendingNote(true);
    setNoteError(null);
    try {
      const created = await postOverlapMessage(
        accessToken,
        event.id,
        cleaned,
        relatedIds
      );
      setMessages((prev) => [...prev, created]);
      setDraftNote("");
      setTimeout(() => {
        messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
      }, 50);
    } catch (err) {
      setNoteError(
        err instanceof Error ? err.message : "Failed to send note."
      );
    } finally {
      setSendingNote(false);
    }
  };

  const handleDeleteNote = async (msgId: string) => {
    try {
      await deleteOverlapMessage(accessToken, event.id, msgId);
      setMessages((prev) => prev.filter((m) => m.id !== msgId));
    } catch {
      // Ignore if already removed
    }
  };

  return (
    /* Transparent click-outside layer — NO dim and NO background blur */
    <div
      role="dialog"
      aria-modal="false"
      aria-labelledby="event-preview-title"
      className="fixed inset-0 z-50 bg-transparent"
      onClick={onClose}
    >
      <div
        ref={cardRef}
        style={{ top: `${coords.top}px`, left: `${coords.left}px` }}
        className="fixed w-[min(450px,calc(100vw-24px))] max-h-[calc(100vh-24px)] overflow-y-auto rounded-[28px] bg-[#f0f4f9] shadow-[0_12px_36px_rgba(15,23,42,0.22),0_2px_8px_rgba(15,23,42,0.08)] border border-slate-200/90"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Action Icon Bar (Google Calendar style) */}
        <div className="flex items-center justify-end gap-1 px-4 pt-3.5 pb-1">
          {isOwner && (
            <>
              <button
                type="button"
                onClick={() => onEdit(event)}
                title="Edit your meeting"
                aria-label="Edit your meeting"
                className="h-9 w-9 inline-flex items-center justify-center rounded-full text-slate-700 hover:bg-slate-200/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
              >
                <Pencil className="h-[18px] w-[18px]" />
              </button>
              <button
                type="button"
                onClick={() => setConfirmCancel((v) => !v)}
                title="Cancel your meeting"
                aria-label="Cancel your meeting"
                className={`h-9 w-9 inline-flex items-center justify-center rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 transition ${
                  confirmCancel
                    ? "bg-rose-100 text-rose-700"
                    : "text-slate-700 hover:bg-rose-100 hover:text-rose-700"
                }`}
              >
                <Trash2 className="h-[18px] w-[18px]" />
              </button>
            </>
          )}

          {event.html_link && (
            <a
              href={event.html_link}
              target="_blank"
              rel="noreferrer"
              title="Open in Google Calendar"
              aria-label="Open in Google Calendar"
              className="h-9 w-9 inline-flex items-center justify-center rounded-full text-slate-700 hover:bg-slate-200/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
            >
              <ExternalLink className="h-[18px] w-[18px]" />
            </a>
          )}

          <button
            type="button"
            onClick={onClose}
            title="Close"
            aria-label="Close"
            className="h-9 w-9 inline-flex items-center justify-center rounded-full text-slate-700 hover:bg-slate-200/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition ml-1"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Clean Google-style Content Rows */}
        <div className="px-6 pb-6 pt-1 space-y-4">
          {/* Row 1: Color Square + Title + Date/Time */}
          <div className="flex items-start gap-4">
            <span
              aria-hidden="true"
              className={`mt-2 h-4 w-4 rounded-[5px] shrink-0 ${
                isCompleted
                  ? "bg-emerald-600"
                  : isConflicting
                  ? "bg-red-600"
                  : theme.dot
              }`}
            />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 flex-wrap">
                <h2
                  id="event-preview-title"
                  className="text-[22px] font-normal text-slate-900 leading-snug break-words"
                >
                  {event.title}
                </h2>
                {isCompleted && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-600 text-white text-[11px] font-semibold">
                    <CheckCircle2 className="h-3 w-3" />
                    Completed
                  </span>
                )}
                {!isCompleted && isInProgress && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-indigo-600 text-white text-[11px] font-semibold">
                    <span className="h-1.5 w-1.5 rounded-full bg-white animate-pulse" />
                    In progress
                  </span>
                )}
                {!isCompleted && isConflicting && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-red-600 text-white text-[11px] font-semibold">
                    <AlertTriangle className="h-3 w-3" />
                    Overlap
                  </span>
                )}
              </div>
              <p className="text-sm text-slate-700 mt-0.5">
                {fullDayLabel} &middot; {timeRange} ({tzShort})
              </p>
            </div>
          </div>

          {/* Row 2: Agenda / Notes */}
          {agendaText && (
            <div className="flex items-start gap-4">
              <AlignLeft className="h-[18px] w-[18px] text-slate-600 shrink-0 mt-0.5" />
              <p className="text-sm text-slate-800 whitespace-pre-wrap leading-relaxed break-words">
                {agendaText}
              </p>
            </div>
          )}

          {/* Row 3: Shared Calendar & Creator */}
          <div className="flex items-start gap-4">
            <Calendar className="h-[18px] w-[18px] text-slate-600 shrink-0 mt-0.5" />
            <div className="min-w-0">
              <div className="text-sm text-slate-900">Team Shared Calendar</div>
              <div className="text-xs text-slate-600 mt-0.5">
                Created by:{" "}
                <span className="font-medium text-slate-800">{ownerDisplay}</span>
              </div>
            </div>
          </div>

          {/* Inline Cancel Meeting Confirmation (Owner Only) */}
          {isOwner && confirmCancel && (
            <div
              role="alert"
              className="rounded-2xl bg-white border border-rose-200 p-4 shadow-sm space-y-3"
            >
              <div>
                <p className="text-sm font-semibold text-rose-950">
                  Cancel this meeting?
                </p>
                <p className="text-xs text-slate-600 mt-0.5">
                  This removes &ldquo;{event.title}&rdquo; from Google Calendar for
                  everyone.
                </p>
              </div>
              {errorMsg && (
                <p className="text-xs font-medium text-rose-700">{errorMsg}</p>
              )}
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setConfirmCancel(false)}
                  disabled={isDeleting}
                  className="px-3.5 py-1.5 text-xs font-semibold text-slate-700 bg-slate-100 hover:bg-slate-200 rounded-lg transition"
                >
                  Keep meeting
                </button>
                <button
                  type="button"
                  onClick={handleConfirmCancel}
                  disabled={isDeleting}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold text-white bg-rose-600 hover:bg-rose-700 disabled:opacity-60 rounded-lg shadow-sm transition"
                >
                  {isDeleting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  <span>Yes, cancel meeting</span>
                </button>
              </div>
            </div>
          )}

          {/* Overlap Coordination Box — Team Members Discuss & Take Action (Signed-in Users) */}
          {isConflicting && accessToken && (
            <div className="rounded-2xl bg-white border border-red-200 p-3.5 space-y-3 shadow-sm">
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <MessageSquare className="h-4 w-4 text-red-600 shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-bold text-slate-900">
                      Overlap Discussion (Team Coordination)
                    </div>
                    <div className="text-[11px] text-red-700 truncate">
                      Overlaps:{" "}
                      {event.conflict_with && event.conflict_with.length > 0
                        ? event.conflict_with.join(", ")
                        : "Another meeting in this slot"}
                    </div>
                  </div>
                </div>
              </div>

              {/* Messages Thread */}
              <div className="max-h-36 overflow-y-auto space-y-2 pr-1">
                {loadingMessages ? (
                  <div className="flex items-center gap-1.5 text-xs text-slate-500 py-2">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    <span>Loading notes...</span>
                  </div>
                ) : messages.length === 0 ? (
                  <p className="text-xs text-slate-500 py-1.5">
                    No coordination notes yet. Leave a message below to decide who
                    keeps this time slot.
                  </p>
                ) : (
                  messages.map((msg) => {
                    const msgTheme = getUserColorTheme(msg.author_email);
                    const isMine =
                      msg.author_email.trim().toLowerCase() === normalizedMe;
                    const msgDup = duplicateNameSet.has(
                      msg.author_name.trim().toLowerCase()
                    );
                    const authorLabel = formatOwnerDisplayName(
                      msg.author_name,
                      msg.author_email,
                      msgDup
                    );

                    return (
                      <div
                        key={msg.id}
                        className={`rounded-xl px-3 py-2 text-xs border ${
                          isMine
                            ? "bg-indigo-50/70 border-indigo-200/80"
                            : "bg-slate-50 border-slate-200/80"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5 min-w-0">
                            <span
                              className={`h-2 w-2 rounded-full shrink-0 ${msgTheme.dot}`}
                            />
                            <span className="font-semibold text-slate-900 truncate">
                              {authorLabel}
                            </span>
                            <span className="text-[10px] text-slate-400 shrink-0">
                              {formatShortTime(msg.created_at)}
                            </span>
                          </div>
                          {isMine && (
                            <button
                              type="button"
                              onClick={() => handleDeleteNote(msg.id)}
                              title="Remove your note"
                              aria-label="Remove your note"
                              className="p-0.5 text-slate-400 hover:text-rose-600 rounded transition shrink-0"
                            >
                              <X className="h-3 w-3" />
                            </button>
                          )}
                        </div>
                        <p className="text-slate-800 mt-1 whitespace-pre-wrap break-words leading-relaxed">
                          {msg.text}
                        </p>
                      </div>
                    );
                  })
                )}
                <div ref={messagesEndRef} />
              </div>

              {/* Post a Coordination Message */}
              <form onSubmit={handleSendNote} className="flex items-center gap-1.5">
                <input
                  type="text"
                  maxLength={600}
                  value={draftNote}
                  onChange={(e) => setDraftNote(e.target.value)}
                  placeholder="Write a note to coordinate this slot..."
                  aria-label="Write a coordination note about this overlap"
                  className="flex-1 h-9 rounded-xl border border-slate-300 bg-white px-3 text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-600/30 focus:border-indigo-600"
                />
                <button
                  type="submit"
                  disabled={!draftNote.trim() || sendingNote}
                  aria-label="Send coordination note"
                  className="h-9 px-3 inline-flex items-center gap-1 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-xs font-semibold transition shrink-0"
                >
                  {sendingNote ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Send className="h-3.5 w-3.5" />
                  )}
                  <span>Send</span>
                </button>
              </form>
              {noteError && (
                <p className="text-[11px] font-medium text-rose-700">{noteError}</p>
              )}

              {/* Direct Action Buttons to Resolve the Overlap */}
              <div className="pt-2 border-t border-slate-100 flex flex-wrap items-center gap-2">
                {isOwner ? (
                  <>
                    <button
                      type="button"
                      onClick={() => onEdit(event)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-800 border border-indigo-200 text-xs font-semibold transition"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                      <span>Reschedule my meeting</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmCancel(true)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 text-xs font-semibold transition"
                    >
                      <CalendarX2 className="h-3.5 w-3.5" />
                      <span>Cancel my meeting</span>
                    </button>
                  </>
                ) : myOverlappingEvent ? (
                  <button
                    type="button"
                    onClick={() => onEdit(myOverlappingEvent)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-800 border border-indigo-200 text-xs font-semibold transition"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                    <span>
                      Edit my overlapping meeting (&ldquo;{myOverlappingEvent.title}&rdquo;)
                    </span>
                  </button>
                ) : null}
              </div>
            </div>
          )}

          {/* Subtle View-Only Notice for Another User's Meeting */}
          {!isOwner && (
            <div className="flex items-center gap-2 pt-0.5 text-xs text-slate-600">
              <Lock className="h-3.5 w-3.5 text-slate-500 shrink-0" />
              <span>
                View only &middot; Only <strong>{event.owner_name}</strong> can edit
                or cancel this meeting.
              </span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
