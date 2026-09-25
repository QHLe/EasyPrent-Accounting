import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AssetRegistryView } from './AssetRegistryView';

vi.mock('./useAssetRegistry', () => ({
  useAssetRegistry: () => ({
    assets: {
      organizations: [{ id: 1, name: 'Testorganisation', organization_type: 'private' }],
      properties: [], buildings: [], units: [], rooms: [],
    },
    isLoading: false,
    error: null,
  }),
}));
vi.mock('../settings', () => ({
  useSettings: () => ({ appSettings: { show_delete_actions: false } }),
}));
vi.mock('../../app/AppShell', () => ({
  useGlobalMessages: () => ({ showMessage: vi.fn() }),
}));

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

function changeSelect(select: HTMLSelectElement, value: string) {
  act(() => {
    select.value = value;
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
}

function fillInput(input: HTMLInputElement, value: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

describe('asset creation', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
    act(() => root.render(<AssetRegistryView />));
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it('clears fields from the previous object type when the creation type changes', () => {
    const typeSelect = container.querySelector<HTMLSelectElement>('select.input');
    expect(typeSelect).not.toBeNull();
    if (!typeSelect) return;

    changeSelect(typeSelect, 'property');
    const propertyName = container.querySelector<HTMLInputElement>('.panel.inline-edit .form-group input[type="text"]');
    expect(propertyName).not.toBeNull();
    if (!propertyName) return;
    fillInput(propertyName, 'Alte Anlage');

    changeSelect(typeSelect, 'building');
    const buildingName = container.querySelector<HTMLInputElement>('.panel.inline-edit .form-group input[type="text"]');
    expect(buildingName?.value).toBe('');

    changeSelect(typeSelect, 'unit');
    const unitLabel = container.querySelector<HTMLInputElement>('.panel.inline-edit .form-group input[type="text"]');
    expect(unitLabel).not.toBeNull();
    if (!unitLabel) return;
    fillInput(unitLabel, 'Alte Wohnung');

    changeSelect(typeSelect, 'room');
    const roomLabel = container.querySelector<HTMLInputElement>('.panel.inline-edit .form-group input[type="text"]');
    expect(roomLabel?.value).toBe('');
  });
});
