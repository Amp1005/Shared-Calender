"use client";

import { AlertTriangle, CalendarX2, CheckCircle2, FileText } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import type { PopoverAnchorRect } from "@/components/EventPreviewModal";
import {
  formatOwnerDisplayName,
  getInitials,
  getUserColorTheme,
} from "@/lib/colors";
import {
  formatDateKey,
  formatEventTimeRange,
  formatHourLabel,
  formatTime12hFromParts,
  getWeekDates,
  getZonedParts,
} from "@/lib/datetime";
import type { CalendarEvent, CalendarViewMode } from "@/types/calendar";

interface CalendarGridProps {
  anchorDate: Date;
  viewMode: CalendarViewMode;
  timezone: string;
  events: CalendarEvent[];
  currentUserEmail: string;
  duplicateNameSet: Set<string>;
  onSelectEmptySlot: (dateKey: string, startHour: number) => void;
  onSelectEvent: (event: CalendarEvent, anchorRect?: PopoverAnchorRect) => void;
  onRequestCancelEvent: (
    event: CalendarEvent,
    anchorRect?: PopoverAnchorRect
  ) => void;
}

const START_HOUR = 6; // 6 AM
const END_HOUR = 22; // 10 PM
const HOUR_HEIGHT = 68; // Generous vertical rhythm for easy reading & clicking
const WORK_START_HOUR = 9;
const WORK_END_HOUR = 18;

interface PositionedEvent {
  event: CalendarEvent;
  topPx: number;
  heightPx: number;
  colIndex: number;
  totalCols: number;
}

function layoutDayEvents(
  dayEvents: CalendarEvent[],
  timeZone: string
): PositionedEvent[] {
  const parsed = dayEvents
    .filter((ev) => !ev.is_all_day)
    .map((ev) => {
      const s = getZonedParts(ev.start, timeZone);
      const e = getZonedParts(ev.end, timeZone);
      const startMin = Math.max(s.minutesFromMidnight, START_HOUR * 60);
      let endMin = e.minutesFromMidnight;
      if (e.dateKey !== s.dateKey) {
        endMin = END_HOUR * 60;
      }
      endMin = Math.min(Math.max(endMin, startMin + 25), END_HOUR * 60);
      return { event: ev, startMin, endMin };
    })
    .filter((item) => item.endMin > START_HOUR * 60 && item.startMin < END_HOUR * 60)
    .sort((a, b) => a.startMin - b.startMin || b.endMin - a.endMin);

  const columnsEnd: number[] = [];
  const temp: Array<{
    event: CalendarEvent;
    startMin: number;
    endMin: number;
    colIndex: number;
  }> = [];

  for (const item of parsed) {
    let assigned = -1;
    for (let c = 0; c < columnsEnd.length; c += 1) {
      if (columnsEnd[c] <= item.startMin) {
        assigned = c;
        columnsEnd[c] = item.endMin;
        break;
      }
    }
    if (assigned === -1) {
      assigned = columnsEnd.length;
      columnsEnd.push(item.endMin);
    }
    temp.push({ ...item, colIndex: assigned });
  }

  return temp.map((item) => {
    const overlappingCols = temp.filter(
      (other) => other.startMin < item.endMin && item.startMin < other.endMin
    );
    const totalCols = Math.max(
      1,
      ...overlappingCols.map((o) => o.colIndex + 1)
    );
    const topPx = ((item.startMin - START_HOUR * 60) / 60) * HOUR_HEIGHT;
    const heightPx = Math.max(
      ((item.endMin - item.startMin) / 60) * HOUR_HEIGHT,
      32
    );
    return {
      event: item.event,
      topPx,
      heightPx,
      colIndex: item.colIndex,
      totalCols,
    };
  });
}

function sourceFriendlyLabel(source: CalendarEvent["source"]): string {
  if (source === "mcp") return "Assistant";
  if (source === "web") return "SharedCal";
  return "Google Cal";
}

