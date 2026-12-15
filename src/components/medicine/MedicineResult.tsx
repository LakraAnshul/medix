import React from 'react';
import {
  AlertCircle,
  AlertTriangle,
  BadgeCheck,
  CheckCircle2,
  HelpCircle,
  ListChecks,
  Pill,
  SearchX,
  Sparkles,
} from 'lucide-react';
import {Card, EmptyState} from '../../pages/DashboardLayout';
import {
  pretty,
  statusLabel,
  type ItemResult,
  type MatchStatus,
  type OptionOut,
  type PriceOut,
} from '../../lib/medicineApi';
import PriceComparison from './PriceComparison';
import {rupees, shortDate, sourceText, titleCase, unitPriceText} from './medicineFormat';

export interface Choice {
  query: string;
  medicineId: string | null;
}

const STATUS_STYLE: Record<MatchStatus, {icon: React.ElementType; className: string}> = {
  exact: {icon: CheckCircle2, className: 'bg-emerald-50 text-emerald-700 border-emerald-200'},
  needs_confirmation: {icon: HelpCircle, className: 'bg-amber-50 text-amber-800 border-amber-200'},
  ambiguous: {icon: ListChecks, className: 'bg-sky-50 text-sky-700 border-sky-200'},
  related_only: {icon: AlertTriangle, className: 'bg-amber-50 text-amber-800 border-amber-200'},
  no_match: {icon: SearchX, className: 'bg-slate-100 text-slate-600 border-slate-300'},
  invalid_input: {icon: AlertCircle, className: 'bg-red-50 text-red-700 border-red-200'},
};

