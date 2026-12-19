import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';

import { apiClient } from '../../api/client';
import { ActivityLogView } from './ActivityLogView';

vi.mock('../../api/client', () => ({
  apiClient: { GET: vi.fn() },
}));

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('ActivityLogView', () => {
  let container: HTMLDivElement;
  let root: Root;
  const get = apiClient.GET as unknown as Mock;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
    get.mockResolvedValue({
      data: {
        entries: [
          {
            id: 2,
            occurred_at: '2026-12-19T16:00:00+00:00',
            source: 'mcp',
            action: 'create_cost_booking',
            entity_type: 'cost_booking',
            entity_id: '10',
            summary: 'Kostenbuchung erstellt',
            details: null,
          },
          {
            id: 1,
            occurred_at: '2026-12-19T15:00:00+00:00',
            source: 'http',
            action: 'create_tenant',
            entity_type: 'tenant',
            entity_id: '3',
            summary: 'Mieter erstellt',
            details: null,
          },
        ],
        total_count: 12,
        returned_count: 2,
        limit: null,
      },
    });
  });

  afterEach(() => {
    act(() => root.unmount());
    vi.resetAllMocks();
    container.remove();
  });

  async function renderView() {
    await act(async () => {
      root.render(<ActivityLogView />);
      await Promise.resolve();
    });
  }

  it('loads all entries by default and supports -5 preset and custom limit', async () => {
    await renderView();

    expect(get).toHaveBeenCalledWith('/api/v1/activity-log', { params: { query: {} } });
    expect(container.textContent).toContain('create_cost_booking');
    expect(container.textContent).toContain('MCP');
    expect(container.textContent).toContain('Browser / API');

    const last5Button = Array.from(container.querySelectorAll('button')).find(
      (btn) => btn.textContent?.trim() === 'Letzte 5 (-5)',
    );
    expect(last5Button).toBeDefined();

    await act(async () => {
      last5Button?.click();
      await Promise.resolve();
    });

    expect(get).toHaveBeenLastCalledWith('/api/v1/activity-log', {
      params: { query: { limit: '-5' } },
    });

    const input = container.querySelector<HTMLInputElement>('#activityLogLimit');
    expect(input?.value).toBe('-5');

    const allButton = Array.from(container.querySelectorAll('button')).find(
      (btn) => btn.textContent?.trim() === 'Alle',
    );
    await act(async () => {
      allButton?.click();
      await Promise.resolve();
    });

    expect(get).toHaveBeenLastCalledWith('/api/v1/activity-log', {
      params: { query: {} },
    });
  });
});
