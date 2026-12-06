"use client";

import { AlertTriangle, Clock, Loader2, X } from "lucide-react";
import { useEffect } from "react";

import { getUserColorTheme } from "@/lib/colors";
import type { ConflictLogEntry } from "@/types/calendar";

interface ConflictLogsDrawerProps {
  logs: ConflictLogEntry[];
  isLoading?: boolean;
  onClose: () => void;
}

export function ConflictLogsDrawer({
  logs,
  isLoading = false,
  onClose,
}: ConflictLogsDrawerProps) {
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="conflict-drawer-title"
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-200">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-full bg-amber-100 text-amber-700 flex items-center justify-center shrink-0">
              <AlertTriangle className="h-4 w-4" />
            </div>
            <div>
              <h2
                id="conflict-drawer-title"
                className="text-base font-bold text-slate-900"
              >
                Prevented Conflicts
              </h2>
              <p className="text-xs text-slate-600">
                Recent double-bookings caught automatically
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close conflict history"
            className="h-9 w-9 inline-flex items-center justify-center rounded-xl text-slate-500 hover:text-slate-900 hover:bg-slate-100 transition"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          {isLoading ? (
            <div className="flex items-center justify-center gap-2 py-14 text-sm text-slate-600">
              <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
              <span>Loading conflict history...</span>
            </div>
          ) : logs.length === 0 ? (
            <div className="text-center py-14 px-4">
              <p className="text-sm font-semibold text-slate-700">
                No conflicts recorded yet
              </p>
              <p className="text-xs text-slate-500 mt-1">
                When two bookings overlap, the blocked attempt and suggested open
                times will appear here.
              </p>
            </div>
          ) : (
            logs.map((entry) => (
              <div
                key={entry.id}
                className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-2.5"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-bold text-slate-900">
                      {entry.attempted_title}
                    </div>
                    <div className="text-xs text-slate-600 mt-0.5">
                      Attempted by{" "}
                      <strong className="text-slate-900">
                        {entry.attempted_by_name}
                      </strong>{" "}
                      via {entry.source === "mcp" ? "Assistant" : "SharedCal"}
                    </div>
                  </div>
                  <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 text-[11px] font-bold capitalize shrink-0">
                    {entry.action}
                  </span>
                </div>

                {entry.conflicting_events.map((c) => {
                  const theme = getUserColorTheme(c.owner_email);
                  return (
                    <div
                      key={c.event_id}
                      className="rounded-lg bg-white border border-amber-200 px-3 py-2 text-xs"
                    >
                      <div className="flex items-center gap-2 font-semibold text-slate-900">
                        <span
                          className={`h-2.5 w-2.5 rounded-full shrink-0 ${theme.dot}`}
                        />
                        <span>
                          Overlapped {c.owner_name}: &ldquo;{c.title}&rdquo;
                        </span>
                      </div>
                      <div className="text-amber-800 flex items-center gap-1.5 mt-1 pl-4 font-medium">
                        <Clock className="h-3.5 w-3.5" />
                        <span>{c.formatted_range}</span>
                      </div>
                    </div>
                  );
                })}

                {entry.suggested_alternatives.length > 0 && (
                  <div className="text-xs text-slate-700 leading-relaxed">
                    <span className="font-semibold text-slate-900">
                      Open alternatives:{" "}
                    </span>
                    {entry.suggested_alternatives.map((a) => a.label).join(" · ")}
                  </div>
                )}

                <div className="text-[11px] text-slate-500">
                  {new Date(entry.created_at).toLocaleString()}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
