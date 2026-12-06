"use client";

import { AlertCircle, Eye } from "lucide-react";
import { signIn, useSession } from "next-auth/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { CalendarGrid } from "@/components/CalendarGrid";
import { ConflictLogsDrawer } from "@/components/ConflictLogsDrawer";
import { EventModal } from "@/components/EventModal";
import {
  EventPreviewModal,
  type PopoverAnchorRect,
} from "@/components/EventPreviewModal";
import { Header } from "@/components/Header";
import { MiniCalendar } from "@/components/MiniCalendar";
import { ToastContainer, type ToastMessage, type ToastTone } from "@/components/Toast";
import {
  ApiError,
  fetchConflictLogs,
  fetchEvents,
  fetchPublicEvents,
} from "@/lib/api";
import {
  addDays,
  formatDateKey,
  getWeekDates,
  getZonedParts,
  SUPPORTED_TIMEZONES,
} from "@/lib/datetime";
import type {
  CalendarEvent,
  CalendarViewMode,
  ConflictLogEntry,
} from "@/types/calendar";

const POLL_INTERVAL_MS = 5000;
const STORAGE_TZ_KEY = "sharedcal.timezone";
const STORAGE_VIEW_KEY = "sharedcal.viewMode";

interface CalendarAppProps {
  previewMode?: boolean;
  onExitPreview?: () => void;
}

