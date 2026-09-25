import { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import type { components } from '../../api/schema';
import { buildMeterConsumptionBars, buildMeterDisplaySeries, nextMeterRange } from './meterChartModel';

type Reading = components['schemas']['ReadingResponse'];

export function MeterChart({ readings, unit }: Readonly<{ readings: readonly Reading[]; unit: string }>) {
  const host = useRef<HTMLDivElement>(null);
  const [range, setRange] = useState(() => nextMeterRange(readings, { start: '', end: '' }, false));
  const [rangeCustomized, setRangeCustomized] = useState(false);
  const [granularity, setGranularity] = useState<'month' | 'year'>('month');
  const [mode, setMode] = useState<'line' | 'bar'>('line');
  const [interpolation, setInterpolation] = useState<'linear' | 'quadratic'>('linear');

  useEffect(() => {
    setRange(current => nextMeterRange(readings, current, rangeCustomized));
  }, [readings, rangeCustomized]);

  const options = useMemo(() => ({
    start: range.start, end: range.end, granularity, interpolation,
  }), [range, granularity, interpolation]);
  const points = useMemo(() => buildMeterDisplaySeries(readings, options), [readings, options]);
  const bars = useMemo(() => buildMeterConsumptionBars(readings, options), [readings, options]);
  const recorded = useMemo(() => readings
    .filter(item => item.reading_date >= range.start && item.reading_date <= range.end && Number.isFinite(Number(item.reading_value)))
    .map(item => [item.reading_date, Number(item.reading_value)] as const), [readings, range]);
  const hasSeries = mode === 'bar' ? bars.length > 0 : points.length > 0 || recorded.length > 0;

  useEffect(() => {
    if (!host.current || !hasSeries) return;
    const chart = echarts.init(host.current);
    if (mode === 'bar') {
      chart.setOption({
        tooltip: { trigger: 'axis' },
        xAxis: { type: 'category', data: bars.map(bar => bar.label) },
        yAxis: { type: 'value', name: 'Verbrauch (' + unit + ')', min: 0 },
        series: [{
          name: 'Verbrauch', type: 'bar', barMaxWidth: 28,
          data: bars.map(bar => ({ value: bar.value, itemStyle: { opacity: bar.source === 'recorded' ? 1 : 0.65 } })),
        }],
      });
    } else {
      chart.setOption({
        tooltip: { trigger: 'axis' },
        xAxis: { type: 'time', min: range.start, max: range.end },
        yAxis: { type: 'value', name: 'Zählerstand (' + unit + ')', scale: true },
        series: [
          { name: 'Zählerstand', type: 'line', data: points.map(point => [point.date, point.value]), smooth: false },
          { name: 'Erfasster Messpunkt', type: 'scatter', symbolSize: 10, data: recorded },
          { name: 'Interpolierter Punkt', type: 'scatter', symbol: 'emptyCircle', symbolSize: 9, data: points.filter(point => point.source === 'interpolated').map(point => [point.date, point.value]) },
        ],
      });
    }
    const resize = () => chart.resize();
    window.addEventListener('resize', resize);
    return () => { window.removeEventListener('resize', resize); chart.dispose(); };
  }, [hasSeries, mode, bars, points, recorded, range, unit]);

  if (readings.length === 0) return <p className="hint">Noch keine Messwerte für dieses Diagramm.</p>;
  return <div className="chart-card">
    <div className="inline-form">
      <label>Von-Datum<input type="date" value={range.start} max={range.end || undefined} onChange={event => { setRangeCustomized(true); setRange(current => ({ ...current, start: event.target.value })); }} /></label>
      <label>Bis-Datum<input type="date" value={range.end} min={range.start || undefined} onChange={event => { setRangeCustomized(true); setRange(current => ({ ...current, end: event.target.value })); }} /></label>
      <label>Ansicht<select value={granularity} onChange={event => setGranularity(event.target.value as 'month' | 'year')}><option value="month">Monat</option><option value="year">Jahr</option></select></label>
      <label>Darstellung<select value={mode} onChange={event => setMode(event.target.value as 'line' | 'bar')}><option value="line">Kumuliert</option><option value="bar">Säulen</option></select></label>
      <label>Interpolation<select value={interpolation} onChange={event => setInterpolation(event.target.value as 'linear' | 'quadratic')}><option value="linear">Linear</option><option value="quadratic">Quadratisch</option></select></label>
    </div>
    {range.start > range.end && <p role="alert" className="message error">Das Von-Datum muss vor dem Bis-Datum liegen.</p>}
    {hasSeries
      ? <div className="echarts-host" ref={host} role="img" aria-label={(mode === 'bar' ? 'Verbrauch' : 'Zählerstände') + ' in ' + unit} style={{ minHeight: 280 }} />
      : <p className="hint">{mode === 'bar' ? 'Für Verbrauchssäulen sind mindestens zwei Messwerte im Zeitraum nötig.' : 'Im gewählten Zeitraum liegen keine darstellbaren Zählerstände.'}</p>}
    <p className="hint">Zwischenpunkte dienen nur der Anzeige. Der abrechnungsrelevante Verbrauch kommt vom Server.</p>
  </div>;
}
