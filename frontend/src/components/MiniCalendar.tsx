"use client";

import {
  AlertTriangle,
  CalendarClock,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileText,
  Globe,
  Plus,
  Users,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type { PopoverAnchorRect } from "@/components/EventPreviewModal";
import {
  formatOwnerDisplayName,
  getUserColorTheme,
} from "@/lib/colors";
import {
  formatDateKey,
  formatEventTimeRange,
  getZonedParts,
  SUPPORTED_TIMEZONES,
} from "@/lib/datetime";
import type { CalendarEvent } from "@/types/calendar";

interface MiniCalendarProps {
  selectedDate: Date;
  todayKey: string;
  timezone: string;
  events: CalendarEvent[];
  filteredOwnerEmail: string | null;
  currentUserEmail: string;
  currentUserName: string;
  duplicateNameSet: Set<string>;
  lastSyncedLabel: string;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onSelectDate: (date: Date) => void;
  onFilterOwner: (email: string | null) => void;
  onTimezoneChange: (tz: string) => void;
  onNewEvent: () => void;
  onSelectEvent: (event: CalendarEvent, anchorRect?: PopoverAnchorRect) => void;
}

const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];

export function MiniCalendar({
  selectedDate,
  todayKey,
  timezone,
  events,
  filteredOwnerEmail,
  currentUserEmail,
  currentUserName,
  duplicateNameSet,
  lastSyncedLabel,
  mobileOpen,
  onCloseMobile,
  onSelectDate,
  onFilterOwner,
  onTimezoneChange,
  onNewEvent,
  onSelectEvent,
}: MiniCalendarProps) {
  const [displayMonth, setDisplayMonth] = useState(
    () => new Date(selectedDate.getFullYear(), selectedDate.getMonth(), 1)
  );
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);

  const safeEvents = useMemo(
    () => (Array.isArray(events) ? events : []),
    [events]
  );
  const selectedKey = formatDateKey(selectedDate);

  // Dates that contain events so users can see busy days at a glance on the mini calendar
  const datesWithEvents = useMemo(() => {
    const set = new Set<string>();
    for (const ev of safeEvents) {
      set.add(getZonedParts(ev.start, timezone).dateKey);
    }
    return set;
  }, [safeEvents, timezone]);

  const days = useMemo(() => {
    const year = displayMonth.getFullYear();
    const month = displayMonth.getMonth();
    const firstDay = new Date(year, month, 1);
    const startOffset = firstDay.getDay();
    const gridStart = new Date(year, month, 1 - startOffset);

    return Array.from({ length: 42 }, (_, idx) => {
      const d = new Date(
        gridStart.getFullYear(),
        gridStart.getMonth(),
        gridStart.getDate() + idx,
        12,
        0,
        0
      );
      return {
        date: d,
        key: formatDateKey(d),
        inMonth: d.getMonth() === month,
      };
    });
  }, [displayMonth]);

  const members = useMemo(() => {
    const map = new Map<string, { email: string; name: string; count: number }>();
    if (currentUserEmail) {
      map.set(currentUserEmail.toLowerCase(), {
        email: currentUserEmail.toLowerCase(),
        name: currentUserName,
        count: 0,
      });
    }
    for (const ev of safeEvents) {
      const key = ev.owner_email.toLowerCase();
      const existing = map.get(key);
      if (existing) {
        existing.count += 1;
      } else {
        map.set(key, { email: key, name: ev.owner_name, count: 1 });
      }
    }
    return Array.from(map.values()).sort(
      (a, b) => b.count - a.count || a.email.localeCompare(b.email)
    );
  }, [safeEvents, currentUserEmail, currentUserName]);

  // Quick glanceable list of upcoming events in the loaded range
  const upcomingEvents = useMemo(() => {
    const nowMs = Date.now();
    const future = safeEvents
      .filter((ev) => new Date(ev.end).getTime() >= nowMs)
      .sort((a, b) => new Date(a.start).getTime() - new Date(b.start).getTime());
    return (future.length > 0 ? future : safeEvents).slice(0, 3);
  }, [safeEvents]);

  const monthLabel = displayMonth.toLocaleDateString("en-US", {
    month: "long",
    year: "numeric",
  });

  const sidebarContent = (
    <div className="flex flex-col h-full bg-white p-4 gap-5 overflow-y-auto">
      {/* Mobile Header */}
      <div className="flex items-center justify-between lg:hidden pb-2 border-b border-slate-100">
        <span className="text-sm font-bold text-slate-900">Calendar Menu</span>
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close menu"
          className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Mobile Timezone Picker (header selector is hidden below md) */}
      <div className="md:hidden">
        <label
          htmlFor="mobile-tz-select"
          className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5"
        >
          <Globe className="h-3.5 w-3.5" />
          <span>Time zone</span>
        </label>
        <select
          id="mobile-tz-select"
          value={timezone}
          onChange={(e) => onTimezoneChange(e.target.value)}
          className="w-full h-10 px-3 text-sm font-medium text-slate-800 bg-white border border-slate-300 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
        >
          {SUPPORTED_TIMEZONES.map((tz) => (
            <option key={tz.value} value={tz.value}>
              {tz.label}
            </option>
          ))}
        </select>
      </div>

      {/* Primary Action CTA (Fitts's Law — prominent, easy to reach) */}
      <button
        type="button"
        onClick={() => {
          onNewEvent();
          onCloseMobile();
        }}
        title="Schedule a new event (Shortcut: N)"
        className="w-full min-h-[44px] inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 active:bg-indigo-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 focus-visible:ring-offset-2 text-white text-sm font-semibold shadow-sm shadow-indigo-200 transition"
      >
        <Plus className="h-4 w-4 stroke-[2.5]" />
        <span>New Event</span>
      </button>

      {/* Mini Month Calendar */}
      <div>
        <div className="flex items-center justify-between mb-2.5 px-1">
          <span className="text-sm font-bold text-slate-900">{monthLabel}</span>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() =>
                setDisplayMonth(
                  new Date(displayMonth.getFullYear(), displayMonth.getMonth() - 1, 1)
                )
              }
              aria-label="Previous month"
              className="p-1.5 rounded-lg text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() =>
                setDisplayMonth(
                  new Date(displayMonth.getFullYear(), displayMonth.getMonth() + 1, 1)
                )
              }
              aria-label="Next month"
              className="p-1.5 rounded-lg text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="grid grid-cols-7 gap-0.5 text-center mb-1">
          {WEEKDAYS.map((day) => (
            <div
              key={day}
              className="text-xs font-semibold text-slate-500 py-1"
            >
              {day}
            </div>
          ))}
        </div>

        <div className="grid grid-cols-7 gap-0.5 text-center">
          {days.map((item) => {
            const isSelected = item.key === selectedKey;
            const isToday = item.key === todayKey;
            const hasEvents = datesWithEvents.has(item.key);
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => {
                  onSelectDate(item.date);
                  onCloseMobile();
                }}
                aria-label={item.date.toDateString()}
                aria-current={isToday ? "date" : undefined}
                className={`relative h-8 w-8 mx-auto rounded-full text-xs flex flex-col items-center justify-center transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  isSelected
                    ? "bg-indigo-600 text-white font-bold shadow-sm"
                    : isToday
                    ? "bg-indigo-50 text-indigo-700 font-bold ring-1 ring-indigo-300"
                    : item.inMonth
                    ? "text-slate-800 font-medium hover:bg-slate-100"
                    : "text-slate-400 hover:bg-slate-50"
                }`}
              >
                <span>{item.date.getDate()}</span>
                {hasEvents && (
                  <span
                    aria-hidden="true"
                    className={`absolute bottom-1 h-1 w-1 rounded-full ${
                      isSelected ? "bg-white" : "bg-indigo-500"
                    }`}
                  />
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* People / Members Filter */}
      <div className="border-t border-slate-200/80 pt-4">
        <div className="flex items-center justify-between mb-2.5 px-1">
          <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600">
            <Users className="h-3.5 w-3.5" />
            <span>People</span>
          </div>
          {filteredOwnerEmail && (
            <button
              type="button"
              onClick={() => onFilterOwner(null)}
              className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 hover:underline"
            >
              Show everyone
            </button>
          )}
        </div>

        <div className="space-y-1.5">
          {members.map((member) => {
            const theme = getUserColorTheme(member.email);
            const isSelectedFilter = filteredOwnerEmail === member.email;
            const isVisible = !filteredOwnerEmail || isSelectedFilter;
            const isMe = member.email === currentUserEmail.toLowerCase();
            const isDup = duplicateNameSet.has(member.name.trim().toLowerCase());
            const displayName = formatOwnerDisplayName(member.name, member.email, isDup);

            return (
              <button
                key={member.email}
                type="button"
                onClick={() => onFilterOwner(isSelectedFilter ? null : member.email)}
                aria-pressed={isSelectedFilter}
                className={`w-full flex items-center justify-between gap-2.5 px-2.5 py-2 rounded-xl text-left transition border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  isSelectedFilter
                    ? `${theme.bg} ${theme.border} shadow-sm`
                    : isVisible
                    ? "bg-white border-transparent hover:bg-slate-50"
                    : "bg-white border-transparent opacity-55 hover:opacity-100 hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <span
                    aria-hidden="true"
                    className={`h-4 w-4 rounded-md shrink-0 flex items-center justify-center text-white ${theme.dot}`}
                  >
                    {isVisible && <Check className="h-3 w-3 stroke-[3]" />}
                  </span>
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-900 truncate">
                      {displayName}{" "}
                      {isMe && (
                        <span className="font-normal text-slate-500">(You)</span>
                      )}
                    </div>
                    <div className="text-[11px] text-slate-600 truncate">
                      {member.email}
                    </div>
                  </div>
                </div>
                <span
                  className={`px-2 py-0.5 rounded-full text-xs font-bold shrink-0 ${theme.badgeBg} ${theme.badgeText}`}
                >
                  {member.count}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Coming Up (Recognition over Recall — instant glance at scheduled events) */}
      <div className="border-t border-slate-200/80 pt-4">
        <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600 mb-2.5 px-1">
          <CalendarClock className="h-3.5 w-3.5" />
          <span>On This Schedule</span>
        </div>

        {upcomingEvents.length === 0 ? (
          <p className="text-xs text-slate-500 px-1 leading-relaxed">
            No events booked in this week yet. Click any slot on the calendar to add one.
          </p>
        ) : (
          <div className="space-y-1.5">
            {upcomingEvents.map((ev) => {
              const theme = getUserColorTheme(ev.owner_email);
              const startParts = getZonedParts(ev.start, timezone);
              const dayLabel = new Date(
                startParts.year,
                startParts.month - 1,
                startParts.day,
                12,
                0,
                0
              ).toLocaleDateString("en-US", {
                weekday: "short",
                month: "short",
                day: "numeric",
              });

              const agendaText = (ev.description || "").trim();
              const isCompleted = new Date(ev.end).getTime() <= nowMs;
              const isConflicting = Boolean(ev.has_conflict);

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
                    onCloseMobile();
                  }}
                  className={`w-full text-left rounded-xl border p-2.5 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                    isCompleted
                      ? "border-emerald-300 bg-emerald-50/75 hover:bg-emerald-50"
                      : isConflicting
                      ? "border-red-300 bg-red-50/70 hover:bg-red-50"
                      : "border-slate-200 hover:border-slate-300 bg-slate-50/70 hover:bg-white"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <span
                        className={`h-2.5 w-2.5 rounded-full shrink-0 ${
                          isCompleted
                            ? "bg-emerald-600"
                            : isConflicting
                            ? "bg-red-600"
                            : theme.dot
                        }`}
                      />
                      <span
                        className={`text-xs font-semibold truncate ${
                          isCompleted
                            ? "text-emerald-950"
                            : isConflicting
                            ? "text-red-950"
                            : "text-slate-900"
                        }`}
                      >
                        {ev.title}
                      </span>
                    </div>
                    {isCompleted ? (
                      <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-emerald-600 text-white text-[9px] font-bold shrink-0">
                        <CheckCircle2 className="h-2.5 w-2.5" />
                        Done
                      </span>
                    ) : isConflicting ? (
                      <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-red-600 text-white text-[9px] font-bold shrink-0">
                        <AlertTriangle className="h-2.5 w-2.5" />
                        Overlap
                      </span>
                    ) : null}
                  </div>
                  <div className="text-[11px] text-slate-600 mt-1 pl-4">
                    {dayLabel} · {formatEventTimeRange(ev.start, ev.end, timezone)}
                  </div>
                  {agendaText && (
                    <div className="flex items-center gap-1 text-[11px] text-slate-600 mt-1 pl-4">
                      <FileText className="h-3 w-3 text-slate-400 shrink-0" />
                      <span className="truncate">{agendaText}</span>
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Subtle, Human-Friendly Footer & Status Legend */}
      <div className="mt-auto pt-3 border-t border-slate-100 text-[11px] text-slate-500 space-y-1.5 px-1">
        <div className="flex items-center gap-3 text-[11px] font-medium text-slate-600">
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-emerald-600" />
            Completed
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-red-600" />
            Overlap
          </span>
        </div>
        <div className="flex items-center gap-1.5 font-medium text-slate-600">
          <span className="h-2 w-2 rounded-full bg-emerald-500 shrink-0" />
          <span>Google Calendar · {lastSyncedLabel}</span>
        </div>
        <p>Working hours highlighted: 9 AM – 6 PM</p>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop persistent sidebar */}
      <aside className="hidden lg:block w-72 shrink-0 border-r border-slate-200 bg-white overflow-hidden">
        {sidebarContent}
      </aside>

      {/* Mobile / Tablet slide-over drawer */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 lg:hidden flex bg-slate-900/40 backdrop-blur-[1px]"
          onClick={onCloseMobile}
        >
          <aside
            className="w-80 max-w-[85vw] h-full bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {sidebarContent}
          </aside>
        </div>
      )}
    </>
  );
}
