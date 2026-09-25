import type { components } from '../../api/schema';

type Reading = components['schemas']['ReadingResponse'];
export type MeterChartPoint = Readonly<{ date: string; value: number; source: 'recorded' | 'interpolated' }>;

/** Display-only interpolation; billing always uses the server consumption endpoint. */
export function interpolateMeterReading(readings: readonly Reading[], date: string): MeterChartPoint | null {
  const sorted = readings.filter(item => Number.isFinite(Number(item.reading_value)))
    .slice().sort((left, right) => left.reading_date.localeCompare(right.reading_date));
  const exact = sorted.find(item => item.reading_date === date);
  if (exact) return { date, value: Number(exact.reading_value), source: 'recorded' };
  const before = sorted.filter(item => item.reading_date < date).at(-1);
  const after = sorted.find(item => item.reading_date > date);
  if (!before || !after) return null;
  const start = Date.parse(`${before.reading_date}T00:00:00Z`);
  const end = Date.parse(`${after.reading_date}T00:00:00Z`);
  const sample = Date.parse(`${date}T00:00:00Z`);
  if (!Number.isFinite(start) || !Number.isFinite(end) || !Number.isFinite(sample) || end <= start) return null;
  return { date, value: Number(before.reading_value) + (Number(after.reading_value) - Number(before.reading_value)) * (sample - start) / (end - start), source: 'interpolated' };
}

export function buildMeterChartPoints(readings: readonly Reading[]): MeterChartPoint[] {
  const actual = readings.filter(item => Number.isFinite(Number(item.reading_value)))
    .map(item => ({ date: item.reading_date, value: Number(item.reading_value), source: 'recorded' as const }));
  if (actual.length < 2) return actual.sort((a, b) => a.date.localeCompare(b.date));
  const sorted = actual.slice().sort((a, b) => a.date.localeCompare(b.date));
  const first = sorted[0].date;
  const last = sorted[sorted.length - 1].date;
  const year = Number(first.slice(0, 4));
  const month = Number(first.slice(5, 7));
  const interpolated: MeterChartPoint[] = [];
  for (let index = year * 12 + month; index <= Number(last.slice(0, 4)) * 12 + Number(last.slice(5, 7)); index++) {
    const monthYear = Math.floor((index - 1) / 12);
    const monthNumber = ((index - 1) % 12) + 1;
    const date = `${monthYear}-${String(monthNumber).padStart(2, '0')}-01`;
    if (date > first && date < last && !sorted.some(item => item.date === date)) {
      const point = interpolateMeterReading(readings, date);
      if (point) interpolated.push(point);
    }
  }
  return [...sorted, ...interpolated].sort((a, b) => a.date.localeCompare(b.date));
}

export type MeterChartOptions = Readonly<{
  start: string;
  end: string;
  granularity: 'month' | 'year';
  interpolation: 'linear' | 'quadratic';
}>;

export type MeterRange = Readonly<{ start: string; end: string }>;
export type MeterConsumptionBar = Readonly<{
  label: string;
  periodStart: string;
  periodEnd: string;
  value: number;
  source: 'recorded' | 'interpolated';
}>;

export function nextMeterRange(readings: readonly Reading[], current: MeterRange, customized: boolean): MeterRange {
  if (customized) return current;
  const latest = readings.map(item => item.reading_date).sort().at(-1);
  if (!latest) return { start: '', end: '' };
  const start = new Date(`${latest}T00:00:00Z`);
  start.setUTCFullYear(start.getUTCFullYear() - 1);
  return { start: start.toISOString().slice(0, 10), end: latest };
}

