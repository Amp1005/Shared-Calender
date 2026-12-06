export interface UserColorTheme {
  name: string;
  bg: string;
  bgHover: string;
  border: string;
  accent: string;
  text: string;
  subtext: string;
  dot: string;
  badgeBg: string;
  badgeText: string;
  ring: string;
}

// Distinct user colors — Green is reserved for Completed meetings and Red for Overlapping conflicts
const PALETTE: UserColorTheme[] = [
  {
    name: "Blue",
    bg: "bg-blue-50",
    bgHover: "hover:bg-blue-100/90",
    border: "border-blue-300",
    accent: "bg-blue-600",
    text: "text-blue-950",
    subtext: "text-blue-800",
    dot: "bg-blue-600",
    badgeBg: "bg-blue-100",
    badgeText: "text-blue-900",
    ring: "ring-blue-500",
  },
  {
    name: "Violet",
    bg: "bg-violet-50",
    bgHover: "hover:bg-violet-100/90",
    border: "border-violet-300",
    accent: "bg-violet-600",
    text: "text-violet-950",
    subtext: "text-violet-800",
    dot: "bg-violet-600",
    badgeBg: "bg-violet-100",
    badgeText: "text-violet-900",
    ring: "ring-violet-500",
  },
  {
    name: "Amber",
    bg: "bg-amber-50",
    bgHover: "hover:bg-amber-100/90",
    border: "border-amber-300",
    accent: "bg-amber-500",
    text: "text-amber-950",
    subtext: "text-amber-900",
    dot: "bg-amber-500",
    badgeBg: "bg-amber-100",
    badgeText: "text-amber-950",
    ring: "ring-amber-500",
  },
  {
    name: "Sky",
    bg: "bg-sky-50",
    bgHover: "hover:bg-sky-100/90",
    border: "border-sky-300",
    accent: "bg-sky-600",
    text: "text-sky-950",
    subtext: "text-sky-800",
    dot: "bg-sky-600",
    badgeBg: "bg-sky-100",
    badgeText: "text-sky-900",
    ring: "ring-sky-500",
  },
  {
    name: "Indigo",
    bg: "bg-indigo-50",
    bgHover: "hover:bg-indigo-100/90",
    border: "border-indigo-300",
    accent: "bg-indigo-600",
    text: "text-indigo-950",
    subtext: "text-indigo-800",
    dot: "bg-indigo-600",
    badgeBg: "bg-indigo-100",
    badgeText: "text-indigo-900",
    ring: "ring-indigo-500",
  },
  {
    name: "Fuchsia",
    bg: "bg-fuchsia-50",
    bgHover: "hover:bg-fuchsia-100/90",
    border: "border-fuchsia-300",
    accent: "bg-fuchsia-600",
    text: "text-fuchsia-950",
    subtext: "text-fuchsia-800",
    dot: "bg-fuchsia-600",
    badgeBg: "bg-fuchsia-100",
    badgeText: "text-fuchsia-900",
    ring: "ring-fuchsia-500",
  },
];

export function getUserColorTheme(email: string): UserColorTheme {
  const normalized = (email || "").trim().toLowerCase();
  let hash = 0;
  for (let i = 0; i < normalized.length; i += 1) {
    hash = (hash * 31 + normalized.charCodeAt(i)) >>> 0;
  }
  return PALETTE[hash % PALETTE.length];
}

export function getInitials(name: string, email?: string): string {
  const cleaned = (name || email || "?").trim();
  const parts = cleaned.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return cleaned.slice(0, 2).toUpperCase();
}

export function formatOwnerDisplayName(
  name: string,
  email: string,
  hasDuplicateName: boolean
): string {
  if (!hasDuplicateName) return name;
  const handle = email.split("@")[0] || email;
  return `${name} (${handle})`;
}
