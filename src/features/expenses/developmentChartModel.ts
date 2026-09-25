import type { components } from '../../api/schema';

type Development = components['schemas']['ExpenseDevelopmentResponse'];
export type DevelopmentChart = Readonly<{
  labels: string[];
  values: Array<number | null>;
  unavailableMonths: number[];
  category: string | null;
}>;
export type DevelopmentSeries = Readonly<{
  labels: string[];
  totals: Array<number | null>;
  categories: ReadonlyArray<Readonly<{ name: string; values: Array<number | null> }>>;
  unavailablePeriods: number[];
}>;

const monthLabels = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez'];

/** Converts server-priced periods to chart coordinates; it never prices expenses. */
export function buildDevelopmentSeries(
  projections: readonly Development[],
  granularity: 'month' | 'year',
  category: string | null,
): DevelopmentSeries {
  const sorted = [...projections].sort((a, b) => a.year - b.year);
  const periods = granularity === 'year'
    ? sorted.map(year => ({ label: String(year.year), total: year.total_amount, categories: year.categories }))
    : sorted.flatMap(year => {
      const byMonth = new Map(year.months.map(month => [month.month, month]));
      return monthLabels.map((label, index) => {
        const month = byMonth.get(index + 1);
        return { label: `${label} ${year.year}`, total: month?.total_amount ?? null, categories: month?.categories ?? [] };
      });
    });
  const names = category ? [category] : Array.from(new Set(sorted.flatMap(year => year.categories.map(item => item.expense_category)))).sort();
  const totals = periods.map(period => {
    if (!category) return period.total === null ? null : Number(period.total);
    if (period.total === null && period.categories.length === 0) return null;
    const found = period.categories.find(item => item.expense_category === category);
    return found?.amount === null ? null : Number(found?.amount ?? 0);
  });
  const categories = names.map(name => ({
    name,
    values: periods.map(period => {
      if (!category && period.total === null) return null;
      const found = period.categories.find(item => item.expense_category === name);
      return found?.amount === null ? null : Number(found?.amount ?? 0);
    }),
  }));
  return {
    labels: periods.map(period => period.label),
    totals,
    categories,
    unavailablePeriods: totals.flatMap((value, index) => value === null ? [index + 1] : []),
  };
}

/** Kept as a small one-year projection for callers that need monthly totals. */
export function buildDevelopmentChart(projection: Development, category: string | null = null): DevelopmentChart {
  const chart = buildDevelopmentSeries([projection], 'month', category);
  return {
    labels: chart.labels,
    values: chart.totals,
    unavailableMonths: chart.unavailablePeriods,
    category,
  };
}
