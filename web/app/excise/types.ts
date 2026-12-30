/** Shapes returned by the excise API (src/excise/api.py). */

export type Source = { page: number; bbox: [number, number, number, number]; text: string };

export type Status = "ok" | "credit" | "reversed" | "excluded" | "duplicate" | "review" | "outside";

export type Invoice = {
  file: string;
  vendor: string;
  invoice_no: string | null;
  invoice_date: string | null;
  received_date: string | null;
  cigarettes: number | null;
  status: Status;
  status_label: string;
  notes: string[];
  month_note: string | null;
  duplicate_of: string | null;
  cancels: string | null;
  sources: Record<string, Source>;
  pages: number;
};

export type Session = {
  session: string;
  month: number | null;
  items: Invoice[];
  totals: {
    files: number;
    included: number;
    set_aside: number;
    cigarettes: number;
    month_notes: number;
    by_vendor: Record<string, { invoices: number; cigarettes: number }>;
  };
};

export const API = "/api/excise";

export const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

export const FIELD_LABELS: Record<string, string> = {
  invoice_no: "Invoice no.",
  invoice_date: "Invoice date",
  received_date: "Received",
  cigarettes: "Cigarettes",
};

export const num = (n: number | null | undefined) => (n == null ? "—" : n.toLocaleString("en-US"));

export const usDate = (iso: string | null) => {
  if (!iso) return null;
  const [y, m, d] = iso.split("-");
  return `${m}/${d}/${y}`;
};

/** One sentence on why an invoice is not on the return. */
export function reason(it: Invoice): string {
  const text = rawReason(it);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function rawReason(it: Invoice): string {
  switch (it.status) {
    case "credit":
      return it.cancels ? `Credit memo reversing invoice ${it.cancels}` : "Credit memo";
    case "reversed":
      return "Cancelled by a credit memo in this batch";
    case "excluded":
      return it.notes.find((n) => /cigarette|fee/i.test(n)) ?? "No cigarettes on this document";
    case "duplicate":
      return `Same invoice as ${it.duplicate_of}`;
    case "outside":
      return (it.month_note ?? "Dated in another month").split(";")[0];
    case "review":
      return it.notes[0] ?? "A value could not be read";
    default:
      return "";
  }
}

export async function errorText(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
  } catch {
    // not JSON
  }
  if (res.status >= 500) {
    return "The excise service is not responding. Start it with `excise serve` and try again.";
  }
  return res.statusText || `Request failed (${res.status})`;
}

export function saveBlob(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

export function fileName(res: Response, fallback: string): string {
  const cd = res.headers.get("content-disposition") ?? "";
  return cd.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i)?.[1] ?? fallback;
}