export function CalendarGrid({
  anchorDate,
  viewMode,
  timezone,
  events,
  currentUserEmail,
  duplicateNameSet,
  onSelectEmptySlot,
  onSelectEvent,
  onRequestCancelEvent,
}: CalendarGridProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [nowParts, setNowParts] = useState(() =>
    getZonedParts(new Date(), timezone)
  );

  useEffect(() => {
    const refreshNow = () => {
      const now = new Date();
      setNowMs(now.getTime());
      setNowParts(getZonedParts(now, timezone));
    };
    refreshNow();
    const timer = setInterval(refreshNow, 30_000);
    return () => clearInterval(timer);
  }, [timezone]);

  // Smoothly position view at 8:00 AM on first load so working hours (9 AM–6 PM) are centered
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = (8 - START_HOUR) * HOUR_HEIGHT;
    }
  }, []);

  const columns = useMemo(() => {
    const dates = viewMode === "day" ? [anchorDate] : getWeekDates(anchorDate);
    return dates.map((d) => ({
      date: d,
      key: formatDateKey(d),
      weekday: d.toLocaleDateString("en-US", { weekday: "short" }),
      dayNum: d.getDate(),
      fullLabel: d.toLocaleDateString("en-US", {
        weekday: "long",
        month: "short",
        day: "numeric",
      }),
    }));
  }, [anchorDate, viewMode]);

  const eventsByDay = useMemo(() => {
    const map = new Map<string, CalendarEvent[]>();
    for (const col of columns) {
      map.set(col.key, []);
    }
    for (const ev of Array.isArray(events) ? events : []) {
      const s = getZonedParts(ev.start, timezone);
      const bucket = map.get(s.dateKey);
      if (bucket) {
        bucket.push(ev);
      }
    }
    return map;
  }, [columns, events, timezone]);

  const hours = useMemo(
    () => Array.from({ length: END_HOUR - START_HOUR }, (_, i) => START_HOUR + i),
    []
  );

  const totalHeight = (END_HOUR - START_HOUR) * HOUR_HEIGHT;
  const nowTopPx =
    nowParts.minutesFromMidnight >= START_HOUR * 60 &&
    nowParts.minutesFromMidnight <= END_HOUR * 60
      ? ((nowParts.minutesFromMidnight - START_HOUR * 60) / 60) * HOUR_HEIGHT
      : null;

  return (
    <div
      ref={scrollRef}
      className="flex-1 min-w-0 bg-white overflow-auto relative"
    >
      {/* Keep sticky day header inside the same scroll container so columns align pixel-perfectly */}
      <div className={viewMode === "week" ? "min-w-[720px]" : "min-w-0"}>
        <div className="sticky top-0 z-30 flex border-b border-slate-200 bg-white/95 backdrop-blur shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="w-16 sm:w-20 shrink-0 border-r border-slate-200 flex items-end justify-center pb-2.5 bg-slate-50/70">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Time
            </span>
          </div>
          <div
            className={`flex-1 grid ${
              viewMode === "day" ? "grid-cols-1" : "grid-cols-7"
            }`}
          >
            {columns.map((col) => {
              const isToday = col.key === nowParts.dateKey;
              const dayAllDay = (eventsByDay.get(col.key) || []).filter(
                (e) => e.is_all_day
              );
              return (
                <div
                  key={col.key}
                  className={`px-2 py-2.5 border-r border-slate-200/80 last:border-r-0 text-center ${
                    isToday ? "bg-indigo-50/60" : "bg-slate-50/50"
                  }`}
                >
                  <div
                    className={`text-xs font-semibold uppercase tracking-wide ${
                      isToday ? "text-indigo-700" : "text-slate-600"
                    }`}
                  >
                    {col.weekday}
                  </div>
                  <div
                    className={`mt-1 inline-flex h-9 w-9 items-center justify-center rounded-full text-sm font-bold ${
                      isToday
                        ? "bg-indigo-600 text-white shadow-sm shadow-indigo-200"
                        : "text-slate-900"
                    }`}
                  >
                    {col.dayNum}
                  </div>
                  {dayAllDay.length > 0 && (
                    <div className="mt-1.5 space-y-1">
                      {dayAllDay.map((ev) => {
                        const theme = getUserColorTheme(ev.owner_email);
                        return (
                          <button
                            key={ev.id}
                            type="button"
                            onClick={(e) => {
                              const r = e.currentTarget.getBoundingClientRect();
                              onSelectEvent(ev, {
                                top: r.top,
                                left: r.left,
                                right: r.right,
                                bottom: r.bottom,
                                width: r.width,
                                height: r.height,
                              });
                            }}
                            className={`w-full truncate rounded-md px-2 py-0.5 text-xs font-semibold border text-left ${theme.bg} ${theme.border} ${theme.text}`}
                          >
                            {ev.title}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Time Grid Body — top padding prevents the very first hour label from ever clipping */}
        <div className="flex pt-3 pb-6" style={{ height: `${totalHeight + 36}px` }}>
          {/* Time Labels Gutter */}
          <div className="w-16 sm:w-20 shrink-0 border-r border-slate-200 bg-white relative select-none">
            {hours.map((hour) => (
              <div
                key={hour}
                className="relative text-right pr-3 text-xs font-medium text-slate-600"
                style={{ height: `${HOUR_HEIGHT}px` }}
              >
                <span className="-top-2 relative inline-block bg-white px-0.5">
                  {formatHourLabel(hour)}
                </span>
              </div>
            ))}

            {/* Current Time Pill on the Gutter */}
            {nowTopPx !== null && (
              <div
                className="absolute right-1.5 z-20 -translate-y-1/2 pointer-events-none"
                style={{ top: `${nowTopPx}px` }}
              >
                <span className="inline-block rounded-full bg-rose-600 text-white text-[10px] font-bold px-1.5 py-0.5 shadow-sm">
                  {formatTime12hFromParts(nowParts.hour, nowParts.minute)}
                </span>
              </div>
            )}
          </div>

          {/* Day Columns */}
          <div
            className={`flex-1 grid relative ${
              viewMode === "day" ? "grid-cols-1" : "grid-cols-7"
            }`}
          >
            {columns.map((col) => {
              const isToday = col.key === nowParts.dateKey;
              const positioned = layoutDayEvents(
                eventsByDay.get(col.key) || [],
                timezone
              );

              return (
                <div
                  key={col.key}
                  className={`relative border-r border-slate-200/80 last:border-r-0 ${
                    isToday ? "bg-indigo-50/20" : ""
                  }`}
                >
                  {/* Interactive Hour Cells */}
                  {hours.map((hour) => {
                    const outsideWork =
                      hour < WORK_START_HOUR || hour >= WORK_END_HOUR;
                    const slotLabel = `${formatHourLabel(hour)} – ${formatHourLabel(
                      hour + 1
                    )}`;

                    return (
                      <div
                        key={hour}
                        role="button"
                        tabIndex={0}
                        aria-label={`Schedule event on ${col.fullLabel} from ${slotLabel}`}
                        onClick={() => onSelectEmptySlot(col.key, hour)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            onSelectEmptySlot(col.key, hour);
                          }
                        }}
                        style={{ height: `${HOUR_HEIGHT}px` }}
                        className={`border-b border-slate-200/70 transition-colors cursor-pointer group relative focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-indigo-600 ${
                          outsideWork
                            ? isToday
                              ? "bg-slate-100/55 hover:bg-indigo-50/70"
                              : "bg-slate-50/90 hover:bg-indigo-50/50"
                            : isToday
                            ? "bg-indigo-50/15 hover:bg-indigo-100/45"
                            : "bg-white hover:bg-indigo-50/50"
                        }`}
                      >
                        {/* Half-hour dashed guide */}
                        <div className="absolute inset-x-0 top-1/2 border-t border-dashed border-slate-100 pointer-events-none" />

                        {/* Clear, friendly hover affordance showing exact slot */}
                        <div className="opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100 transition-opacity absolute inset-1 rounded-lg border border-dashed border-indigo-300 bg-indigo-50/75 flex items-center justify-center pointer-events-none">
                          <span className="text-[11px] font-semibold text-indigo-700 px-2 truncate">
                            + Book {formatHourLabel(hour)}
                          </span>
                        </div>
                      </div>
                    );
                  })}

                  {/* Current Time Line */}
                  {isToday && nowTopPx !== null && (
                    <div
                      className="absolute inset-x-0 z-20 pointer-events-none flex items-center"
                      style={{ top: `${nowTopPx}px` }}
                    >
                      <div className="h-2.5 w-2.5 rounded-full bg-rose-600 -ml-1.5 shadow-sm" />
                      <div className="h-0.5 flex-1 bg-rose-600" />
                    </div>
                  )}

                  {/* Event Cards */}
                  {positioned.map(
                    ({ event, topPx, heightPx, colIndex, totalCols }) => {
                      const theme = getUserColorTheme(event.owner_email);
                      const endMs = new Date(event.end).getTime();
                      const startMs = new Date(event.start).getTime();
                      const isCompleted = !Number.isNaN(endMs) && endMs <= nowMs;
                      const isInProgress =
                        !isCompleted &&
                        !Number.isNaN(startMs) &&
                        startMs <= nowMs &&
                        nowMs < endMs;
                      const isConflicting = Boolean(event.has_conflict);
                      const agendaText = (event.description || "").trim();
                      const widthPct = 100 / totalCols;
                      const leftPct = colIndex * widthPct;
                      const isCompact = heightPx < 54;
                      const showAgendaPreview = Boolean(agendaText) && heightPx >= 60;
                      const isDup = duplicateNameSet.has(
                        event.owner_name.trim().toLowerCase()
                      );
                      const ownerLabel = formatOwnerDisplayName(
                        event.owner_name,
                        event.owner_email,
                        isDup
                      );
                      const timeRange = formatEventTimeRange(
                        event.start,
                        event.end,
                        timezone
                      );

                      // Greenish when completed, reddish when active/upcoming overlap, user color otherwise
                      const cardSurface = isCompleted
                        ? "bg-emerald-50 hover:bg-emerald-100/90 border-emerald-400"
                        : isConflicting
                        ? "bg-red-50 hover:bg-red-100/90 border-red-400 ring-1 ring-red-200"
                        : `${theme.bg} ${theme.bgHover} ${theme.border}`;
                      const leftBarColor = isCompleted
                        ? "bg-emerald-600"
                        : isConflicting
                        ? "bg-red-600"
                        : theme.accent;
                      const titleColor = isCompleted
                        ? "text-emerald-950"
                        : isConflicting
                        ? "text-red-950"
                        : theme.text;
                      const timeColor = isCompleted
                        ? "text-emerald-800"
                        : isConflicting
                        ? "text-red-800"
                        : theme.subtext;

                      const statusSummary = isCompleted
                        ? "Status: Completed"
                        : isInProgress
                        ? "Status: In progress"
                        : "Status: Upcoming";

                      const tooltipLines = [
                        `${event.title} (${timeRange})`,
                        statusSummary,
                        `Booked by: ${ownerLabel}`,
                        agendaText ? `Agenda: ${agendaText}` : "",
                        isConflicting && event.conflict_with?.length
                          ? `Overlaps with: ${event.conflict_with.join(", ")}`
                          : "",
                      ]
                        .filter(Boolean)
                        .join("\n");

                      const isOwnedByMe =
                        !event.owner_email ||
                        event.owner_email.toLowerCase() ===
                          "unknown@calendar.google.com" ||
                        event.owner_email.toLowerCase() ===
                          currentUserEmail.trim().toLowerCase();

                      return (
                        <div
                          key={event.id}
                          role="button"
                          tabIndex={0}
                          title={tooltipLines}
                          aria-label={`${event.title}, ${timeRange}, booked by ${ownerLabel}${
                            isConflicting ? ", overlapping conflict" : ""
                          }${agendaText ? `, agenda: ${agendaText}` : ""}. Click to view details.`}
                          onClick={(e) => {
                            e.stopPropagation();
                            const r = e.currentTarget.getBoundingClientRect();
                            onSelectEvent(event, {
                              top: r.top,
                              left: r.left,
                              right: r.right,
                              bottom: r.bottom,
                              width: r.width,
                              height: r.height,
                            });
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              e.stopPropagation();
                              const r = e.currentTarget.getBoundingClientRect();
                              onSelectEvent(event, {
                                top: r.top,
                                left: r.left,
                                right: r.right,
                                bottom: r.bottom,
                                width: r.width,
                                height: r.height,
                              });
                            }
                          }}
                          style={{
                            top: `${topPx + 2}px`,
                            height: `${Math.max(heightPx - 4, 28)}px`,
                            left: `calc(${leftPct}% + 4px)`,
                            width: `calc(${widthPct}% - 8px)`,
                          }}
                          className={`group/card absolute z-10 rounded-xl border text-left overflow-hidden shadow-sm transition-all hover:shadow-md hover:z-20 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 flex ${cardSurface}`}
                        >
                          {/* Vivid Left Bar (Red if Conflict, User Color otherwise) */}
                          <div className={`w-1.5 shrink-0 ${leftBarColor}`} />

                          <div className="flex-1 min-w-0 px-2.5 py-1.5 flex flex-col justify-between gap-0.5">
                            <div className="min-w-0">
                              <div className="flex items-start justify-between gap-1.5">
                                <span
                                  className={`text-xs sm:text-[13px] font-bold leading-snug truncate ${titleColor}`}
                                >
                                  {event.title}
                                </span>
                                <div className="flex items-center gap-1 shrink-0">
                                  {isCompleted && (
                                    <span className="inline-flex items-center gap-0.5 text-[10px] font-bold px-1.5 py-0.5 rounded-md bg-emerald-600 text-white shadow-sm group-hover/card:hidden">
                                      <CheckCircle2 className="h-2.5 w-2.5" />
                                      <span>Done</span>
                                    </span>
                                  )}
                                  {!isCompleted && isConflicting && (
                                    <span className="inline-flex items-center gap-0.5 text-[10px] font-bold px-1.5 py-0.5 rounded-md bg-red-600 text-white shadow-sm">
                                      <AlertTriangle className="h-2.5 w-2.5" />
                                      <span>Overlap</span>
                                    </span>
                                  )}
                                  {!isCompleted && !isConflicting && isInProgress && (
                                    <span className="inline-flex items-center gap-1 text-[10px] font-bold px-1.5 py-0.5 rounded-md bg-indigo-600 text-white shadow-sm group-hover/card:hidden">
                                      <span className="h-1.5 w-1.5 rounded-full bg-white animate-pulse" />
                                      <span>Live</span>
                                    </span>
                                  )}
                                  {!isCompleted && !isConflicting && !isInProgress && !isCompact && (
                                    <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-md bg-white/90 text-slate-700 border border-slate-200/80 group-hover/card:hidden">
                                      {sourceFriendlyLabel(event.source)}
                                    </span>
                                  )}
                                  {isOwnedByMe && (
                                    <button
                                      type="button"
                                      title="Cancel this meeting"
                                      aria-label={`Cancel meeting ${event.title}`}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        const cardEl = e.currentTarget.closest("[role='button']");
                                        const r = (cardEl || e.currentTarget).getBoundingClientRect();
                                        onRequestCancelEvent(event, {
                                          top: r.top,
                                          left: r.left,
                                          right: r.right,
                                          bottom: r.bottom,
                                          width: r.width,
                                          height: r.height,
                                        });
                                      }}
                                      className="hidden group-hover/card:inline-flex focus:inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md bg-rose-600 hover:bg-rose-700 text-white text-[10px] font-semibold shadow-sm transition"
                                    >
                                      <CalendarX2 className="h-2.5 w-2.5" />
                                      <span>Cancel</span>
                                    </button>
                                  )}
                                  {isCompact && agendaText && (
                                    <FileText className="h-3 w-3 text-slate-500" />
                                  )}
                                </div>
                              </div>
                              <div
                                className={`text-xs font-medium truncate mt-0.5 ${timeColor}`}
                              >
                                {timeRange}
                              </div>

                              {/* Visible Meeting Agenda Preview */}
                              {showAgendaPreview && (
                                <div className="mt-1 flex items-start gap-1 text-[11px] text-slate-700 leading-snug">
                                  <FileText className="h-3 w-3 text-slate-500 shrink-0 mt-0.5" />
                                  <span
                                    className={
                                      heightPx >= 110
                                        ? "line-clamp-2 break-words"
                                        : "truncate"
                                    }
                                  >
                                    {agendaText}
                                  </span>
                                </div>
                              )}
                            </div>

                            {!isCompact && (
                              <div className="flex items-center gap-1.5 mt-0.5 min-w-0">
                                <span
                                  className={`h-4 w-4 rounded-full text-[9px] font-bold flex items-center justify-center shrink-0 ${theme.badgeBg} ${theme.badgeText}`}
                                >
                                  {getInitials(event.owner_name, event.owner_email)}
                                </span>
                                <span className="text-[11px] font-semibold text-slate-700 truncate">
                                  {ownerLabel}
                                </span>
                              </div>
                            )}
                          </div>
                        </div>
                      );
                    }
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
