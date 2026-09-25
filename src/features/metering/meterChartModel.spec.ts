import { describe, expect, it } from 'vitest';
import type { components } from '../../api/schema';
import { buildMeterChartPoints, buildMeterConsumptionBars, buildMeterDisplaySeries, interpolateMeterReading, interpolateMeterReadingQuadratic, nextMeterRange } from './meterChartModel';

type Reading = components['schemas']['ReadingResponse'];
const reading = (id: number, date: string, value: string): Reading => ({ id, meter_id: 2, reading_date: date, reading_value: value });

describe('display interpolation for meter charts', () => {
  const readings = [reading(2, '2024-03-01', '29'), reading(1, '2024-02-01', '0')];

  it('uses elapsed days across a leap February and marks recorded points', () => {
    expect(interpolateMeterReading(readings, '2024-02-15')).toEqual({ date: '2024-02-15', value: 14, source: 'interpolated' });
    expect(interpolateMeterReading(readings, '2024-03-01')).toEqual({ date: '2024-03-01', value: 29, source: 'recorded' });
  });

  it('does not extrapolate outside recorded readings', () => {
    expect(interpolateMeterReading(readings, '2024-01-01')).toBeNull();
    expect(interpolateMeterReading(readings, '2024-04-01')).toBeNull();
  });

  it('adds monthly display points only between actual readings', () => {
    const points = buildMeterChartPoints([reading(1, '2024-01-15', '0'), reading(2, '2024-03-15', '60')]);
    expect(points).toEqual([
      { date: '2024-01-15', value: 0, source: 'recorded' },
      { date: '2024-02-01', value: 17, source: 'interpolated' },
      { date: '2024-03-01', value: 46, source: 'interpolated' },
      { date: '2024-03-15', value: 60, source: 'recorded' },
    ]);
  });

  it('sorts actual and monthly chart points without changing readings', () => {
    expect(buildMeterChartPoints([reading(3, '2024-04-01', '60'), ...readings])).toEqual([
      { date: '2024-02-01', value: 0, source: 'recorded' },
      { date: '2024-03-01', value: 29, source: 'recorded' },
      { date: '2024-04-01', value: 60, source: 'recorded' },
    ]);
    expect(readings[0].reading_date).toBe('2024-03-01');
  });

  it('samples only the chosen date range and uses fewer points in year view', () => {
    const history = [
      reading(1, '2023-01-01', '0'),
      reading(2, '2024-01-01', '100'),
      reading(3, '2025-01-01', '250'),
    ];
    const interval = { start: '2023-07-01', end: '2024-07-01' } as const;
    const annual = buildMeterDisplaySeries(history, { ...interval, granularity: 'year', interpolation: 'linear' });
    const monthly = buildMeterDisplaySeries(history, { ...interval, granularity: 'month', interpolation: 'linear' });

    expect(annual.map(point => point.date)).toEqual(['2023-07-01', '2024-01-01', '2024-07-01']);
    expect(annual[1].source).toBe('recorded');
    expect(monthly.length).toBeGreaterThan(annual.length);
    expect(monthly.every(point => point.date >= interval.start && point.date <= interval.end)).toBe(true);
  });

  it('offers a bounded quadratic display estimate distinct from the linear estimate', () => {
    const history = [
      reading(1, '2023-01-01', '0'),
      reading(2, '2024-01-01', '100'),
      reading(3, '2025-01-01', '250'),
    ];
    const linear = interpolateMeterReading(history, '2023-07-01');
    const quadratic = interpolateMeterReadingQuadratic(history, '2023-07-01');
    expect(quadratic?.source).toBe('interpolated');
    expect(quadratic?.value).not.toBe(linear?.value);
    expect(quadratic?.value).toBeGreaterThanOrEqual(0);
    expect(quadratic?.value).toBeLessThanOrEqual(100);
  });

  it('shows period consumption in bars instead of cumulative meter stands', () => {
    const history = [
      reading(1, '2024-01-01', '1000'),
      reading(2, '2024-02-01', '1030'),
      reading(3, '2024-03-01', '1100'),
      reading(4, '2025-01-01', '1400'),
    ];
    const monthly = buildMeterConsumptionBars(history, {
      start: '2024-01-01', end: '2024-03-01', granularity: 'month', interpolation: 'linear',
    });
    const yearly = buildMeterConsumptionBars(history, {
      start: '2024-01-01', end: '2025-01-01', granularity: 'year', interpolation: 'linear',
    });

    expect(monthly.map(bar => [bar.label, bar.value])).toEqual([['2024-01', 30], ['2024-02', 70]]);
    expect(yearly.map(bar => [bar.label, bar.value])).toEqual([['2024', 400]]);
  });

  it('samples only selected year boundaries for the main cumulative series', () => {
    const history = [
      reading(1, '2024-01-01', '1000'),
      reading(2, '2024-02-01', '1030'),
      reading(3, '2024-03-01', '1100'),
      reading(4, '2025-01-01', '1400'),
    ];
    const annual = buildMeterDisplaySeries(history, {
      start: '2024-01-01', end: '2025-01-01', granularity: 'year', interpolation: 'linear',
    });

    expect(annual.map(point => point.date)).toEqual(['2024-01-01', '2025-01-01']);
  });

  it('extends the default range after a new reading but preserves a custom range', () => {
    const oldRange = { start: '2023-06-01', end: '2024-06-01' };
    const history = [reading(1, '2024-06-01', '100'), reading(2, '2024-07-01', '120')];

    expect(nextMeterRange(history, oldRange, false)).toEqual({ start: '2023-07-01', end: '2024-07-01' });
    expect(nextMeterRange(history, oldRange, true)).toEqual(oldRange);
  });

});
