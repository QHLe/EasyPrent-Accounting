import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { CostManagementView } from './CostManagementView';

vi.mock('../expenses', () => ({ ExpensesView: () => <h2>Kosteninhalt</h2> }));
vi.mock('../metering', () => ({ MeteringView: () => <h2>Zählerinhalt</h2> }));

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('CostManagementView hash navigation', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    window.history.replaceState(null, '', '/');
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    window.history.replaceState(null, '', '/');
  });

  function renderView() {
    act(() => root.render(<CostManagementView />));
  }

  it('opens the meter tab for an existing #metering bookmark', () => {
    window.history.replaceState(null, '', '#metering');
    renderView();

    expect(container.textContent).toContain('Zählerinhalt');
    expect(container.querySelector('[role="tab"][aria-selected="true"]')?.textContent).toBe('Zähler');
  });

  it('follows hash and browser history changes between cost tabs', () => {
    renderView();
    expect(container.textContent).toContain('Kosteninhalt');

    act(() => {
      window.history.replaceState(null, '', '#metering');
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    });
    expect(container.textContent).toContain('Zählerinhalt');

    act(() => {
      window.history.replaceState(null, '', '#expenses');
      window.dispatchEvent(new PopStateEvent('popstate'));
    });
    expect(container.textContent).toContain('Kosteninhalt');
  });

  it('adds a bookmarkable hash when selecting a tab', () => {
    renderView();

    act(() => {
      container.querySelectorAll<HTMLButtonElement>('[role="tab"]')[1]?.click();
    });

    expect(window.location.hash).toBe('#metering');
    expect(container.textContent).toContain('Zählerinhalt');
  });
});
