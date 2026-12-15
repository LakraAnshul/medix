/** Display helpers for the Medicine Recommendation UI. */
import type {PriceOut, SourceRef} from '../../lib/medicineApi';

/** ₹ amount. Unit prices (per tablet etc.) are often under ₹10, so they keep up to 2–3 decimals. */
export function rupees(value: number | null | undefined, maxDecimals = 2): string {
  if (value === null || value === undefined) return '—';
  return `₹${value.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: maxDecimals})}`;
}

/** '2024-03-26' -> '26 Mar 2024' (parsed as a calendar date, never shifted by the viewer's timezone). */
export function shortDate(iso: string | null | undefined): string {
  if (!iso) return '';
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  if (!y || !m || !d) return iso;
  return new Date(y, m - 1, d).toLocaleDateString('en-IN', {day: 'numeric', month: 'short', year: 'numeric'});
}

/** 'NPPA All Drugs Ceiling Prices · order 1547(E), 26 Mar 2024 · page 29' */
export function sourceText(source: SourceRef): string {
  const parts = [source.source_name];
  if (source.drug_code) parts.push(`drug code ${source.drug_code}`);
  if (source.order_number) {
    parts.push(`order ${source.order_number}${source.order_date ? `, ${shortDate(source.order_date)}` : ''}`);
  }
  if (source.page) parts.push(`page ${source.page}`);
  return parts.join(' · ');
}

/** '₹1.03 per tablet', or the pack price when no per-unit price could be derived. */
export function unitPriceText(p: PriceOut): string {
  if (p.unit_price !== null && p.unit) return `${rupees(p.unit_price, 3)} per ${p.unit}`;
  return `${rupees(p.price)} ${p.basis === 'per_pack' ? 'per pack' : ''}`.trim();
}

export function titleCase(value: string): string {
  return value.replace(/\b\w/g, (c) => c.toUpperCase());
}
