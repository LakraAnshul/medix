import React, {useState} from 'react';
import {createPortal} from 'react-dom';
import {Printer} from 'lucide-react';
import type {PatientDashboardDemoDay} from '../../lib/database.types';
import {compareDemoWeeks, comparisonDays, minimumMeasuredDays} from '../../lib/demoEvidence';
import {secondaryButtonClass} from '../../pages/DashboardLayout';
import DemoClinicalDiscussion, {defaultDiscussionTopics, discussionTopics, type DiscussionTopic} from './DemoClinicalDiscussion';
import DemoWeeklyEvidence, {comparisonWindow, DemoComparisonTable} from './DemoWeeklyEvidence';
import HealthTrends from './HealthTrends';

const VIEWS = ['Weekly evidence', 'Daily readings', 'AI discussion'] as const;

export default function DemoVisitReport({days}: {days: PatientDashboardDemoDay[]}) {
  const [view, setView] = useState<typeof VIEWS[number]>('Weekly evidence');
  const [endDay, setEndDay] = useState(days[0].demo_date);
  const [discussion, setDiscussion] = useState<{topics: DiscussionTopic[]; method: string}>({
    topics: defaultDiscussionTopics, method: 'Standard discussion guide',
  });
  const [included, setIncluded] = useState(defaultDiscussionTopics);
  const comparison = compareDemoWeeks(days, endDay);
  const briefTopics = discussion.topics.filter(topic => included.includes(topic));

  return (
    <div className="space-y-4 px-3 py-4 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav className="flex flex-wrap gap-1 rounded-xl bg-[#e4eff2] p-1" aria-label="Report views">
          {VIEWS.map(label => <button type="button" key={label} aria-pressed={view === label} onClick={() => setView(label)}
            className={`rounded-lg px-2.5 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-[#0f233a] ${view === label ? 'bg-[#0f233a] text-white' : 'text-[#305671] hover:bg-white'}`}>
            {label}
          </button>)}
        </nav>
        <button type="button" className={secondaryButtonClass} onClick={() => window.print()}>
          <Printer aria-hidden="true" className="h-4 w-4" /> Print or save visit brief
        </button>
      </div>
      <div hidden={view !== 'Weekly evidence'}><DemoWeeklyEvidence days={days} endDay={endDay} onEndDay={setEndDay} /></div>
      <div hidden={view !== 'Daily readings'}><HealthTrends refresh={0} demo={days} /></div>
      <div hidden={view !== 'AI discussion'}>
        <DemoClinicalDiscussion days={days} topics={discussion.topics} onTopics={(topics, method) => setDiscussion({topics, method})}
          included={included} onInclude={(topic, include) => setIncluded(previous => include ? [...previous, topic] : previous.filter(item => item !== topic))} />
      </div>
      {createPortal(
        <article className="medix-visit-brief" aria-label="Printable visit brief">
          <header className="mb-5 border-b-2 border-[#0f233a] pb-3">
            <p className="text-sm font-semibold text-[#305671]">MedPulse · Synthetic faculty demo</p>
            <h1 className="font-serif-display text-3xl text-[#0f233a]">Clinician visit brief</h1>
            <p className="mt-1 text-sm">Weekly comparison and questions for a visit</p>
          </header>
          <section className="mb-4">
            <h2 className="mb-2 text-lg font-semibold">Reading evidence</h2>
            <p className="mb-2 text-sm">Prior week {comparisonWindow(comparison.earlier.from, comparison.earlier.to)} · {comparison.earlier.measured}/{comparisonDays} days<br />
              Recent week {comparisonWindow(comparison.recent.from, comparison.recent.to)} · {comparison.recent.measured}/{comparisonDays} days</p>
            <DemoComparisonTable comparison={comparison} />
            <p className="mt-2 text-xs">Original synthetic demo rows. Values are daily averages by series. Change requires at least {minimumMeasuredDays} measured days in each window.</p>
          </section>
          <section>
            <h2 className="text-lg font-semibold">Questions to take to a visit</h2>
            <p className="mb-2 text-xs text-slate-700">{discussion.method}</p>
            {briefTopics.length ? <ol className="list-decimal space-y-1.5 pl-5 text-sm">
              {briefTopics.map(topic => <li key={topic}><strong>{discussionTopics[topic][0]}.</strong> {discussionTopics[topic][1]}</li>)}
            </ol> : <p className="text-sm">No discussion topics selected.</p>}
          </section>
          <footer className="mt-4 border-t border-[#cfe0e8] pt-2 text-xs">Synthetic sample for demonstration. Clinical decisions require an individual review.</footer>
        </article>, document.body,
      )}
    </div>
  );
}