/** Status is always icon + words, never colour alone. */
function MatchBadge({status}: {status: MatchStatus}) {
  const {icon: Icon, className} = STATUS_STYLE[status];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wide ${className}`}
    >
      <Icon className="w-3.5 h-3.5" aria-hidden="true" />
      {statusLabel(status)}
    </span>
  );
}

function OptionButtons({
  options,
  onChoose,
  busy,
}: {
  options: OptionOut[];
  onChoose: (c: Choice) => void;
  busy: boolean;
}) {
  return (
    <ul className="mt-4 grid gap-2 sm:grid-cols-2">
      {options.map((o) => (
        <li key={`${o.medicine_id ?? 'text'}-${o.query}`}>
          <button
            type="button"
            disabled={busy}
            onClick={() => onChoose({query: o.query, medicineId: o.medicine_id})}
            className="w-full text-left rounded-2xl border border-slate-200 bg-white px-4 py-3 hover:border-[#0f233a]/40 hover:shadow-sm transition disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-[#0f233a]/20"
          >
            <span className="block text-sm font-medium text-[#0f233a]">{o.label}</span>
            {o.detail && <span className="block text-xs text-slate-500 mt-0.5">{o.detail}</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}

function PriceLine({price, showPack}: {price: PriceOut; showPack?: boolean}) {
  return (
    <li className="py-3 first:pt-0 last:pb-0">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm font-medium text-[#0f233a] break-words">{price.label}</p>
          <p className="text-xs text-slate-500 mt-0.5">
            {showPack && price.pack_description ? `Pack: ${price.pack_description} · ` : ''}
            {price.price_type_label}, {price.tax_label}
          </p>
          <p className="text-[11px] text-slate-400 mt-0.5 break-words">{sourceText(price.source)}</p>
        </div>
        <div className="text-right shrink-0">
          <p className="text-sm font-semibold text-[#0f233a]">{unitPriceText(price)}</p>
          {price.basis === 'per_pack' && (
            <p className="text-xs text-slate-500">{rupees(price.price)} per pack</p>
          )}
        </div>
      </div>
    </li>
  );
}

function ExactView({result, onChoose, busy}: {result: ItemResult; onChoose: (c: Choice) => void; busy: boolean}) {
  const m = result.matched_medicine!;
  const hasJa = result.jan_aushadhi.length > 0;

  return (
    <div className="space-y-5">
      {/* The matched formulation */}
      <Card
        title="Matched medicine"
        aside={
          <span className="inline-flex items-center gap-1.5 text-xs text-slate-500">
            <Pill className="w-3.5 h-3.5" aria-hidden="true" />
            {titleCase(pretty(m.dosage_form))}
            {m.release_type !== 'not_specified' && ` · ${pretty(m.release_type)}`}
          </span>
        }
      >
        <p className="text-base font-medium text-[#0f233a]">{m.name}</p>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Ingredients and strengths</caption>
            <thead>
              <tr className="text-left text-xs text-slate-500">
                <th scope="col" className="py-1.5 pr-4 font-medium">
                  Ingredient
                </th>
                <th scope="col" className="py-1.5 font-medium">
                  Strength
                </th>
              </tr>
            </thead>
            <tbody>
              {m.ingredients.map((i) => (
                <tr key={i.name} className="border-t border-slate-100">
                  <td className="py-2 pr-4 font-medium text-[#0f233a]">{titleCase(i.name)}</td>
                  <td className="py-2 text-slate-700">{i.strength ?? 'not stated'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-xs text-slate-500">
          {m.is_combination ? 'Combination medicine: all ingredients must match. ' : ''}
          Matched on ingredient, strength, dosage form and release type.
        </p>
        {m.data_quality_flag && (
          <p className="mt-2 text-xs text-amber-800 flex items-start gap-1.5">
            <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" aria-hidden="true" />
            Some details of this record were hard to read from the source document. Verify the strength on the pack.
          </p>
        )}
        {result.assumptions.length > 0 && (
          <ul className="mt-3 space-y-1 text-xs text-sky-800 bg-sky-50 border border-sky-100 rounded-2xl px-3 py-2">
            {result.assumptions.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        )}
      </Card>

      {result.your_product && (
        <Card title="Brand you entered" tone="peach">
          <ul>
            <PriceLine price={result.your_product} />
          </ul>
          <p className="mt-2 text-xs text-slate-600">
            {result.your_product.manufacturer ? `Manufacturer: ${result.your_product.manufacturer}. ` : ''}
            Notified retail price, not today's price.
          </p>
        </Card>
      )}

      {result.comparison && <PriceComparison comparison={result.comparison} />}

      {/* Jan Aushadhi alternative */}
      <Card
        title="Generic alternative: Jan Aushadhi"
        aside={
          hasJa ? (
            <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700">
              <BadgeCheck className="w-4 h-4" aria-hidden="true" />
              Same ingredient, strength and form
            </span>
          ) : undefined
        }
      >
        {hasJa ? (
          <ul className="divide-y divide-slate-100">
            {result.jan_aushadhi.map((p) => (
              <React.Fragment key={`${p.source.drug_code}-${p.price}`}>
                <PriceLine price={p} showPack />
              </React.Fragment>
            ))}
          </ul>
        ) : (
          <EmptyState
            icon={<SearchX className="w-5 h-5" />}
            title="No Jan Aushadhi product for this exact formulation"
            description="The Jan Aushadhi list in our data has no product with this ingredient, strength, dosage form and release type."
          />
        )}
      </Card>

      {/* NPPA price references */}
      <Card title="NPPA price references">
        {result.nppa_ceiling.length === 0 && result.nppa_retail.length === 0 ? (
          <EmptyState title="No NPPA price for this exact formulation" />
        ) : (
          <div className="space-y-5">
            {result.nppa_ceiling.length > 0 && (
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">
                  Ceiling price (maximum legal price)
                </h4>
                <ul className="divide-y divide-slate-100">
                  {result.nppa_ceiling.map((p) => (
                    <React.Fragment key={`${p.source.order_number}-${p.price}`}>
                      <PriceLine price={p} />
                    </React.Fragment>
                  ))}
                </ul>
              </div>
            )}
            {result.nppa_retail.length > 0 && (
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">
                  Notified retail prices (historical)
                </h4>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <caption className="sr-only">NPPA notified retail price listings</caption>
                    <thead>
                      <tr className="text-left text-xs text-slate-500">
                        <th scope="col" className="py-1.5 pr-3 font-medium">
                          Listing
                        </th>
                        <th scope="col" className="py-1.5 pr-3 font-medium">
                          Company
                        </th>
                        <th scope="col" className="py-1.5 pr-3 font-medium text-right">
                          Price
                        </th>
                        <th scope="col" className="py-1.5 font-medium">
                          Order
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.nppa_retail.map((p) => (
                        <tr key={`${p.source.page}-${p.source.serial}-${p.price}-${p.label}`} className="border-t border-slate-100 align-top">
                          <td className="py-2 pr-3 font-medium text-[#0f233a]">{p.label}</td>
                          <td className="py-2 pr-3 text-slate-600">{p.marketing_company ?? p.manufacturer ?? '—'}</td>
                          <td className="py-2 pr-3 text-right whitespace-nowrap">{unitPriceText(p)}</td>
                          <td className="py-2 text-xs text-slate-500">
                            {p.source.order_number ?? '—'}
                            {p.source.order_date ? `, ${shortDate(p.source.order_date)}` : ''}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  Showing {result.nppa_retail.length} of {result.retail_listing_count} listing
                  {result.retail_listing_count === 1 ? '' : 's'}, newest first. These are prices notified on the stated
                  order date and exclude local taxes/GST.
                </p>
              </div>
            )}
          </div>
        )}
      </Card>

      {result.related.length > 0 && <RelatedList result={result} onChoose={onChoose} busy={busy} />}
    </div>
  );
}

function RelatedList({result, onChoose, busy}: {result: ItemResult; onChoose: (c: Choice) => void; busy: boolean}) {
  return (
    <Card title="Related, but not the same formulation">
      <p className="text-xs text-slate-500 mb-3">
        These share the same active ingredients but differ as described. They are not matches and are not used for the
        comparison above.
      </p>
      <ul className="divide-y divide-slate-100">
        {result.related.map((r) => (
          <li key={r.medicine_id} className="py-3 first:pt-0 last:pb-0 flex items-start justify-between gap-4">
            <div className="min-w-0">
              <p className="text-sm font-medium text-[#0f233a]">{r.medicine.name}</p>
              <p className="text-xs text-slate-500 mt-0.5">{r.difference_text}</p>
              <p className="text-[11px] text-slate-400 mt-0.5">
                {r.has_jan_aushadhi ? 'Jan Aushadhi price available' : 'No Jan Aushadhi product'}
                {r.has_nppa_ceiling ? ' · NPPA ceiling price available' : ''}
              </p>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => onChoose({query: r.query, medicineId: r.medicine_id})}
              className="shrink-0 rounded-full border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
            >
              Check this one
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** One medicine mention and everything we found for it. */
export default function MedicineResult({
  result,
  onChoose,
  busy,
}: {
  result: ItemResult;
  onChoose: (c: Choice) => void;
  busy: boolean;
}) {
  const parsed = result.parsed;
  const understood = [
    ...parsed.ingredients.map((i) => (i.strength ? `${titleCase(i.name)} ${i.strength}` : titleCase(i.name))),
    ...(parsed.brand ? [`Brand: ${titleCase(parsed.brand)}`] : []),
    ...(parsed.dosage_form ? [titleCase(pretty(parsed.dosage_form))] : []),
    ...(parsed.release_type ? [titleCase(pretty(parsed.release_type))] : []),
  ];

  return (
    <article className="space-y-4" aria-label={`Result for ${result.input_text}`}>
      <div className="flex flex-wrap items-center gap-3">
        <MatchBadge status={result.status} />
        {understood.length > 0 && (
          <p className="text-xs text-slate-500">
            Understood as: <span className="font-medium text-slate-700">{understood.join(' · ')}</span>
          </p>
        )}
      </div>
      <p className="text-sm text-slate-700 leading-relaxed">{result.message}</p>

      {result.status === 'exact' && result.matched_medicine && (
        <ExactView result={result} onChoose={onChoose} busy={busy} />
      )}

      {result.ai_hint && (
        <div className="rounded-2xl border border-violet-200 bg-violet-50 px-4 py-3 text-sm text-violet-900">
          <p className="flex items-center gap-1.5 font-medium">
            <Sparkles className="w-4 h-4" aria-hidden="true" />
            AI guess, not verified
          </p>
          <p className="mt-1 text-xs leading-relaxed">{result.ai_hint.note}</p>
        </div>
      )}

      {result.options.length > 0 && <OptionButtons options={result.options} onChoose={onChoose} busy={busy} />}

      {(result.status === 'related_only' || result.status === 'needs_confirmation') &&
        result.related.length > 0 &&
        result.options.length === 0 && <RelatedList result={result} onChoose={onChoose} busy={busy} />}

      {(result.status === 'no_match' || result.status === 'invalid_input') && (
        <EmptyState
          icon={<SearchX className="w-5 h-5" />}
          title={result.status === 'no_match' ? 'No matching medicine found' : 'Check what you typed'}
          description="Try the generic name with strength and form, for example 'paracetamol 650 mg tablet'."
        />
      )}
    </article>
  );
}
