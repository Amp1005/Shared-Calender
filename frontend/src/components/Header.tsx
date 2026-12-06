"use client";

import {
  AlertTriangle,
  Calendar,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Globe,
  HelpCircle,
  LogOut,
  Menu,
  Plus,
  RefreshCw,
} from "lucide-react";
import { signOut } from "next-auth/react";
import { useEffect, useRef, useState } from "react";

import { getInitials, getUserColorTheme } from "@/lib/colors";
import { formatHeaderRange, SUPPORTED_TIMEZONES } from "@/lib/datetime";
import type { CalendarViewMode } from "@/types/calendar";

interface HeaderProps {
  anchorDate: Date;
  viewMode: CalendarViewMode;
  timezone: string;
  isSyncing: boolean;
  lastSyncedLabel: string;
  conflictLogCount: number;
  userName: string;
  userEmail: string;
  userImage?: string | null;
  onPrev: () => void;
  onNext: () => void;
  onToday: () => void;
  onViewModeChange: (mode: CalendarViewMode) => void;
  onTimezoneChange: (tz: string) => void;
  onRefresh: () => void;
  onNewEvent: () => void;
  onOpenConflictLogs: () => void;
  onToggleMobileSidebar: () => void;
}

export function Header({
  anchorDate,
  viewMode,
  timezone,
  isSyncing,
  lastSyncedLabel,
  conflictLogCount,
  userName,
  userEmail,
  userImage,
  onPrev,
  onNext,
  onToday,
  onViewModeChange,
  onTimezoneChange,
  onRefresh,
  onNewEvent,
  onOpenConflictLogs,
  onToggleMobileSidebar,
}: HeaderProps) {
  const userTheme = getUserColorTheme(userEmail);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  const accountRef = useRef<HTMLDivElement | null>(null);
  const helpRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (accountRef.current && !accountRef.current.contains(e.target as Node)) {
        setAccountMenuOpen(false);
      }
      if (helpRef.current && !helpRef.current.contains(e.target as Node)) {
        setHelpOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setAccountMenuOpen(false);
        setHelpOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEsc);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEsc);
    };
  }, []);

  return (
    <header className="sticky top-0 z-40 bg-white border-b border-slate-200 px-3 sm:px-5 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        {/* Left: Sidebar Toggle, Brand & Date Navigation */}
        <div className="flex items-center gap-2.5 sm:gap-3.5 min-w-0">
          <button
            type="button"
            onClick={onToggleMobileSidebar}
            aria-label="Toggle calendar sidebar"
            className="lg:hidden inline-flex items-center justify-center h-9 w-9 rounded-lg text-slate-600 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
          >
            <Menu className="h-5 w-5" />
          </button>

          <div className="flex items-center gap-2.5 shrink-0">
            <div className="h-9 w-9 rounded-xl bg-indigo-600 text-white flex items-center justify-center shadow-sm shadow-indigo-200">
              <Calendar className="h-5 w-5" />
            </div>
            <span className="hidden sm:inline text-base font-bold tracking-tight text-slate-900">
              SharedCal
            </span>
          </div>

          <div className="h-6 w-px bg-slate-200 hidden sm:block" />

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onToday}
              title="Jump to today (Shortcut: T)"
              className="h-9 px-3.5 text-sm font-medium text-slate-800 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 active:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
            >
              Today
            </button>
            <div className="flex items-center border border-slate-300 rounded-lg overflow-hidden bg-white">
              <button
                type="button"
                onClick={onPrev}
                aria-label={viewMode === "day" ? "Previous day" : "Previous week"}
                title="Previous (Left arrow)"
                className="h-9 w-9 inline-flex items-center justify-center text-slate-700 hover:bg-slate-50 active:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-indigo-600 transition"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={onNext}
                aria-label={viewMode === "day" ? "Next day" : "Next week"}
                title="Next (Right arrow)"
                className="h-9 w-9 inline-flex items-center justify-center text-slate-700 hover:bg-slate-50 active:bg-slate-100 border-l border-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-indigo-600 transition"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </div>

          <h1 className="text-base sm:text-lg font-bold text-slate-900 tracking-tight truncate">
            {formatHeaderRange(anchorDate, viewMode)}
          </h1>
        </div>

        {/* Right: Focused, Spacious Controls */}
        <div className="flex items-center gap-2">
          {/* Mobile quick New Event button (desktop has prominent CTA in sidebar) */}
          <button
            type="button"
            onClick={onNewEvent}
            className="lg:hidden inline-flex items-center gap-1.5 h-9 px-3.5 text-sm font-semibold text-white bg-indigo-600 hover:bg-indigo-700 rounded-lg shadow-sm transition"
          >
            <Plus className="h-4 w-4" />
            <span>New</span>
          </button>

          {/* Day / Week Segmented Switch */}
          <div
            role="group"
            aria-label="Calendar view"
            className="inline-flex rounded-lg bg-slate-100 p-1 border border-slate-200"
          >
            <button
              type="button"
              onClick={() => onViewModeChange("day")}
              aria-pressed={viewMode === "day"}
              title="Day view (Shortcut: D)"
              className={`px-3 py-1 text-xs sm:text-sm font-semibold rounded-md transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                viewMode === "day"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Day
            </button>
            <button
              type="button"
              onClick={() => onViewModeChange("week")}
              aria-pressed={viewMode === "week"}
              title="Week view (Shortcut: W)"
              className={`px-3 py-1 text-xs sm:text-sm font-semibold rounded-md transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                viewMode === "week"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Week
            </button>
          </div>

          {/* Timezone Selector */}
          <div className="relative hidden md:flex items-center">
            <Globe className="h-4 w-4 text-slate-500 absolute left-3 pointer-events-none" />
            <select
              aria-label="Time zone"
              value={timezone}
              onChange={(e) => onTimezoneChange(e.target.value)}
              className="h-9 pl-9 pr-7 text-xs sm:text-sm font-medium text-slate-800 bg-white border border-slate-300 rounded-lg hover:border-slate-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 cursor-pointer"
            >
              {SUPPORTED_TIMEZONES.map((tz) => (
                <option key={tz.value} value={tz.value}>
                  {tz.short} · {tz.label.split(" (")[0]}
                </option>
              ))}
            </select>
          </div>

          {/* Unified Live Sync & Manual Refresh Button */}
          <button
            type="button"
            onClick={onRefresh}
            disabled={isSyncing}
            title={`Sync with Google Calendar now (${lastSyncedLabel})`}
            className="inline-flex items-center gap-2 h-9 px-3 text-xs sm:text-sm font-medium text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
          >
            <span className="relative flex h-2 w-2 shrink-0" aria-hidden="true">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
              <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
            </span>
            <RefreshCw
              className={`h-3.5 w-3.5 text-slate-600 ${
                isSyncing ? "animate-spin text-indigo-600" : ""
              }`}
            />
            <span className="hidden xl:inline">{isSyncing ? "Syncing..." : "Refresh"}</span>
          </button>

          {/* Conflict History Button */}
          <button
            type="button"
            onClick={onOpenConflictLogs}
            title="View prevented scheduling conflicts"
            className="inline-flex items-center gap-1.5 h-9 px-3 text-xs sm:text-sm font-medium text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
          >
            <AlertTriangle className="h-4 w-4 text-amber-500" />
            <span className="hidden xl:inline">Conflicts</span>
            {conflictLogCount > 0 && (
              <span className="px-1.5 py-0.5 text-xs font-bold rounded-full bg-amber-100 text-amber-900">
                {conflictLogCount}
              </span>
            )}
          </button>

          {/* Static Keyboard Shortcuts & Quick Tips Popover */}
          <div ref={helpRef} className="relative hidden sm:block">
            <button
              type="button"
              onClick={() => setHelpOpen((prev) => !prev)}
              aria-expanded={helpOpen}
              aria-label="Tips and keyboard shortcuts"
              title="Tips & shortcuts"
              className="inline-flex items-center justify-center h-9 w-9 text-slate-600 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
            >
              <HelpCircle className="h-4 w-4" />
            </button>
            {helpOpen && (
              <div className="absolute right-0 mt-2 w-72 rounded-xl bg-white shadow-xl border border-slate-200 p-4 z-50 text-xs text-slate-700 space-y-3">
                <div className="font-bold text-sm text-slate-900">Quick Guide</div>
                <p className="leading-relaxed text-slate-600">
                  Click any open time slot on the calendar to book an event, or click an
                  existing event to edit or cancel it.
                </p>
                <div className="border-t border-slate-100 pt-2.5 space-y-1.5">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Keyboard Shortcuts
                  </div>
                  <div className="flex justify-between"><span>New event</span><kbd className="px-1.5 py-0.5 bg-slate-100 border border-slate-200 rounded font-mono text-[11px]">N</kbd></div>
                  <div className="flex justify-between"><span>Jump to Today</span><kbd className="px-1.5 py-0.5 bg-slate-100 border border-slate-200 rounded font-mono text-[11px]">T</kbd></div>
                  <div className="flex justify-between"><span>Day / Week view</span><span><kbd className="px-1.5 py-0.5 bg-slate-100 border border-slate-200 rounded font-mono text-[11px]">D</kbd> / <kbd className="px-1.5 py-0.5 bg-slate-100 border border-slate-200 rounded font-mono text-[11px]">W</kbd></span></div>
                  <div className="flex justify-between"><span>Previous / Next</span><span><kbd className="px-1.5 py-0.5 bg-slate-100 border border-slate-200 rounded font-mono text-[11px]">←</kbd> / <kbd className="px-1.5 py-0.5 bg-slate-100 border border-slate-200 rounded font-mono text-[11px]">→</kbd></span></div>
                </div>
              </div>
            )}
          </div>

          {/* User Account Dropdown (Clear, Unambiguous Sign Out) */}
          <div ref={accountRef} className="relative pl-1">
            <button
              type="button"
              onClick={() => setAccountMenuOpen((prev) => !prev)}
              aria-expanded={accountMenuOpen}
              aria-label="Account menu"
              className="flex items-center gap-2 h-9 pl-1.5 pr-2.5 rounded-full bg-slate-50 hover:bg-slate-100 border border-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
            >
              {userImage ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={userImage}
                  alt={userName}
                  className="h-6 w-6 rounded-full object-cover"
                />
              ) : (
                <div
                  className={`h-6 w-6 rounded-full flex items-center justify-center text-xs font-bold ${userTheme.badgeBg} ${userTheme.badgeText}`}
                >
                  {getInitials(userName, userEmail)}
                </div>
              )}
              <span className="hidden md:inline text-xs font-semibold text-slate-800 max-w-[120px] truncate">
                {userName}
              </span>
              <ChevronDown className="h-3.5 w-3.5 text-slate-500" />
            </button>

            {accountMenuOpen && (
              <div className="absolute right-0 mt-2 w-64 rounded-xl bg-white shadow-xl border border-slate-200 py-2 z-50">
                <div className="px-4 py-2.5 border-b border-slate-100">
                  <div className="flex items-center gap-2">
                    <span className={`h-2.5 w-2.5 rounded-full shrink-0 ${userTheme.dot}`} />
                    <span className="text-sm font-semibold text-slate-900 truncate">
                      {userName}
                    </span>
                  </div>
                  <div className="text-xs text-slate-600 truncate mt-0.5 pl-4">
                    {userEmail}
                  </div>
                </div>
                <div className="px-2 pt-1.5">
                  <button
                    type="button"
                    onClick={() => signOut()}
                    className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium text-rose-700 hover:bg-rose-50 transition"
                  >
                    <LogOut className="h-4 w-4" />
                    <span>Sign out</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </header>
  );
}
