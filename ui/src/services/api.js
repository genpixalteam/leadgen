const TOKEN_KEY = "leadgen_auth_token";

export function setAuthToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    // ignore
  }
}

export function getAuthToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

export async function apiJson(url, options) {
  const tok = getAuthToken();
  const headers = { ...(options?.headers || {}) };
  if (tok && !headers.Authorization) {
    headers.Authorization = `Bearer ${tok}`;
  }
  const res = await fetch(url, { credentials: "include", ...(options || {}), headers });
  const rawText = await res.text();
  let data = null;
  if (rawText && rawText.trim()) {
    try {
      data = JSON.parse(rawText);
    } catch {
      if (!res.ok) {
        console.error(`[API Error] ${options?.method || "GET"} ${url} -> ${res.status}:`, rawText);
      }
      throw new Error(`HTTP ${res.status}: ${rawText.slice(0, 200)}`);
    }
  }
  if (!res.ok) {
    const msg = (data && (data.error || data.detail)) || `HTTP ${res.status}`;
    console.error(`[API Error] ${options?.method || "GET"} ${url} -> ${res.status}:`, data);
    throw new Error(msg);
  }
  if (!data) {
    throw new Error(`Empty response from server (HTTP ${res.status})`);
  }
  return data;
}

export function formatSourceLabel(src) {
  const s = String(src || "").toLowerCase();
  if (s === "overture") return "Deep Places (Overture)";
  if (s === "osm") return "Fast Map (OSM)";
  return src || "Auto";
}

export function formatExcludedReason(reason) {
  const map = {
    needs_review: "Needs check",
    already_sent: "Already sent",
    no_email: "No email found",
    non_commercial: "Non-commercial",
    chain_or_giant: "Chain / brand",
    suppressed: "Blocked",
    duplicate_in_batch: "Duplicate",
  };
  return map[reason] || String(reason || "").replace(/_/g, " ");
}

export function formatOutreachStatus(status) {
  const map = {
    new: "New",
    contacted: "Contacted",
    interested: "Interested",
    not_interested: "Not Interested",
    replied: "Replied",
  };
  return map[status] || "New";
}

export function scoreTone(score) {
  const n = Number(score || 0);
  if (n >= 75) return "ok";
  if (n >= 55) return "warn";
  return "";
}

export function formatIndustryLabel(industry) {
  const map = {
    restaurant: "Restaurants & Food",
    clinic: "Clinics & Healthcare",
    salon: "Salons & Beauty",
    gym: "Gyms & Fitness",
    shop: "Retail & Shops",
    default: "Other Businesses",
  };
  const key = String(industry || "default").toLowerCase();
  return map[key] || formatCategoryLabel(key);
}

export function getCategoryBucket(lead) {
  const slug = String(lead?.category_slug || "").trim().toLowerCase();
  if (slug) return slug;
  const ind = String(lead?.industry || "default").toLowerCase();
  if (ind !== "default") return ind;
  const rawCat = String(lead?.category || "").trim().toLowerCase();
  return rawCat || "other";
}

export function formatCategoryLabel(cat) {
  const s = String(cat || "").trim();
  if (!s) return "Business";
  return s
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function formatBatchName(filename) {
  if (!filename || filename === "__all__") return "All Leads";
  const base = filename.replace(/\.xlsx$/i, "");
  // Match pattern: city_category_vertical_source_YYYYMMDD_HHMMSS
  const m = base.match(/^([a-z0-9]+)_([a-z0-9]+?)_(?:web_design|outdated_site|no_ssl|booking_gap|ecommerce_ready)_(overture|osm)_(\d{4})(\d{2})(\d{2})_/i);
  if (m) {
    const city = formatCategoryLabel(m[1]);
    const cat = formatCategoryLabel(m[2]);
    const src = m[3].toLowerCase() === "overture" ? "Overture" : "OSM";
    return `${city} • ${cat} (${src})`;
  }
  return formatCategoryLabel(base);
}