export function CalendarApp({
  previewMode = false,
  onExitPreview,
}: CalendarAppProps) {
  const { data: session } = useSession();
  const accessToken = previewMode ? "" : session?.accessToken || "";
  const sessionUserName = previewMode
    ? "Reviewer (Read-Only)"
    : session?.user?.name || "Team Member";
  const userEmail = previewMode ? "reviewer@preview" : session?.user?.email || "";
  const userImage = previewMode ? null : session?.user?.image || null;
  const [resolvedUserName, setResolvedUserName] = useState<string | null>(null);
  const userName = resolvedUserName || sessionUserName;

  const [anchorDate, setAnchorDate] = useState<Date>(() => new Date());
  const [viewMode, setViewMode] = useState<CalendarViewMode>("week");
  const [timezone, setTimezone] = useState<string>("Asia/Kolkata");

  const [events, setEvents] = useState<CalendarEvent[]>([]);
  const [conflictLogs, setConflictLogs] = useState<ConflictLogEntry[]>([]);
  const [conflictCount, setConflictCount] = useState<number>(0);
  const [isLoadingLogs, setIsLoadingLogs] = useState(false);
  const [filteredOwnerEmail, setFilteredOwnerEmail] = useState<string | null>(null);

  // Restore saved user preferences (timezone & viewMode) cleanly on mount
  useEffect(() => {
    try {
      const savedTz = window.localStorage.getItem(STORAGE_TZ_KEY);
      if (savedTz && SUPPORTED_TIMEZONES.some((z) => z.value === savedTz)) {
        setTimezone(savedTz);
      }
      const savedView = window.localStorage.getItem(STORAGE_VIEW_KEY);
      if (savedView === "day" || savedView === "week") {
        setViewMode(savedView);
      }
    } catch {
      // Ignore storage access errors in private browsing
    }
  }, []);

  const handleViewModeChange = useCallback((mode: CalendarViewMode) => {
    setViewMode(mode);
    try {
      window.localStorage.setItem(STORAGE_VIEW_KEY, mode);
    } catch {
      // Ignore
    }
  }, []);

  const handleTimezoneChange = useCallback((tz: string) => {
    setTimezone(tz);
    try {
      window.localStorage.setItem(STORAGE_TZ_KEY, tz);
    } catch {
      // Ignore
    }
  }, []);

  const [isSyncing, setIsSyncing] = useState(false);
  const [lastSyncedAt, setLastSyncedAt] = useState<Date | null>(null);
  const [syncTick, setSyncTick] = useState(0);
  const [bannerError, setBannerError] = useState<string | null>(null);

  // Overlays & Toasts
  const [previewEvent, setPreviewEvent] = useState<CalendarEvent | null>(null);
  const [previewAnchorRect, setPreviewAnchorRect] = useState<PopoverAnchorRect | null>(null);
  const [previewConfirmCancel, setPreviewConfirmCancel] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editingEvent, setEditingEvent] = useState<CalendarEvent | null>(null);
  const [modalDateKey, setModalDateKey] = useState<string | undefined>(undefined);
  const [modalStartHour, setModalStartHour] = useState<number | undefined>(undefined);
  const [modalConfirmCancel, setModalConfirmCancel] = useState(false);
  const [logsOpen, setLogsOpen] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const pushToast = useCallback(
    (tone: ToastTone, title: string, description?: string) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      setToasts((prev) => [...prev.slice(-2), { id, tone, title, description }]);
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 4200);
    },
    []
  );

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const fetchWindow = useMemo(() => {
    const week = getWeekDates(anchorDate);
    const start = addDays(week[0], -1);
    const end = addDays(week[6], 2);
    return {
      timeMin: `${formatDateKey(start)}T00:00:00`,
      timeMax: `${formatDateKey(end)}T23:59:59`,
    };
  }, [anchorDate]);

  const inFlightRef = useRef(false);

  const syncNow = useCallback(
    async (silent = false, showSuccessToast = false) => {
      if ((!previewMode && !accessToken) || inFlightRef.current) return;
      inFlightRef.current = true;
      if (!silent) setIsSyncing(true);

      try {
        const eventsRes = previewMode
          ? await fetchPublicEvents({
              timeMin: fetchWindow.timeMin,
              timeMax: fetchWindow.timeMax,
              timezone,
            })
          : await fetchEvents(accessToken, {
              timeMin: fetchWindow.timeMin,
              timeMax: fetchWindow.timeMax,
              timezone,
            });
        if (!eventsRes || !Array.isArray(eventsRes.events)) {
          throw new Error(
            "Could not reach the SharedCal API properly. Please verify the backend is running."
          );
        }
        setEvents(eventsRes.events);
        if (typeof eventsRes.conflict_count === "number") {
          setConflictCount(eventsRes.conflict_count);
        }
        if (eventsRes.current_user_name) {
          setResolvedUserName(eventsRes.current_user_name);
        }
        setLastSyncedAt(new Date());
        setBannerError(null);
        if (showSuccessToast) {
          pushToast("info", "Calendar refreshed", "Up to date with Google Calendar.");
        }
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          setBannerError("Your Google session expired. Please sign in again.");
        } else if (err instanceof Error) {
          setBannerError(err.message);
        }
      } finally {
        inFlightRef.current = false;
        setIsSyncing(false);
      }
    },
    [previewMode, accessToken, fetchWindow.timeMin, fetchWindow.timeMax, timezone, pushToast]
  );

  const openConflictLogsDrawer = useCallback(async () => {
    if (previewMode) {
      pushToast(
        "info",
        "Read-only preview",
        "Sign in as User A or User B to inspect full conflict audit logs."
      );
      return;
    }
    setLogsOpen(true);
    if (!accessToken) return;
    setIsLoadingLogs(true);
    try {
      const logs = await fetchConflictLogs(accessToken, 25);
      setConflictLogs(Array.isArray(logs) ? logs : []);
      setConflictCount(Array.isArray(logs) ? logs.length : 0);
    } catch {
      // Keep previously loaded logs if any
    } finally {
      setIsLoadingLogs(false);
    }
  }, [previewMode, accessToken, pushToast]);

  useEffect(() => {
    syncNow(false);
  }, [syncNow]);

  // Automatic 5-second live polling + instant refresh when returning to tab
  useEffect(() => {
    if (!previewMode && !accessToken) return;

    const interval = setInterval(() => {
      if (document.visibilityState === "visible") {
        syncNow(true);
      }
    }, POLL_INTERVAL_MS);

    const onFocus = () => syncNow(true);
    const onVisibility = () => {
      if (document.visibilityState === "visible") syncNow(true);
    };

    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      clearInterval(interval);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [accessToken, syncNow]);

  useEffect(() => {
    const t = setInterval(() => setSyncTick((n) => n + 1), 2000);
    return () => clearInterval(t);
  }, []);

  const lastSyncedLabel = useMemo(() => {
    void syncTick;
    if (isSyncing && !lastSyncedAt) return "Syncing...";
    if (!lastSyncedAt) return "Live sync";
    const secs = Math.max(
      0,
      Math.floor((Date.now() - lastSyncedAt.getTime()) / 1000)
    );
    if (secs < 4) return "Synced just now";
    if (secs < 60) return `Synced ${secs}s ago`;
    return `Synced ${Math.floor(secs / 60)}m ago`;
  }, [isSyncing, lastSyncedAt, syncTick]);

  // Detect duplicate display names across accounts (e.g., two Gmail accounts with same full name)
  const duplicateNameSet = useMemo(() => {
    const nameToEmails = new Map<string, Set<string>>();
    const register = (name: string, email: string) => {
      const n = name.trim().toLowerCase();
      const e = email.trim().toLowerCase();
      if (!n || !e) return;
      const set = nameToEmails.get(n) || new Set<string>();
      set.add(e);
      nameToEmails.set(n, set);
    };
    register(userName, userEmail);
    for (const ev of events) {
      register(ev.owner_name, ev.owner_email);
    }
    const dups = new Set<string>();
    nameToEmails.forEach((emails, name) => {
      if (emails.size > 1) dups.add(name);
    });
    return dups;
  }, [events, userName, userEmail]);

  const visibleEvents = useMemo(() => {
    if (!filteredOwnerEmail) return events;
    return events.filter(
      (ev) => ev.owner_email.toLowerCase() === filteredOwnerEmail.toLowerCase()
    );
  }, [events, filteredOwnerEmail]);

  const todayKey = getZonedParts(new Date(), timezone).dateKey;

  const handlePrev = useCallback(
    () => setAnchorDate((d) => addDays(d, viewMode === "day" ? -1 : -7)),
    [viewMode]
  );
  const handleNext = useCallback(
    () => setAnchorDate((d) => addDays(d, viewMode === "day" ? 1 : 7)),
    [viewMode]
  );
  const handleToday = useCallback(() => setAnchorDate(new Date()), []);

  const openCreateModal = useCallback(
    (dateKey?: string, startHour?: number) => {
      if (previewMode) {
        pushToast(
          "info",
          "Read-only preview mode",
          "Sign in with an authorized Google account (User A or User B) to schedule events."
        );
        return;
      }
      setPreviewEvent(null);
      setPreviewConfirmCancel(false);
      setEditingEvent(null);
      setModalConfirmCancel(false);
      setModalDateKey(dateKey || formatDateKey(anchorDate));
      setModalStartHour(startHour ?? 10);
      setModalOpen(true);
    },
    [previewMode, anchorDate, pushToast]
  );

  const openPreviewCard = useCallback(
    (event: CalendarEvent, anchorRect?: PopoverAnchorRect) => {
      setModalOpen(false);
      setPreviewEvent(event);
      setPreviewAnchorRect(anchorRect || null);
      setPreviewConfirmCancel(false);
    },
    []
  );

  const openEditFromPreview = useCallback((event: CalendarEvent) => {
    setPreviewEvent(null);
    setPreviewAnchorRect(null);
    setPreviewConfirmCancel(false);
    setEditingEvent(event);
    setModalConfirmCancel(false);
    setModalDateKey(undefined);
    setModalStartHour(undefined);
    setModalOpen(true);
  }, []);

  const openCancelFromCard = useCallback(
    (event: CalendarEvent, anchorRect?: PopoverAnchorRect) => {
      setModalOpen(false);
      setPreviewEvent(event);
      setPreviewAnchorRect(anchorRect || null);
      setPreviewConfirmCancel(true);
    },
    []
  );

  // Keyboard shortcuts (Nielsen #7 — Flexibility & Efficiency of Use)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (modalOpen || logsOpen || previewEvent) return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.key === "t" || e.key === "T") {
        e.preventDefault();
        handleToday();
      } else if (e.key === "d" || e.key === "D") {
        e.preventDefault();
        handleViewModeChange("day");
      } else if (e.key === "w" || e.key === "W") {
        e.preventDefault();
        handleViewModeChange("week");
      } else if (e.key === "n" || e.key === "N") {
        e.preventDefault();
        openCreateModal();
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        handlePrev();
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        handleNext();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    modalOpen,
    logsOpen,
    previewEvent,
    handleToday,
    handlePrev,
    handleNext,
    openCreateModal,
    handleViewModeChange,
  ]);

  const handleModalSaved = (
    action: "created" | "updated" | "deleted",
    eventTitle: string,
    flaggedConflict = false
  ) => {
    setModalOpen(false);
    setEditingEvent(null);
    if (action === "created") {
      pushToast(
        flaggedConflict ? "error" : "success",
        flaggedConflict
          ? `Booked "${eventTitle}" (Flagged Overlap)`
          : `Booked "${eventTitle}"`,
        flaggedConflict
          ? "Added to the calendar and highlighted in red so the team can resolve the overlap."
          : "Added to the shared Google Calendar."
      );
    } else if (action === "updated") {
      pushToast(
        flaggedConflict ? "error" : "success",
        flaggedConflict
          ? `Updated "${eventTitle}" (Flagged Overlap)`
          : `Updated "${eventTitle}"`,
        flaggedConflict
          ? "Saved and highlighted in red because it overlaps another meeting."
          : "Changes synced to Google Calendar."
      );
    } else {
      pushToast(
        "info",
        `Cancelled "${eventTitle}"`,
        "Removed from the shared Google Calendar for everyone."
      );
    }
    syncNow(false);
  };

  return (
    <div className="h-screen flex flex-col bg-slate-50 overflow-hidden">
      <Header
        anchorDate={anchorDate}
        viewMode={viewMode}
        timezone={timezone}
        isSyncing={isSyncing}
        lastSyncedLabel={lastSyncedLabel}
        conflictLogCount={conflictCount}
        userName={userName}
        userEmail={userEmail}
        userImage={userImage}
        onPrev={handlePrev}
        onNext={handleNext}
        onToday={handleToday}
        onViewModeChange={handleViewModeChange}
        onTimezoneChange={handleTimezoneChange}
        onRefresh={() => syncNow(false, true)}
        onNewEvent={() => openCreateModal()}
        onOpenConflictLogs={openConflictLogsDrawer}
        onToggleMobileSidebar={() => setMobileSidebarOpen((v) => !v)}
      />

      {previewMode && (
        <div className="bg-indigo-50 border-b border-indigo-200 px-5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs sm:text-sm text-indigo-950">
          <div className="flex items-center gap-2">
            <Eye className="h-4 w-4 text-indigo-600 shrink-0" />
            <span>
              <strong>Reviewer Preview (Read-Only)</strong> — Live synced with the
              Shared Google Calendar. Sign in as User A or User B to schedule or edit.
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {onExitPreview && (
              <button
                type="button"
                onClick={onExitPreview}
                className="px-3 py-1 rounded-lg bg-white border border-indigo-200 text-indigo-800 text-xs font-semibold hover:bg-indigo-100/60 transition"
              >
                Back to Sign-In
              </button>
            )}
            <button
              type="button"
              onClick={() => signIn("google")}
              className="px-3 py-1 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700 transition"
            >
              Sign in with Google
            </button>
          </div>
        </div>
      )}

      {bannerError && (
        <div
          role="alert"
          className="bg-rose-50 border-b border-rose-200 px-5 py-2.5 flex items-center justify-between gap-3 text-sm text-rose-900"
        >
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 text-rose-600 shrink-0" />
            <span>{bannerError}</span>
          </div>
          {bannerError.toLowerCase().includes("sign in") && (
            <button
              type="button"
              onClick={() => signIn("google")}
              className="px-3.5 py-1.5 rounded-lg bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700 transition shrink-0"
            >
              Sign in again
            </button>
          )}
        </div>
      )}

      <main className="flex-1 flex min-h-0 overflow-hidden">
        <MiniCalendar
          selectedDate={anchorDate}
          todayKey={todayKey}
          timezone={timezone}
          events={events}
          filteredOwnerEmail={filteredOwnerEmail}
          currentUserEmail={userEmail}
          currentUserName={userName}
          duplicateNameSet={duplicateNameSet}
          lastSyncedLabel={lastSyncedLabel}
          mobileOpen={mobileSidebarOpen}
          onCloseMobile={() => setMobileSidebarOpen(false)}
          onSelectDate={(d) => setAnchorDate(d)}
          onFilterOwner={setFilteredOwnerEmail}
          onTimezoneChange={handleTimezoneChange}
          onNewEvent={() => openCreateModal()}
          onSelectEvent={openPreviewCard}
        />

        <CalendarGrid
          anchorDate={anchorDate}
          viewMode={viewMode}
          timezone={timezone}
          events={visibleEvents}
          currentUserEmail={userEmail}
          duplicateNameSet={duplicateNameSet}
          onSelectEmptySlot={(dateKey, startHour) =>
            openCreateModal(dateKey, startHour)
          }
          onSelectEvent={openPreviewCard}
          onRequestCancelEvent={openCancelFromCard}
        />
      </main>

      {previewEvent && (
        <EventPreviewModal
          event={previewEvent}
          allEvents={events}
          anchorRect={previewAnchorRect}
          accessToken={accessToken}
          currentUserEmail={userEmail}
          timezone={timezone}
          duplicateNameSet={duplicateNameSet}
          initialConfirmCancel={previewConfirmCancel}
          onClose={() => {
            setPreviewEvent(null);
            setPreviewAnchorRect(null);
            setPreviewConfirmCancel(false);
          }}
          onEdit={openEditFromPreview}
          onDeleted={(eventTitle) => {
            setPreviewEvent(null);
            setPreviewAnchorRect(null);
            setPreviewConfirmCancel(false);
            pushToast(
              "info",
              `Cancelled "${eventTitle}"`,
              "Removed from the shared Google Calendar for everyone."
            );
            syncNow(false);
          }}
        />
      )}

      {modalOpen && (
        <EventModal
          accessToken={accessToken}
          currentUserEmail={userEmail}
          currentUserName={userName}
          defaultTimezone={timezone}
          initialEvent={editingEvent}
          initialDateKey={modalDateKey}
          initialStartHour={modalStartHour}
          initialConfirmCancel={modalConfirmCancel}
          onClose={() => {
            setModalOpen(false);
            setEditingEvent(null);
            setModalConfirmCancel(false);
          }}
          onSaved={handleModalSaved}
        />
      )}

      {logsOpen && (
        <ConflictLogsDrawer
          logs={conflictLogs}
          isLoading={isLoadingLogs}
          onClose={() => setLogsOpen(false)}
        />
      )}

      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}
