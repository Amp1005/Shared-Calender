export type EventSource = "web" | "mcp" | "google_calendar";

export interface CalendarEvent {
  id: string;
  title: string;
  description: string;
  start: string;
  end: string;
  timezone: string;
  owner_email: string;
  owner_name: string;
  source: EventSource;
  html_link?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  is_all_day: boolean;
  transparency: string;
  has_conflict?: boolean;
  conflict_with?: string[];
  conflict_event_ids?: string[];
}

export interface OverlapMessage {
  id: string;
  event_ids: string[];
  author_email: string;
  author_name: string;
  text: string;
  created_at: string;
}

export interface ConflictingEventInfo {
  event_id: string;
  title: string;
  owner_name: string;
  owner_email: string;
  start: string;
  end: string;
  formatted_range: string;
}

export interface AlternativeSlot {
  start: string;
  end: string;
  timezone: string;
  label: string;
  same_day: boolean;
}

export interface ConflictDetailResponse {
  conflict: boolean;
  message: string;
  conflicts: ConflictingEventInfo[];
  alternatives: AlternativeSlot[];
  working_hours: string;
  requested_start: string;
  requested_end: string;
  timezone: string;
}

export interface ConflictLogEntry {
  id: string;
  attempted_by_email: string;
  attempted_by_name: string;
  attempted_title: string;
  requested_start: string;
  requested_end: string;
  timezone: string;
  action: "create" | "update";
  source: "web" | "mcp";
  conflicting_events: ConflictingEventInfo[];
  suggested_alternatives: AlternativeSlot[];
  created_at: string;
}

export interface EventListResponse {
  events: CalendarEvent[];
  calendar_id: string;
  timezone: string;
  synced_at: string;
  count: number;
  conflict_count?: number;
  current_user_name?: string | null;
}

export interface EventFormPayload {
  title: string;
  start: string;
  end: string;
  timezone: string;
  description: string;
  allow_conflict?: boolean;
}

export type CalendarViewMode = "week" | "day";
