"use client";

import { Loader2 } from "lucide-react";
import { useSession } from "next-auth/react";
import { useState } from "react";

import { CalendarApp } from "@/components/CalendarApp";
import { SignInView } from "@/components/SignInView";

export default function HomePage() {
  const { data: session, status } = useSession();
  const [previewMode, setPreviewMode] = useState(false);

  if (status === "loading") {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50">
        <div className="flex items-center gap-2.5 text-sm font-medium text-slate-600">
          <Loader2 className="h-5 w-5 animate-spin text-indigo-600" />
          <span>Loading SharedCal...</span>
        </div>
      </div>
    );
  }

  if (!session || session.error === "RefreshAccessTokenError") {
    if (previewMode) {
      return (
        <CalendarApp
          previewMode
          onExitPreview={() => setPreviewMode(false)}
        />
      );
    }
    return (
      <SignInView
        errorMessage={
          session?.error === "RefreshAccessTokenError"
            ? "Your Google Calendar authorization expired. Please sign in again."
            : undefined
        }
        onEnterPreview={() => setPreviewMode(true)}
      />
    );
  }

  return <CalendarApp />;
}
