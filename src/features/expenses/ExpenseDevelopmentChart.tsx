import { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { apiClient } from '../../api/client';
import type { components } from '../../api/schema';
import { buildDevelopmentSeries } from './developmentChartModel';

type Development = components['schemas']['ExpenseDevelopmentResponse'];
type ObjectType = components['schemas']['ExpenseResponse']['object_type'];

function isObjectType(value: string): value is ObjectType {
  return value === 'property' || value === 'building' || value === 'unit' || value === 'room';
}

export function ExpenseDevelopmentChart({ year, category, target, revision }: Readonly<{
  year: number;
  category: string | null;
  target: string | null;
  revision: unknown;
}>) {
  const [startYear, setStartYear] = useState(year);
  const [endYear, setEndYear] = useState(year);
  const [granularity, setGranularity] = useState<'month' | 'year'>('month');
  const [mode, setMode] = useState<'bar' | 'line'>('bar');
  const [data, setData] = useState<Development[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const host = useRef<HTMLDivElement>(null);
  const chart = useMemo(() => data ? buildDevelopmentSeries(data, granularity, category) : null, [data, granularity, category]);

  useEffect(() => { setStartYear(year); setEndYear(year); }, [year]);
  useEffect(() => {
    if (!Number.isInteger(startYear) || !Number.isInteger(endYear) || startYear < 1900 || endYear > 9998 || startYear > endYear || endYear - startYear > 9) {
      setData(null);
      setError('Bitte einen gültigen Zeitraum von höchstens zehn Jahren wählen.');
      return;
    }
    let active = true;
    setData(null);
    setError(null);
    const [objectType, objectId] = target?.split(':') ?? [];
    const years = Array.from({ length: endYear - startYear + 1 }, (_, index) => startYear + index);
    void Promise.all(years.map(async projectionYear => {
      const query = {
        year: projectionYear,
        ...(objectType && isObjectType(objectType) && Number(objectId) > 0 ? { object_type: objectType, object_id: Number(objectId) } : {}),
      };
      const response = await apiClient.GET('/api/v1/expenses/development', { params: { query } });
      if (!response.data) throw new Error('Kostenentwicklung konnte nicht geladen werden.');
      return response.data;
    })).then(projections => { if (active) setData(projections); })
      .catch(cause => { if (active) setError(cause instanceof Error ? cause.message : String(cause)); });
    return () => { active = false; };
  }, [startYear, endYear, target, revision]);

  useEffect(() => {
    if (!chart || !host.current) return;
    const instance = echarts.init(host.current);
    const series = mode === 'bar' && category === null && chart.categories.length > 0
      ? chart.categories.map(item => ({ name: item.name, type: 'bar' as const, stack: 'Kostenarten', data: item.values, barMaxWidth: 28 }))
      : [{ name: category ?? 'Kosten', type: mode, data: chart.totals, smooth: false, barMaxWidth: 28 }];
    instance.setOption({
      tooltip: { trigger: 'axis' },
      legend: series.length > 1 ? { top: 0 } : undefined,
      grid: { top: series.length > 1 ? 65 : 30, left: 60, right: 20, bottom: 55 },
      xAxis: { type: 'category', data: chart.labels, axisLabel: { rotate: chart.labels.length > 12 ? 45 : 0 } },
      yAxis: { type: 'value', name: 'EUR', min: 0 },
      series,
    });
    const resize = () => instance.resize();
    window.addEventListener('resize', resize);
    return () => { window.removeEventListener('resize', resize); instance.dispose(); };
  }, [chart, mode, category]);

  return <section className="panel"><h3>Kostenentwicklung</h3>
    <div className="inline-form">
      <label>Von Jahr<input type="number" min="1900" max="9998" value={startYear} onChange={event => setStartYear(Number(event.target.value))} /></label>
      <label>Bis Jahr<input type="number" min={startYear} max="9998" value={endYear} onChange={event => setEndYear(Number(event.target.value))} /></label>
      <label>Granularität<select value={granularity} onChange={event => setGranularity(event.target.value as 'month' | 'year')}><option value="month">Monatlich</option><option value="year">Jährlich</option></select></label>
      <label>Diagramm<select value={mode} onChange={event => setMode(event.target.value as 'bar' | 'line')}><option value="bar">Balken</option><option value="line">Linie</option></select></label>
    </div>
    {error && <p role="alert" className="message error">{error}</p>}
    {chart && <>
      <div className="echarts-host" ref={host} role="img" aria-label={`Kostenentwicklung ${startYear} bis ${endYear}`} style={{ minHeight: 280 }} />
      {chart.unavailablePeriods.length > 0 && <p className="hint">Für {chart.unavailablePeriods.length} Zeitraum/Zeiträume liegt kein berechenbarer Betrag vor.</p>}
      {data?.length === 1 && <p>Jahresbetrag: {(() => {
        const amount = category === null ? data[0].total_amount : data[0].categories.find(item => item.expense_category === category)?.amount;
        return amount == null ? 'Nicht berechenbar' : `${amount} €`;
      })()}</p>}
    </>}
  </section>;
}
