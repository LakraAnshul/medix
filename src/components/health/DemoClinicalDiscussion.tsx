import React, {useEffect, useRef, useState} from 'react';
import {Link} from 'react-router-dom';
import type {PatientDashboardDemoDay} from '../../lib/database.types';
import {supabase} from '../../lib/supabase';
import {primaryButtonClass} from '../../pages/DashboardLayout';

export const discussionTopics = {
  glucose_pattern: ['Post-meal glucose', 'Ask your clinician how to interpret repeated two-hour readings against your personal goal, and what to do if they keep rising. A single reading cannot establish severity.'],
  doctor_visit: ['Talk with a clinician', 'Bring your readings, meal timing, symptoms and dose log to a clinician if you repeatedly see readings outside the goals you agreed on or have new symptoms.'],
  checkup_tests: ['Checkups and tests', 'Ask whether an HbA1c test or routine diabetes review is due, given your last results and care plan.'],
  medication_review: ['Medication review', 'Ask how your clinician evaluates whether treatment is meeting your goals. Readings and logged doses alone cannot show that a medication caused a change. Check with your prescriber before changing doses.'],
} as const;

export type DiscussionTopic = keyof typeof discussionTopics;
export const defaultDiscussionTopics = Object.keys(discussionTopics) as DiscussionTopic[];

export default function DemoClinicalDiscussion({days, topics, onTopics, included, onInclude}: {
  days: PatientDashboardDemoDay[];
  topics: DiscussionTopic[];
  onTopics: (topics: DiscussionTopic[], method: string) => void;
  included: DiscussionTopic[];
  onInclude: (topic: DiscussionTopic, include: boolean) => void;
}) {
  const [status, setStatus] = useState('Standard discussion guide');
  const [loading, setLoading] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);

  async function prioritize() {
    if (pending.current) return;
    const request = new AbortController();
    pending.current = request;
    setLoading(true);
    setStatus('Prioritizing discussion topics…');
    try {
      const {data} = await supabase.auth.getSession();
      const token = data.session?.access_token;
      if (!token) throw new Error('Session unavailable');
      const result = await fetch('/api/health/demo-discussion', {
        method: 'POST', headers: {Authorization: `Bearer ${token}`}, signal: request.signal,
      });
      if (!result.ok) throw new Error('Discussion service unavailable');
      const response = await result.json();
      if (request.signal.aborted) return;
      if (response.mode === 'ai' && Array.isArray(response.topics) && response.topics.length === defaultDiscussionTopics.length
        && defaultDiscussionTopics.every(topic => response.topics.includes(topic))) {
        const method = `AI-prioritized discussion guide${response.provider === 'groq' ? ' · Groq' : response.provider === 'gemini' ? ' · Gemini' : ''}`;
        onTopics(response.topics, method);
        setStatus(method);
      } else {
        onTopics(defaultDiscussionTopics, 'Standard discussion guide');
        setStatus('AI is unavailable. The standard guide is shown below.');
      }
    } catch {
      if (!request.signal.aborted) {
        onTopics(defaultDiscussionTopics, 'Standard discussion guide');
        setStatus('AI is unavailable. The standard guide is shown below.');
      }
    } finally {
      pending.current = null;
      if (!request.signal.aborted) setLoading(false);
    }
  }

  return (
    <section aria-labelledby="demo-discussion" className="rounded-3xl border border-[#cfe0e8] bg-[#ebf6fb] p-4 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 id="demo-discussion" className="font-serif-display text-xl text-[#0f233a]">AI discussion guide</h3>
          <p className="mt-1 text-sm text-slate-700" role="status">{status}</p>
        </div>
        <button type="button" disabled={loading} onClick={() => void prioritize()} className={primaryButtonClass}>
          {loading ? 'Prioritizing…' : 'Prioritize with AI'}
        </button>
      </div>
      <p className="mt-4 text-sm text-slate-700">In this sample, the latest two-hour glucose is <strong>{days[0].post_meal_glucose} mg/dL</strong>. The highest in the sample is <strong>{Math.max(...days.map(day => day.post_meal_glucose))} mg/dL</strong>. AI orders the questions using synthetic summaries. A clinician can assess urgency and treatment.</p>
      <ol className="mt-4 grid gap-2 sm:grid-cols-2">
        {topics.map(topic => <li key={topic} className="rounded-xl bg-white p-3 text-sm">
          <h4 className="font-semibold text-[#0f233a]">{discussionTopics[topic][0]}</h4>
          <p className="mt-1 text-slate-700">{discussionTopics[topic][1]}</p>
          <label className="mt-3 flex items-center gap-2 text-xs font-medium text-[#305671]">
            <input type="checkbox" checked={included.includes(topic)} onChange={event => onInclude(topic, event.target.checked)}
              aria-label={`Include ${discussionTopics[topic][0]} in visit brief`} />
            Include in visit brief
          </label>
        </li>)}
      </ol>
      <p className="mt-4 text-sm text-slate-800"><strong>For real symptoms:</strong> If high glucose occurs with trouble breathing, fruity-smelling breath, or vomiting that prevents you from keeping fluids down, seek emergency care promptly. <a className="underline" href="https://www.cdc.gov/diabetes/about/diabetic-ketoacidosis.html" target="_blank" rel="noreferrer">CDC guidance</a></p>
      <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-sm font-medium text-[#305671]">
        <Link className="underline" to="/doctors">Find a doctor</Link>
        <a className="underline" href="https://diabetesjournals.org/care/article/49/Supplement_1/S132/163927/6-Glycemic-Goals-Hypoglycemia-and-Hyperglycemic" target="_blank" rel="noreferrer">ADA guidance on glucose goals and HbA1c</a>
      </div>
    </section>
  );
}
