import React, {useEffect, useRef, useState} from 'react';
import {ArrowUpRight, X} from 'lucide-react';
import type {PatientDashboardDemoDay} from '../../lib/database.types';
import {localDayStart} from '../../lib/healthTrends';
import {supabase} from '../../lib/supabase';
import DemoVisitReport from './DemoVisitReport';
import {primaryButtonClass} from '../../pages/DashboardLayout';

export default function PatientDashboardPreview({patientId}: {patientId: string}) {
  const [days, setDays] = useState<PatientDashboardDemoDay[]>([]);
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const request = new AbortController();
    async function load() {
      const {data, error} = await supabase.from('patient_dashboard_demo_days').select('*').eq('patient_id', patientId)
        .order('demo_date', {ascending: false}).limit(30).abortSignal(request.signal);
      if (!error && data && !request.signal.aborted) setDays(data);
    }
    void load().catch(() => {});
    return () => request.abort();
  }, [patientId]);
  const last = days[0];
  if (!last || last.patient_id !== patientId) return null;

  return (
    <section aria-labelledby="dashboard-demo-heading" className="mb-6 rounded-3xl border border-[#cfe0e8] bg-[#ebf6fb] p-4 sm:p-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="dashboard-demo-heading" className="font-serif-display text-2xl text-[#0f233a]">30-day health report</h2>
          <p className="mt-1 text-sm text-slate-700">Synthetic demo · Latest sample {localDayStart(last.demo_date).toLocaleDateString(undefined, {dateStyle: 'medium'})}</p>
        </div>
        <button type="button" className={primaryButtonClass} aria-haspopup="dialog" onClick={() => {
          dialog.current?.showModal();
          setOpen(true);
        }}>Open full report <ArrowUpRight aria-hidden="true" className="h-4 w-4" /></button>
      </header>
      <dl className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
        {[
          ['Blood pressure', `${last.systolic} / ${last.diastolic} mmHg`],
          ['Fasting glucose', `${last.fasting_glucose} mg/dL`],
          ['120 min after a meal', `${last.post_meal_glucose} mg/dL`],
        ].map(([label, value]) => (
          <div key={label} className="rounded-2xl bg-white p-3">
            <dt className="text-sm text-slate-600">{label}</dt>
            <dd className="font-semibold tabular-nums text-[#0f233a]">{value}</dd>
          </div>
        ))}
      </dl>
      <dialog ref={dialog} aria-labelledby="full-demo-report" onClose={() => setOpen(false)}
        className="m-auto max-h-[92dvh] w-[calc(100%-1rem)] max-w-5xl overflow-y-auto overscroll-contain rounded-3xl bg-[#f5fafc] p-0 text-[#0f233a] backdrop:bg-[#0f233a]/60 sm:w-[calc(100%-3rem)]">
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 border-b border-[#cfe0e8] bg-[#f5fafc] px-4 py-4 sm:px-6">
          <div>
            <h2 id="full-demo-report" className="font-serif-display text-2xl">30-day health report</h2>
            <p className="text-sm text-slate-700">Synthetic demo · Trends, daily summary and AI discussion guide</p>
          </div>
          <button type="button" aria-label="Close report" autoFocus onClick={() => dialog.current?.close()}
            className="rounded-full border border-slate-300 bg-white p-2 hover:bg-slate-100"><X aria-hidden="true" className="h-5 w-5" /></button>
        </div>
        {open && <DemoVisitReport days={days} />}
      </dialog>
    </section>
  );
}
