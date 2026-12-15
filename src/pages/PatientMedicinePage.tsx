/**
 * /patient/medicines — Medicine Recommendation (MVP).
 *
 * The user types a medicine name, brand or a sentence. The FastAPI backend reads the text (built-in
 * rules first, Groq/Gemini only when the rules cannot finish), then matches it deterministically
 * against the Jan Aushadhi / NPPA data on ingredient, strength, dosage form and release type.
 *
 * Nothing on this page claims clinical equivalence: it reports which formulations match in the source
 * documents and what their reference prices are.
 */
import React, {useCallback, useEffect, useRef, useState} from 'react';
import {Link, useSearchParams} from 'react-router-dom';
import {ArrowLeft, Info, Loader2, Search, ShieldAlert, Sparkles} from 'lucide-react';
import {
  Banner,
  Card,
  CardSkeleton,
  DashboardLayout,
  FadeUp,
  fieldInputClass,
  fieldLabelClass,
  primaryButtonClass,
} from './DashboardLayout';
import MedicineResult, {type Choice} from '../components/medicine/MedicineResult';
import {
  MAX_QUERY_CHARS,
  MedicineApiError,
  recommendMedicine,
  type RecommendResponse,
} from '../lib/medicineApi';

const EXAMPLES = [
  'Paracetamol 650 mg tablet',
  'Amoxicillin 500 mg + Clavulanic Acid 125 mg tablet',
  'Metformin SR 500 mg tablet',
  'Azithromycin 500 mg tablet',
  'Cetirizine 10 mg tablet',
];

