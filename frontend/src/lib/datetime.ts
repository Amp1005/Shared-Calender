export interface TimezoneOption {
  value: string;
  label: string;
  short: string;
}

export const SUPPORTED_TIMEZONES: TimezoneOption[] = [
  { value: "Asia/Kolkata", label: "India Standard Time (IST)", short: "IST" },
  { value: "UTC", label: "Coordinated Universal Time (UTC)", short: "UTC" },
  { value: "America/New_York", label: "Eastern Time (New York)", short: "ET" },
  { value: "America/Los_Angeles", label: "Pacific Time (Los Angeles)", short: "PT" },
  { value: "Europe/London", label: "London (GMT/BST)", short: "UK" },
  { value: "Asia/Singapore", label: "Singapore Time (SGT)", short: "SGT" },
  { value: "Asia/Tokyo", label: "Japan Standard Time (JST)", short: "JST" },
];

export interface ZonedDateParts {
  dateKey: string; // YYYY-MM-DD
  year: number;
  month: number; // 1-12
  day: number;
  hour: number; // 0-23
  minute: number; // 0-59
  minutesFromMidnight: number;
}

export function getZonedParts(isoString: string | Date, timeZone: string): ZonedDateParts {
  const dt = typeof isoString === "string" ? new Date(isoString) : isoString;
  const formatter = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const parts = formatter.formatToParts(dt);
  const map: Record<string, string> = {};
  for (const p of parts) {
    if (p.type !== "literal") map[p.type] = p.value;
  }
  const year = Number(map.year);
  const month = Number(map.month);
  const day = Number(map.day);
  const hour = Number(map.hour) % 24;
  const minute = Number(map.minute);
  const pad = (n: number) => String(n).padStart(2, "0");

  return {
    dateKey: `${year}-${pad(month)}-${pad(day)}`,
    year,
    month,
    day,
    hour,
    minute,
    minutesFromMidnight: hour * 60 + minute,
  };
}

export function formatDateKey(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function parseDateKey(dateKey: string): Date {
  const [y, m, d] = dateKey.split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1, 12, 0, 0, 0);
}

export function addDays(d: Date, delta: number): Date {
  const copy = new Date(d.getTime());
  copy.setDate(copy.getDate() + delta);
  return copy;
}

export function startOfWeek(d: Date): Date {
  const copy = new Date(d.getFullYear(), d.getMonth(), d.getDate(), 12, 0, 0, 0);
  const dayOfWeek = copy.getDay(); // 0 = Sun
  copy.setDate(copy.getDate() - dayOfWeek);
  return copy;
}

export function getWeekDates(anchor: Date): Date[] {
  const start = startOfWeek(anchor);
  return Array.from({ length: 7 }, (_, i) => addDays(start, i));
}

export function formatTime12hFromParts(hour: number, minute: number): string {
  const h = hour % 12 === 0 ? 12 : hour % 12;
  const meridiem = hour < 12 ? "AM" : "PM";
  return `${h}:${String(minute).padStart(2, "0")} ${meridiem}`;
}

export function formatEventTimeRange(startIso: string, endIso: string, timeZone: string): string {
  const s = getZonedParts(startIso, timeZone);
  const e = getZonedParts(endIso, timeZone);
  return `${formatTime12hFromParts(s.hour, s.minute)} – ${formatTime12hFromParts(e.hour, e.minute)}`;
}

export function formatHourLabel(hour: number): string {
  if (hour === 0) return "12 AM";
  if (hour < 12) return `${hour} AM`;
  if (hour === 12) return "12 PM";
  return `${hour - 12} PM`;
}

export function formatHeaderRange(anchor: Date, mode: "week" | "day"): string {
  if (mode === "day") {
    return anchor.toLocaleDateString("en-US", {
      weekday: "long",
      month: "long",
      day: "numeric",
      year: "numeric",
    });
  }
  const week = getWeekDates(anchor);
  const first = week[0];
  const last = week[6];
  const sameMonth = first.getMonth() === last.getMonth();
  if (sameMonth) {
    return `${first.toLocaleDateString("en-US", { month: "long" })} ${first.getDate()} – ${last.getDate()}, ${last.getFullYear()}`;
  }
  return `${first.toLocaleDateString("en-US", { month: "short", day: "numeric" })} – ${last.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}`;
}

export function buildLocalDateTimeString(dateKey: string, timeHHMM: string): string {
  return `${dateKey}T${timeHHMM}:00`;
}

export function extractTimeHHMM(isoString: string, timeZone: string): string {
  const p = getZonedParts(isoString, timeZone);
  return `${String(p.hour).padStart(2, "0")}:${String(p.minute).padStart(2, "0")}`;
}
