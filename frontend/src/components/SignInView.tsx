"use client";

import { Calendar, CheckCircle2, Clock, Eye, RefreshCw, Users } from "lucide-react";
import { signIn } from "next-auth/react";

interface SignInViewProps {
  errorMessage?: string;
  onEnterPreview?: () => void;
}

export function SignInView({ errorMessage, onEnterPreview }: SignInViewProps) {
  return (
    <div className="min-h-screen flex flex-col justify-center items-center bg-gradient-to-br from-slate-50 via-white to-indigo-50/70 px-4 py-12">
      <div className="w-full max-w-md bg-white rounded-2xl shadow-xl shadow-slate-200/80 border border-slate-200 p-8 sm:p-9">
        <div className="flex items-center gap-3.5 mb-7">
          <div className="h-12 w-12 rounded-2xl bg-indigo-600 text-white flex items-center justify-center shadow-md shadow-indigo-200">
            <Calendar className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              SharedCal
            </h1>
            <p className="text-xs font-medium text-slate-600">
              Shared Team Calendar
            </p>
          </div>
        </div>

        <h2 className="text-2xl font-bold tracking-tight text-slate-900 mb-2">
          Welcome back
        </h2>
        <p className="text-sm text-slate-600 leading-relaxed mb-7">
          Sign in with your Google account to see everyone&apos;s schedule in one
          place, book meetings without double-booking, and stay in sync
          automatically.
        </p>

        {errorMessage && (
          <div
            role="alert"
            className="mb-5 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800"
          >
            {errorMessage}
          </div>
        )}

        <button
          type="button"
          onClick={() => signIn("google")}
          className="w-full min-h-[48px] flex items-center justify-center gap-3 rounded-xl bg-slate-900 hover:bg-slate-800 active:bg-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 focus-visible:ring-offset-2 text-white font-semibold text-sm px-5 py-3 transition shadow-sm"
        >
          <svg className="h-5 w-5" viewBox="0 0 24 24" aria-hidden="true">
            <path
              fill="#4285F4"
              d="M23.49 12.27c0-.79-.07-1.55-.2-2.27H12v4.3h6.45a5.52 5.52 0 0 1-2.39 3.62v3h3.87c2.26-2.09 3.56-5.17 3.56-8.65z"
            />
            <path
              fill="#34A853"
              d="M12 24c3.24 0 5.95-1.07 7.93-2.91l-3.87-3c-1.07.72-2.44 1.15-4.06 1.15-3.12 0-5.77-2.11-6.72-4.94H1.28v3.1A12 12 0 0 0 12 24z"
            />
            <path
              fill="#FBBC05"
              d="M5.28 14.3a7.18 7.18 0 0 1 0-4.6V6.6H1.28a12 12 0 0 0 0 10.8l4-3.1z"
            />
            <path
              fill="#EA4335"
              d="M12 4.76c1.76 0 3.34.61 4.58 1.8l3.44-3.44C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.28 6.6l4 3.1c.95-2.83 3.6-4.94 6.72-4.94z"
            />
          </svg>
          Sign in with Google
        </button>

        {onEnterPreview && (
          <button
            type="button"
            onClick={onEnterPreview}
            className="mt-3 w-full min-h-[44px] flex items-center justify-center gap-2 rounded-xl bg-white hover:bg-slate-50 border border-slate-300 text-slate-800 font-semibold text-sm px-5 py-2.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 transition"
          >
            <Eye className="h-4 w-4 text-indigo-600" />
            <span>Preview Shared Calendar (Read-Only)</span>
          </button>
        )}

        <ul className="mt-7 pt-6 border-t border-slate-100 space-y-3 text-sm text-slate-600">
          <li className="flex items-start gap-3">
            <Users className="h-4 w-4 text-blue-600 shrink-0 mt-1" />
            <span>
              <strong className="text-slate-900">Clear color coding</strong> shows
              at a glance who booked each event.
            </span>
          </li>
          <li className="flex items-start gap-3">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-1" />
            <span>
              <strong className="text-slate-900">No double-booking</strong> with
              one-click open time suggestions when slots overlap.
            </span>
          </li>
          <li className="flex items-start gap-3">
            <RefreshCw className="h-4 w-4 text-indigo-600 shrink-0 mt-1" />
            <span>
              <strong className="text-slate-900">Always up to date</strong> with
              live Google Calendar synchronization.
            </span>
          </li>
          <li className="flex items-start gap-3">
            <Clock className="h-4 w-4 text-amber-600 shrink-0 mt-1" />
            <span>
              <strong className="text-slate-900">Timezone friendly</strong> — view
              and schedule comfortably in your local time.
            </span>
          </li>
        </ul>
      </div>

      <p className="mt-6 text-xs text-slate-500 text-center">
        Secured with Google Sign-In. Your password is never shared or stored.
      </p>
    </div>
  );
}
