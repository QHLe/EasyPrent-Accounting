import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';

import { apiClient } from '../../api/client';
import { useSettlements } from './useSettlements';

vi.mock('../../api/client', () => ({
  apiClient: { GET: vi.fn(), POST: vi.fn() },
}));

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

const oldSettlement = { period_start: '2025-01-01', period_end: '2025-12-31', results: [] };
const oldOverview = { run: { id: 'old-run', year: 2025 }, settlement: oldSettlement };
const runTarget = { property_id: 1, year: 2025 };
const periodTarget = { property_id: 1, period_start: '2026-01-01', period_end: '2026-12-31' };

let current: ReturnType<typeof useSettlements>;
function Probe() {
  current = useSettlements();
  return null;
}

describe('settlement result loading', () => {
  let container: HTMLDivElement;
  let root: Root;
  const get = apiClient.GET as unknown as Mock;
  const post = apiClient.POST as unknown as Mock;

  beforeEach(async () => {
    get.mockImplementation(async (path: string, options?: { params?: { query?: { year?: number } } }) => {
      if (path === '/api/v1/assets') return { data: { properties: [], units: [] } };
      if (path === '/api/v1/settlement-runs') {
        return { data: { id: options?.params?.query?.year === 2025 ? 'old-run' : null } };
      }
      if (path === '/api/v1/settlement-runs/{settlement_id}') return { data: oldOverview };
      throw new Error('Neue Abrechnung fehlgeschlagen');
    });
    post.mockRejectedValue(new Error('Neue Abrechnung fehlgeschlagen'));
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
    await act(async () => {
      root.render(<Probe />);
      await Promise.resolve();
    });
    await act(async () => { await current.findRun(runTarget); });
    expect(current.settlement).toBe(oldSettlement);
    expect(current.overview).toBe(oldOverview);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    vi.resetAllMocks();
  });

  it('clears the old result when the requested run does not exist', async () => {
    await act(async () => {
      expect(await current.findRun({ property_id: 1, year: 2026 })).toBe(false);
    });
    expect(current.settlement).toBeNull();
    expect(current.overview).toBeNull();
  });

  it.each([
    ['calculate', async () => { await current.calculate(periodTarget); }],
    ['refresh', async () => { await current.refresh(periodTarget).catch(() => {}); }],
    ['createRun', async () => { await current.createRun({ property_id: 1, year: 2026 }).catch(() => {}); }],
  ])('clears the old result if %s fails', async (_name, operation) => {
    await act(operation);
    expect(current.settlement).toBeNull();
    expect(current.overview).toBeNull();
    expect(current.error).toContain('Neue Abrechnung fehlgeschlagen');
  });
  it('ignores a calculated result that arrives after the selection was cleared', async () => {
    let complete: ((value: { data: typeof oldSettlement }) => void) | undefined;
    get.mockImplementation(() => new Promise(resolve => { complete = resolve; }));
    let pending: Promise<void> | undefined;
    await act(async () => {
      pending = current.calculate(periodTarget);
      await Promise.resolve();
    });
    expect(current.loading).toBe(true);

    act(() => current.clear());
    await act(async () => {
      complete?.({ data: oldSettlement });
      await pending;
    });
    expect(current.settlement).toBeNull();
    expect(current.overview).toBeNull();
    expect(current.loading).toBe(false);
  });

  it('keeps a newer request loading when an older request finishes', async () => {
    const completions: Array<(value: { data: typeof oldSettlement }) => void> = [];
    get.mockImplementation(() => new Promise(resolve => { completions.push(resolve); }));
    let first: Promise<void> | undefined;
    let second: Promise<void> | undefined;
    await act(async () => {
      first = current.calculate(periodTarget);
      second = current.calculate(periodTarget);
      await Promise.resolve();
    });
    expect(completions).toHaveLength(2);

    await act(async () => {
      completions[0]({ data: oldSettlement });
      await first;
    });
    expect(current.loading).toBe(true);
    expect(current.settlement).toBeNull();

    const newer = { ...oldSettlement, period_start: '2026-01-01' };
    await act(async () => {
      completions[1]({ data: newer });
      await second;
    });
    expect(current.settlement).toBe(newer);
    expect(current.loading).toBe(false);
  });

  it('ignores a run detail response that arrives after the selection was cleared', async () => {
    let complete: ((value: { data: typeof oldOverview }) => void) | undefined;
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/settlement-runs') return { data: { id: 'old-run' } };
      return new Promise(resolve => { complete = resolve; });
    });
    let pending: Promise<boolean | null> | undefined;
    await act(async () => {
      pending = current.findRun(runTarget);
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(complete).toBeDefined();

    act(() => current.clear());
    await act(async () => {
      complete?.({ data: oldOverview });
      expect(await pending).toBeNull();
    });
    expect(current.settlement).toBeNull();
    expect(current.overview).toBeNull();
    expect(current.loading).toBe(false);
  });

  it.each([
    ['refreshPayments', () => current.refreshPayments('old-run'), true],
    ['considerAll', () => current.considerAll('old-run'), false],
    ['consider', () => current.consider('old-run', 'split-1'), false],
    ['unassign', () => current.unassign('old-run', 'split-1'), false],
  ] as const)('ignores %s response after clear', async (_name, operation, wrapsOverview) => {
    let complete: ((value: { data: unknown }) => void) | undefined;
    post.mockImplementation(() => new Promise(resolve => { complete = resolve; }));
    let pending: Promise<void> | undefined;
    await act(async () => {
      pending = operation();
      await Promise.resolve();
    });
    act(() => current.clear());
    await act(async () => {
      complete?.({ data: wrapsOverview ? { overview: oldOverview } : oldOverview });
      await pending;
    });
    expect(current.settlement).toBeNull();
    expect(current.overview).toBeNull();
  });

});
