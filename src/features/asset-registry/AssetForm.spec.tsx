import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AssetForm } from './AssetForm';

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('building form', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it('sends the entered construction year when creating a building', async () => {
    const onSave = vi.fn(async () => {});
    act(() => {
      root.render(<AssetForm type="building" onSave={onSave} onCancel={() => {}} />);
    });

    const yearLabel = Array.from(container.querySelectorAll('label')).find(
      label => label.textContent?.includes('Baujahr'),
    );
    const yearInput = yearLabel?.querySelector('input');
    expect(yearInput).toBeDefined();
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
      setter?.call(yearInput, '1998');
      yearInput?.dispatchEvent(new Event('input', { bubbles: true }));
    });

    await act(async () => {
      container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });

    expect(onSave).toHaveBeenCalledWith({ type: 'building', data: expect.objectContaining({ year_built: 1998 }) });
  });
});
