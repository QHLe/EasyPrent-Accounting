import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { InlineListItem } from './InlineListItem';

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('InlineListItem interactions', () => {
  let container: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it('runs a row action without opening its editor', () => {
    const onEdit = vi.fn();
    const onArchive = vi.fn();
    act(() => root.render(
      <InlineListItem
        isEditing={false}
        onEdit={onEdit}
        renderDisplay={() => <><span>Gebäude</span><button onClick={onArchive}>Archivieren</button></>}
        renderForm={() => <form />}
      />,
    ));

    act(() => container.querySelector('button')?.click());

    expect(onArchive).toHaveBeenCalledOnce();
    expect(onEdit).not.toHaveBeenCalled();
    act(() => container.querySelector('span')?.click());
    expect(onEdit).toHaveBeenCalledOnce();
  });

  it('does not open an editor for an archived row', () => {
    const onEdit = vi.fn();
    act(() => root.render(
      <InlineListItem
        isEditing={false}
        isArchived
        onEdit={onEdit}
        renderDisplay={() => <span>Archiviertes Gebäude</span>}
        renderForm={() => <form />}
      />,
    ));

    act(() => container.querySelector('span')?.click());

    expect(onEdit).not.toHaveBeenCalled();
  });
});
