import type {
  CalendarEvent,
  ConflictDetailResponse,
  ConflictLogEntry,
  EventFormPayload,
  EventListResponse,
  OverlapMessage,
} from "@/types/calendar";

const BACKEND_URL = (
  process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000"
).replace(/\/+$/, "");

export class ConflictApiError extends Error {
  public readonly conflict: ConflictDetailResponse;

  constructor(conflict: ConflictDetailResponse) {
    super(conflict.message);
    this.name = "ConflictApiError";
    this.conflict = conflict;
  }
}

export class ApiError extends Error {
  public readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function authHeaders(accessToken: string): HeadersInit {
  return {
    Authorization: `Bearer ${accessToken}`,
    "Content-Type": "application/json",
    Accept: "application/json",
  };
}

async function parseErrorDetail(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") return body.detail;
    if (typeof body?.message === "string") return body.message;
    return JSON.stringify(body);
  } catch {
    return res.statusText || `HTTP ${res.status}`;
  }
}

export async function fetchEvents(
  accessToken: string,
  params: { timeMin: string; timeMax: string; timezone: string }
): Promise<EventListResponse> {
  const qs = new URLSearchParams({
    time_min: params.timeMin,
    time_max: params.timeMax,
    timezone: params.timezone,
  });
  const res = await fetch(`${BACKEND_URL}/events?${qs.toString()}`, {
    method: "GET",
    headers: authHeaders(accessToken),
    cache: "no-store",
  });
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return res.json();
}

export async function fetchPublicEvents(params: {
  timeMin: string;
  timeMax: string;
  timezone: string;
}): Promise<EventListResponse> {
  const qs = new URLSearchParams({
    time_min: params.timeMin,
    time_max: params.timeMax,
    timezone: params.timezone,
  });
  const res = await fetch(`${BACKEND_URL}/public/events?${qs.toString()}`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return res.json();
}

export async function checkConflicts(
  accessToken: string,
  payload: {
    start: string;
    end: string;
    timezone: string;
    exclude_event_id?: string;
  }
): Promise<ConflictDetailResponse> {
  const res = await fetch(`${BACKEND_URL}/events/check-conflicts`, {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return res.json();
}

export async function createEvent(
  accessToken: string,
  payload: EventFormPayload
): Promise<CalendarEvent> {
  const res = await fetch(`${BACKEND_URL}/events`, {
    method: "POST",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
  if (res.status === 409) {
    const conflictBody: ConflictDetailResponse = await res.json();
    throw new ConflictApiError(conflictBody);
  }
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return res.json();
}

export async function updateEvent(
  accessToken: string,
  eventId: string,
  payload: Partial<EventFormPayload>
): Promise<CalendarEvent> {
  const res = await fetch(`${BACKEND_URL}/events/${encodeURIComponent(eventId)}`, {
    method: "PATCH",
    headers: authHeaders(accessToken),
    body: JSON.stringify(payload),
  });
  if (res.status === 409) {
    const conflictBody: ConflictDetailResponse = await res.json();
    throw new ConflictApiError(conflictBody);
  }
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return res.json();
}

export async function deleteEvent(
  accessToken: string,
  eventId: string
): Promise<{ deleted: boolean; event_id: string; message: string }> {
  const res = await fetch(`${BACKEND_URL}/events/${encodeURIComponent(eventId)}`, {
    method: "DELETE",
    headers: authHeaders(accessToken),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return res.json();
}

export async function fetchConflictLogs(
  accessToken: string,
  limit = 25
): Promise<ConflictLogEntry[]> {
  const res = await fetch(`${BACKEND_URL}/conflicts?limit=${limit}`, {
    method: "GET",
    headers: authHeaders(accessToken),
    cache: "no-store",
  });
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return res.json();
}

export async function fetchOverlapMessages(
  accessToken: string,
  eventId: string,
  relatedEventIds: string[] = []
): Promise<OverlapMessage[]> {
  const qs = new URLSearchParams();
  if (relatedEventIds.length > 0) {
    qs.set("related_ids", relatedEventIds.join(","));
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const res = await fetch(
    `${BACKEND_URL}/events/${encodeURIComponent(eventId)}/messages${suffix}`,
    {
      method: "GET",
      headers: authHeaders(accessToken),
      cache: "no-store",
    }
  );
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return res.json();
}

export async function postOverlapMessage(
  accessToken: string,
  eventId: string,
  text: string,
  relatedEventIds: string[] = []
): Promise<OverlapMessage> {
  const res = await fetch(
    `${BACKEND_URL}/events/${encodeURIComponent(eventId)}/messages`,
    {
      method: "POST",
      headers: authHeaders(accessToken),
      body: JSON.stringify({
        text,
        related_event_ids: relatedEventIds,
      }),
    }
  );
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return res.json();
}

export async function deleteOverlapMessage(
  accessToken: string,
  eventId: string,
  messageId: string
): Promise<void> {
  const res = await fetch(
    `${BACKEND_URL}/events/${encodeURIComponent(eventId)}/messages/${encodeURIComponent(
      messageId
    )}`,
    {
      method: "DELETE",
      headers: authHeaders(accessToken),
    }
  );
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
}
