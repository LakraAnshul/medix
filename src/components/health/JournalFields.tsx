import React, {useState} from 'react';
import {localDateTime, localMeasurementTimes} from '../../lib/observationTime';
import {fieldInputClass, fieldLabelClass} from '../../pages/DashboardLayout';

export function JournalField({label, children}: {label: string; children: React.ReactNode}) {
  return (
    <label className="block min-w-0">
      <span className={fieldLabelClass}>{label}</span>
      {children}
    </label>
  );
}

export function formatJournalTime(timestamp: string, timeZone: string) {
  const instant = new Date(timestamp);
  try {
    return new Intl.DateTimeFormat(undefined, {timeZone, dateStyle: 'medium', timeStyle: 'short'}).format(instant);
  } catch {
    // Browser and database time-zone catalogs may differ.
    return instant.toISOString();
  }
}

export function useJournalTime(original?: {timestamp: string; timeZone: string}) {
  const [wallTime, setWallTime] = useState(() => localDateTime(original ? new Date(original.timestamp) : new Date()));
  const [selectedTime, setSelectedTime] = useState('');
  const [edited, setEdited] = useState(false);
  const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const choices = localMeasurementTimes(wallTime);
  const savedTime = edited ? undefined : original?.timestamp;
  const originalMinute = savedTime
    ? choices.find(choice => choice.getTime() === Math.floor(Date.parse(savedTime) / 60_000) * 60_000)
    : undefined;

  return {
    timestamp: savedTime ?? (choices.length === 1 ? choices[0].toISOString() : selectedTime),
    timeZone: !edited && original ? original.timeZone : browserZone,
    browserZone,
    wallTime,
    choices,
    selectedTime: selectedTime || originalMinute?.toISOString() || '',
    changeWallTime(value: string) {
      setWallTime(value);
      setSelectedTime('');
      setEdited(true);
    },
    chooseOffset(value: string) {
      setSelectedTime(value);
      setEdited(true);
    },
  };
}

export function JournalTimeField({label, time}: {label: string; time: ReturnType<typeof useJournalTime>}) {
  return (
    <>
      <JournalField label={`${label} (${time.browserZone})`}>
        <input type="datetime-local" value={time.wallTime} required className={fieldInputClass}
          onChange={event => time.changeWallTime(event.target.value)} />
      </JournalField>
      {time.choices.length > 1 && (
        <JournalField label="Your clock repeated this time. Which one applies?">
          <select className={fieldInputClass} required value={time.selectedTime}
            onChange={event => time.chooseOffset(event.target.value)}>
            <option value="">Choose the time offset</option>
            {time.choices.map(choice => (
              <option key={choice.toISOString()} value={choice.toISOString()}>
                {new Intl.DateTimeFormat(undefined, {hour: 'numeric', minute: 'numeric', timeZoneName: 'longOffset'}).format(choice)}
              </option>
            ))}
          </select>
        </JournalField>
      )}
    </>
  );
}
