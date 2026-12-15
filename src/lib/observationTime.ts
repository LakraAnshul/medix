function twoDigits(value: number) {
  return String(value).padStart(2, '0');
}

export function localDateTime(date: Date) {
  return `${String(date.getFullYear()).padStart(4, '0')}-${twoDigits(date.getMonth() + 1)}-${twoDigits(date.getDate())}` +
    `T${twoDigits(date.getHours())}:${twoDigits(date.getMinutes())}`;
}

export function localMeasurementTimes(value: string): Date[] {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return [];
  const wallClock = Date.parse(`${value}Z`);
  if (!Number.isFinite(wallClock)) return [];

  // Local clocks may skip a time or repeat it. Check both offsets around a
  // transition and round-trip each candidate through the browser's time zone.
  const day = 86_400_000;
  const offsets = new Set([-day, 0, day].map(delta => new Date(wallClock + delta).getTimezoneOffset()));
  return [...offsets]
    .map(offset => new Date(wallClock + offset * 60_000))
    .filter(date => localDateTime(date) === value)
    .sort((first, second) => first.getTime() - second.getTime());
}
