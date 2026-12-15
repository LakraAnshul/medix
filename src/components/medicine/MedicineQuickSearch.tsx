import React, {useState} from 'react';
import {Link, useNavigate} from 'react-router-dom';
import {ArrowRight, Pill, Search} from 'lucide-react';
import {Card, fieldInputClass, primaryButtonClass} from '../../pages/DashboardLayout';
import {MAX_QUERY_CHARS} from '../../lib/medicineApi';

/** Patient dashboard entry point for Medicine Recommendation: a search box that opens the full page. */
export default function MedicineQuickSearch() {
  const [query, setQuery] = useState('');
  const navigate = useNavigate();

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const q = query.trim();
    navigate(q ? `/patient/medicines?q=${encodeURIComponent(q)}` : '/patient/medicines');
  };

  return (
    <Card
      title="Medicine Recommendation"
      tone="sky"
      aside={
        <Link
          to="/patient/medicines"
          className="inline-flex items-center gap-1 text-xs font-medium text-[#0f233a] hover:underline"
        >
          Open
          <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
        </Link>
      }
    >
      <div className="flex items-start gap-3">
        <span className="hidden sm:flex w-10 h-10 shrink-0 rounded-full bg-white/80 items-center justify-center text-[#0f233a]">
          <Pill className="w-5 h-5" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm text-slate-700 leading-relaxed">
            Check whether a Jan Aushadhi generic matches your medicine on ingredient, strength and dosage form, and
            compare it with NPPA price references.
          </p>
          <form onSubmit={submit} className="mt-4 flex flex-col sm:flex-row gap-3" role="search">
            <label htmlFor="quick-medicine-query" className="sr-only">
              Medicine name
            </label>
            <input
              id="quick-medicine-query"
              type="text"
              value={query}
              maxLength={MAX_QUERY_CHARS}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="e.g. Paracetamol 650 mg tablet"
              className={fieldInputClass}
              autoComplete="off"
            />
            <button type="submit" className={`${primaryButtonClass} sm:w-36 shrink-0`}>
              <Search className="w-4 h-4" aria-hidden="true" />
              Search
            </button>
          </form>
        </div>
      </div>
    </Card>
  );
}