export default function PatientMedicinePage() {
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState(params.get('q') ?? '');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<RecommendResponse | null>(null);
  const [inputError, setInputError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const resultsRef = useRef<HTMLDivElement | null>(null);

  const run = useCallback(async (text: string, medicineId: string | null = null) => {
    const trimmed = text.trim();
    if (!trimmed) {
      setInputError('Enter a medicine name to search.');
      return;
    }
    if (trimmed.length > MAX_QUERY_CHARS) {
      setInputError(`Please keep it under ${MAX_QUERY_CHARS} characters.`);
      return;
    }
    setInputError(null);
    setError(null);
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    try {
      const data = await recommendMedicine({query: trimmed, medicineId}, controller.signal);
      if (controller.signal.aborted) return;
      setResponse(data);
      requestAnimationFrame(() => resultsRef.current?.focus());
    } catch (caught) {
      if ((caught as {name?: string})?.name === 'AbortError') return;
      setResponse(null);
      setError(
        caught instanceof MedicineApiError ? caught.message : 'Something went wrong. Please try again.',
      );
    } finally {
      if (abortRef.current === controller) setLoading(false);
    }
  }, []);

  // Deep link from the dashboard card: /patient/medicines?q=paracetamol+650+mg+tablet
  const initial = useRef(params.get('q'));
  useEffect(() => {
    if (initial.current) void run(initial.current);
    return () => abortRef.current?.abort();
  }, [run]);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    setParams(query.trim() ? {q: query.trim()} : {}, {replace: true});
    void run(query);
  };

  const choose = (choice: Choice) => {
    setQuery(choice.query);
    setParams({q: choice.query}, {replace: true});
    void run(choice.query, choice.medicineId);
  };

  return (
    <DashboardLayout
      title="Medicine Recommendation"
      description="Find the Jan Aushadhi generic that matches a medicine on ingredient, strength and dosage form, with NPPA price references."
    >
      <Link
        to="/patient"
        className="inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-[#0f233a] mb-5"
      >
        <ArrowLeft className="w-4 h-4" aria-hidden="true" />
        Back to dashboard
      </Link>

      <FadeUp>
        <Card title="Search a medicine" tone="white">
          <form onSubmit={submit} noValidate>
            <label htmlFor="medicine-query" className={fieldLabelClass}>
              Medicine name, brand, or a sentence
            </label>
            <div className="flex flex-col sm:flex-row gap-3">
              <input
                id="medicine-query"
                type="text"
                value={query}
                maxLength={MAX_QUERY_CHARS}
                onChange={(e) => {
                  setQuery(e.target.value);
                  if (inputError) setInputError(null);
                }}
                placeholder="e.g. Paracetamol 650 mg tablet"
                className={fieldInputClass}
                aria-invalid={inputError ? true : undefined}
                aria-describedby={inputError ? 'medicine-query-error' : 'medicine-query-help'}
                autoComplete="off"
              />
              <button type="submit" disabled={loading} className={`${primaryButtonClass} sm:w-40 shrink-0`}>
                {loading ? (
                  <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Search className="w-4 h-4" aria-hidden="true" />
                )}
                {loading ? 'Searching…' : 'Search'}
              </button>
            </div>
            {inputError ? (
              <p id="medicine-query-error" role="alert" className="mt-1.5 text-xs text-red-600">
                {inputError}
              </p>
            ) : (
              <p id="medicine-query-help" className="mt-1.5 text-xs text-slate-500">
                Include the strength and form for an exact match, for example “Metformin 500 mg tablet”.
              </p>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-2">
              <span className="text-xs text-slate-500">Try:</span>
              {EXAMPLES.map((example) => (
                <button
                  key={example}
                  type="button"
                  disabled={loading}
                  onClick={() => {
                    setQuery(example);
                    setParams({q: example}, {replace: true});
                    void run(example);
                  }}
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-700 hover:bg-white hover:border-slate-300 transition disabled:opacity-60"
                >
                  {example}
                </button>
              ))}
            </div>

            <p className="mt-4 flex items-start gap-1.5 text-xs text-slate-500">
              <Info className="w-3.5 h-3.5 mt-0.5 shrink-0" aria-hidden="true" />
              Text that the built-in rules cannot read may be sent to an AI service (Groq or Gemini) to understand it.
              Do not include your name or other personal details.
            </p>
          </form>
        </Card>
      </FadeUp>

      <div
        ref={resultsRef}
        tabIndex={-1}
        aria-live="polite"
        aria-busy={loading}
        className="mt-8 space-y-10 outline-none"
      >
        {error && <Banner tone="error">{error}</Banner>}

        {loading && (
          <Card title="Looking that up…">
            <CardSkeleton rows={4} />
          </Card>
        )}

        {!loading && response && (
          <>
            {(response.interpretation.notes.length > 0 || response.interpretation.method === 'ai') && (
              <div className="flex items-start gap-2 text-xs text-slate-500">
                <Sparkles className="w-3.5 h-3.5 mt-0.5 shrink-0 text-violet-500" aria-hidden="true" />
                <div>
                  {response.interpretation.method === 'ai' && response.interpretation.provider && (
                    <p>
                      Text read by AI ({response.interpretation.provider}). Every name, number and form was re-checked
                      against your text and the medicine database.
                    </p>
                  )}
                  {response.interpretation.notes
                    .filter((n) => !n.startsWith('Read with AI'))
                    .map((n) => (
                      <p key={n}>{n}</p>
                    ))}
                </div>
              </div>
            )}

            {response.results.map((result, index) => (
              <React.Fragment key={`${result.input_text}-${index}`}>
                <FadeUp delay={index * 0.05}>
                  <MedicineResult result={result} onChoose={choose} busy={loading} />
                </FadeUp>
              </React.Fragment>
            ))}

            <section
              aria-label="About this data"
              className="rounded-3xl border border-slate-200 bg-white p-5 text-xs text-slate-600 leading-relaxed"
            >
              <p className="flex items-start gap-2 font-medium text-slate-700">
                <ShieldAlert className="w-4 h-4 mt-0.5 shrink-0 text-amber-600" aria-hidden="true" />
                {response.disclaimer}
              </p>
              <ul className="mt-3 list-disc pl-5 space-y-1">
                {response.data_notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
              {response.dataset_version && (
                <p className="mt-3 text-slate-400">Data version {response.dataset_version}</p>
              )}
            </section>
          </>
        )}
      </div>
    </DashboardLayout>
  );
}
