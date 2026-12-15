import React from 'react';
import {Info, PiggyBank, Scale, TrendingUp} from 'lucide-react';
import type {ComparisonOut, ComparisonSide} from '../../lib/medicineApi';
import {rupees, shortDate} from './medicineFormat';

const KIND_LABEL: Record<string, string> = {
  your_product: 'Your brand (notified retail price)',
  nppa_ceiling: 'NPPA ceiling price',
  jan_aushadhi: 'Jan Aushadhi MRP',
};

function Side({side, unit, emphasis}: {side: ComparisonSide; unit: string; emphasis?: boolean}) {
  return (
    <div className="rounded-2xl bg-white/80 p-4 min-w-0">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        {KIND_LABEL[side.kind] ?? side.kind}
      </p>
      <p className={`mt-1 font-serif-display text-[#0f233a] ${emphasis ? 'text-3xl' : 'text-2xl'}`}>
        {rupees(side.unit_price, 3)}
        <span className="ml-1 text-xs font-sans text-slate-500">per {unit}</span>
      </p>
      <p className="mt-1 text-xs text-slate-500 break-words">
        {side.label}
        {side.date ? ` · ${shortDate(side.date)}` : ''}
      </p>
    </div>
  );
}

/** Jan Aushadhi versus the best available reference, always per the same unit. */
export default function PriceComparison({comparison}: {comparison: ComparisonOut}) {
  const {status, unit, reference, alternative} = comparison;
  const tone =
    status === 'saving' ? 'bg-[#d8effa]' : status === 'no_saving' ? 'bg-[#fee9d7]' : 'bg-slate-100';
  const Icon = status === 'saving' ? PiggyBank : status === 'no_saving' ? Scale : Info;
  const heading =
    status === 'saving'
      ? 'Potential saving with Jan Aushadhi'
      : status === 'no_saving'
        ? 'Jan Aushadhi is not cheaper in this data'
        : 'These prices cannot be compared directly';

  return (
    <section className={`rounded-3xl p-5 sm:p-6 ${tone}`} aria-label="Price comparison">
      <div className="flex items-center gap-2.5 mb-4">
        <span className="w-9 h-9 rounded-full bg-white/80 flex items-center justify-center text-[#0f233a]">
          <Icon className="w-4.5 h-4.5" aria-hidden="true" />
        </span>
        <h3 className="font-serif-display text-lg text-[#0f233a] font-normal">{heading}</h3>
      </div>

      {reference && alternative && unit && (
        <div className="grid gap-3 sm:grid-cols-3">
          <Side side={reference} unit={unit} />
          <Side side={alternative} unit={unit} />
          <div className="rounded-2xl bg-[#0f233a] text-white p-4 min-w-0">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-white/70">
              {status === 'saving' ? 'Difference' : 'Result'}
            </p>
            {status === 'saving' && comparison.saving_per_unit !== null ? (
              <>
                <p className="mt-1 font-serif-display text-3xl">
                  {rupees(comparison.saving_per_unit, 3)}
                  <span className="ml-1 text-xs font-sans text-white/70">per {unit}</span>
                </p>
                <p className="mt-1 text-xs text-white/80 flex items-center gap-1">
                  <TrendingUp className="w-3.5 h-3.5" aria-hidden="true" />
                  {comparison.saving_percent?.toFixed(1)}% lower
                  {comparison.saving_per_pack !== null && comparison.pack_quantity
                    ? ` · about ${rupees(comparison.saving_per_pack)} on a pack of ${comparison.pack_quantity}`
                    : ''}
                </p>
              </>
            ) : (
              <p className="mt-2 text-sm text-white/90 leading-relaxed">
                No saving: the Jan Aushadhi price is not lower than the reference.
              </p>
            )}
          </div>
        </div>
      )}

      {comparison.notes.length > 0 && (
        <ul className="mt-4 space-y-1 text-xs text-slate-600 leading-relaxed">
          {comparison.notes.map((note) => (
            <li key={note} className="flex gap-2">
              <Info className="w-3.5 h-3.5 mt-0.5 shrink-0 text-slate-400" aria-hidden="true" />
              <span>{note}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
