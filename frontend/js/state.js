/** Central application state & preferences. */

export const DEFAULT_TABLE_COLS = [
  "score",
  "name",
  "primary_email",
  "primary_phone",
  "city",
  "industry",
  "site_status",
  "sales_status",
  "assigned_to",
];

export const BUILTIN_COL_LABELS = {
  score: "Score",
  name: "Company",
  website: "Website",
  primary_email: "Email",
  email: "Email",
  primary_phone: "Phone",
  phone: "Phone",
  city: "City",
  country: "Country",
  industry: "Industry",
  description: "Description",
  address: "Address",
  primary_person: "Key Contact",
  people: "Key Contact",
  primary_role: "Role",
  job_title: "Role",
  linkedin: "LinkedIn",
  facebook: "Facebook",
  instagram: "Instagram",
  contact_form: "Contact Form",
  site_status: "Site Health",
  sales_status: "Stage",
  source: "Source",
  assigned_to: "Owner",
  tech_stack: "Tech Stack",
  opportunities: "Opportunities",
  created_at: "Added",
  email_verified: "Verified",
  verification_status: "Verified",
  campaign_name: "Campaign",
};

export const state = {
  token: null,
  me: null,
  meta: {
    industries: [],
    sources: {},
    sales_statuses: ["new", "contacted", "replied", "meeting", "won", "lost", "do_not_contact"],
    site_statuses: ["live", "redirect", "parked", "error", "down", "blocked", "unknown"],
  },
  users: [],
  campaigns: [],
  leadQuery: { page: 1, sort: "score", page_size: 50 },
  leadsLoading: false,
  leadsError: null,
  viewToken: 0,
  activeQuickFilter: "all",
  activeView: "dashboard",
  pollTimer: null,
  liveBadgeTimer: null,
  fieldDefs: [],
  fieldConfig: {
    collection_fields: [],
    display_fields: [],
    export_fields: [],
  },
  activeDisplayCols: [...DEFAULT_TABLE_COLS],
  selectedLeadIds: new Set(),
  lastLoadedLeads: null,
  sidebarCollapsed: false,
  theme: "light",
  onLogout: null,
  onNavigate: null,
};

export function storeGet(key, fallback = null) {
  try {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

export function storeSet(key, val) {
  try {
    if (val === null || val === undefined) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(val));
  } catch {}
}

export function can(role) {
  const rank = { viewer: 0, sales: 1, admin: 2 };
  return (rank[state.me?.role || "viewer"] ?? 0) >= (rank[role] ?? 99);
}

export function getFieldDef(id) {
  const found = state.fieldDefs.find((f) => f.id === id);
  if (found) return found;
  return {
    id,
    label: BUILTIN_COL_LABELS[id] || id.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
    category: "intelligence",
    description: "",
    required: false,
    supported_sources: {},
  };
}

export function mapFieldIdToTableCol(fid) {
  const map = {
    email: "primary_email",
    phone: "primary_phone",
    people: "primary_person",
    job_title: "primary_role",
    verification_status: "email_verified",
  };
  return map[fid] || fid;
}
