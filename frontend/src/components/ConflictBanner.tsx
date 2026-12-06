"use client";

import { AlertTriangle, ArrowRight, Clock, Flag, Loader2, Sparkles } from "lucide-react";

import { getUserColorTheme } from "@/lib/colors";
import type { AlternativeSlot, ConflictDetailResponse } from "@/types/calendar";

interface ConflictBannerProps {
  conflict: ConflictDetailResponse;
  onApplyAlternative: (slot: AlternativeSlot) => void;
  onBookAnyway?: () => void;
  isBookingAnyway?: boolean;
}

export function ConflictBanner({
  conflict,
  onApplyAlternative,
  onBookAnyway,
  isBookingAnyway = false,
}: ConflictBannerProps) {
  return (
    <div
      role="alert"
      className="rounded-2xl border-2 border-red-300 bg-red-50/85 p-4 space-y-3.5 shadow-sm"
    >
      <div className="flex items-start gap-3">
        <div className="h-8 w-8 rounded-full bg-red-100 text-red-700 flex items-center justify-center shrink-0 mt-0.5">
          <AlertTriangle className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <h4 className="text-sm font-bold text-red-950">
            This time slot overlaps an existing meeting
          </h4>
          <p className="text-xs sm:text-sm text-red-900 mt-0.5 leading-relaxed">
            {conflict.message}
          </p>
        </div>
      </div>

      {/* Conflicting Events Detail */}
      <div className="space-y-2">
        {conflict.conflicts.map((item) => {
          const theme = getUserColorTheme(item.owner_email);
          return (
            <div
              key={item.event_id}
              className="rounded-xl bg-white border border-red-200 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <span className={`h-3 w-3 rounded-full shrink-0 ${theme.dot}`} />
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-slate-900 truncate">
                    {item.title}
                  </div>
                  <div className="text-xs text-slate-600 truncate">
                    Booked by <strong className="text-slate-900">{item.owner_name}</strong>{" "}
                    <span className="text-slate-500">({item.owner_email})</span>
                  </div>
                </div>
              </div>
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-red-900 bg-red-100 px-2.5 py-1 rounded-lg shrink-0">
                <Clock className="h-3.5 w-3.5" />
                {item.formatted_range}
              </span>
            </div>
          );
        })}
      </div>

      {/* Recommended: Clickable One-Click Alternative Suggestions */}
      {conflict.alternatives.length > 0 && (
        <div className="pt-1">
          <div className="flex items-center gap-1.5 text-xs font-bold text-slate-900 mb-2">
            <Sparkles className="h-4 w-4 text-indigo-600" />
            <span>Recommended — pick an open time instead (1 click):</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {conflict.alternatives.map((slot) => (
              <button
                key={`${slot.start}-${slot.end}`}
                type="button"
                onClick={() => onApplyAlternative(slot)}
                className="min-h-[40px] inline-flex items-center justify-between gap-2 px-3.5 py-2 rounded-xl bg-white hover:bg-indigo-600 text-indigo-800 hover:text-white border border-indigo-200 hover:border-indigo-600 text-xs sm:text-sm font-semibold shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition group"
              >
                <span className="truncate">{slot.label}</span>
                <ArrowRight className="h-3.5 w-3.5 shrink-0 opacity-70 group-hover:translate-x-0.5 group-hover:opacity-100 transition" />
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Optional Override: Book Overlapping Meeting & Flag in Red */}
      {onBookAnyway && (
        <div className="pt-2.5 border-t border-red-200/80 flex flex-wrap items-center justify-between gap-2.5">
          <span className="text-xs text-red-900">
            Need this exact time anyway? It will be highlighted in <strong>red</strong> on the calendar.
          </span>
          <button
            type="button"
            disabled={isBookingAnyway}
            onClick={onBookAnyway}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-red-600 hover:bg-red-700 disabled:opacity-60 text-white text-xs font-semibold shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-600 transition shrink-0"
          >
            {isBookingAnyway ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Flag className="h-3.5 w-3.5" />
            )}
            <span>Schedule Anyway (Flag in Red)</span>
          </button>
        </div>
      )}
    </div>
  );
}