/** Three-point display interpolation, falling back to linear at the boundaries. */
export function interpolateMeterReadingQuadratic(readings: readonly Reading[], date: string): MeterChartPoint | null {
  const sorted = readings.filter(item => Number.isFinite(Number(item.reading_value)))
    .slice().sort((left, right) => left.reading_date.localeCompare(right.reading_date));
  const exact = sorted.find(item => item.reading_date === date);
  if (exact) return { date, value: Number(exact.reading_value), source: 'recorded' };
  const afterIndex = sorted.findIndex(item => item.reading_date > date);
  if (afterIndex < 1) return null;
  const before = sorted[afterIndex - 1];
  const after = sorted[afterIndex];
  const third = sorted[afterIndex - 2] ?? sorted[afterIndex + 1];
  if (!third) return interpolateMeterReading(readings, date);
  const selected = [before, after, third].sort((left, right) => left.reading_date.localeCompare(right.reading_date));
  const origin = Date.parse(`${selected[0].reading_date}T00:00:00Z`);
  const x = (Date.parse(`${date}T00:00:00Z`) - origin) / 86_400_000;
  const xs = selected.map(item => (Date.parse(`${item.reading_date}T00:00:00Z`) - origin) / 86_400_000);
  if (!Number.isFinite(x) || xs.some(value => !Number.isFinite(value)) || new Set(xs).size !== 3) {
    return interpolateMeterReading(readings, date);
  }
  const estimate = selected.reduce((sum, item, index) => {
    const other = [0, 1, 2].filter(value => value !== index);
    const factor = other.reduce((product, value) => product * (x - xs[value]) / (xs[index] - xs[value]), 1);
    return sum + Number(item.reading_value) * factor;
  }, 0);
  const low = Math.min(Number(before.reading_value), Number(after.reading_value));
  const high = Math.max(Number(before.reading_value), Number(after.reading_value));
  return { date, value: Math.max(low, Math.min(high, estimate)), source: 'interpolated' };
}

function availableRange(readings: readonly Reading[], options: MeterChartOptions): MeterRange | null {
  const { start, end } = options;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(start) || !/^\d{4}-\d{2}-\d{2}$/.test(end) || start > end) return null;
  const valid = readings.filter(item => Number.isFinite(Number(item.reading_value)))
    .map(item => item.reading_date).sort();
  if (valid.length === 0) return null;
  const clippedStart = start > valid[0] ? start : valid[0];
  const clippedEnd = end < valid[valid.length - 1] ? end : valid[valid.length - 1];
  return clippedStart <= clippedEnd ? { start: clippedStart, end: clippedEnd } : null;
}

function sampleDates(range: MeterRange, granularity: MeterChartOptions['granularity']): string[] {
  const dates = new Set<string>([range.start, range.end]);
  const firstYear = Number(range.start.slice(0, 4));
  const lastYear = Number(range.end.slice(0, 4));
  if (granularity === 'year') {
    for (let year = firstYear; year <= lastYear; year++) dates.add(`${year}-01-01`);
  } else {
    for (let index = firstYear * 12 + Number(range.start.slice(5, 7)); index <= lastYear * 12 + Number(range.end.slice(5, 7)); index++) {
      const year = Math.floor((index - 1) / 12);
      const month = ((index - 1) % 12) + 1;
      dates.add(`${year}-${String(month).padStart(2, '0')}-01`);
    }
  }
  return [...dates].filter(date => date >= range.start && date <= range.end).sort();
}

/** Samples cumulative stands at the selected period boundaries; raw readings are drawn separately. */
export function buildMeterDisplaySeries(readings: readonly Reading[], options: MeterChartOptions): MeterChartPoint[] {
  const range = availableRange(readings, options);
  if (!range) return [];
  const sample = options.interpolation === 'quadratic' ? interpolateMeterReadingQuadratic : interpolateMeterReading;
  return sampleDates(range, options.granularity)
    .map(date => sample(readings, date)).filter((point): point is MeterChartPoint => point !== null);
}

/** Display-only period consumption; billing uses the server consumption endpoint. */
export function buildMeterConsumptionBars(readings: readonly Reading[], options: MeterChartOptions): MeterConsumptionBar[] {
  const points = buildMeterDisplaySeries(readings, options);
  return points.slice(1).map((point, index) => {
    const previous = points[index];
    return {
      label: previous.date.slice(0, options.granularity === 'year' ? 4 : 7),
      periodStart: previous.date,
      periodEnd: point.date,
      value: point.value - previous.value,
      source: previous.source === 'recorded' && point.source === 'recorded' ? 'recorded' : 'interpolated',
    };
  });
}
