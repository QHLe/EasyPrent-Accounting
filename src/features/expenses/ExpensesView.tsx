import { Fragment, useState } from 'react';
import type { components } from '../../api/schema';
import { apiClient } from '../../api/client';
import { useGlobalMessages } from '../../app/AppShell';
import { useDeleteActions } from '../settings';
import { LinkedDocumentsPanel } from '../linked-documents';
import { expenseOverlapsYear } from './expenseFilterModel';
import { ExpenseForm } from './ExpenseForm';
import { CostEntryForm } from './CostEntryForm';
import { ExpenseDevelopmentChart } from './ExpenseDevelopmentChart';
import { useExpenses } from './useExpenses';

type Expense = components['schemas']['ExpenseResponse'];

export function ExpensesView() {
  const { expenses, assets, metering, loading, error, refresh, create, update, archive, restore, remove } = useExpenses();
  const { showMessage } = useGlobalMessages();
  const showDeleteActions = useDeleteActions();
  const [editing, setEditing] = useState<Expense | 'new' | null>(null);
  const [category, setCategory] = useState('');
  const [target, setTarget] = useState('');
  const [year, setYear] = useState(String(new Date().getFullYear()));
  const [showArchived, setShowArchived] = useState(false);
  const [documentExpenseId, setDocumentExpenseId] = useState<number | null>(null);
  const [entryResult, setEntryResult] = useState<{ text: string; href: string; link: string } | null>(null);

  if (loading && !expenses) return <p>Lade Kosten…</p>;
  if (error && !expenses) return <div className="message error" role="alert">{error} <button onClick={() => void refresh()}>Erneut laden</button></div>;
  if (!expenses || !assets || !metering) return null;

  const targets = [
    ...assets.properties.map(item => ({ value: `property:${item.id}`, label: `Anlage: ${item.name}` })),
    ...assets.buildings.map(item => ({ value: `building:${item.id}`, label: `Gebäude: ${item.name}` })),
    ...assets.units.map(item => ({ value: `unit:${item.id}`, label: `Wohnung: ${item.label}` })),
    ...assets.rooms.map(item => ({ value: `room:${item.id}`, label: `Zimmer: ${item.label}` })),
  ];
  const targetLabels = new Map(targets.map(item => [item.value, item.label]));
  const visible = expenses.expenses.filter(item =>
    (showArchived || !item.is_archived) &&
    (!category || item.expense_category === category) &&
    (!target || `${item.object_type}:${item.object_id}` === target) &&
    expenseOverlapsYear({ id: item.id, period_start: item.period_start, period_end: item.period_end ?? undefined, is_open_ended: item.is_open_ended, booking_date: item.booking_date ?? undefined, charge_type: item.charge_type }, year),
  ).sort((left, right) => (right.period_end || '9999-12-31').localeCompare(left.period_end || '9999-12-31') || right.id - left.id);
  const act = async (operation: () => Promise<void>, success: string) => {
    try { await operation(); showMessage({ type: 'success', text: success }); }
    catch (cause) { showMessage({ type: 'error', text: cause instanceof Error ? cause.message : String(cause) }); }
  };

  return <section className="panel panel-wide">
    <h2>Kostenverwaltung</h2>
    <div className="inline-form">
      <label>Zielobjekt<select value={target} onChange={event => setTarget(event.target.value)}>
        <option value="">Alle Objekte</option>{targets.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
      </select></label>
      <label>Kostenart<select value={category} onChange={event => setCategory(event.target.value)}>
        <option value="">Alle</option>{Array.from(new Set(expenses.expense_categories.map(item => item.expense_category))).map(name => <option key={name} value={name}>{name}</option>)}
      </select></label>
      <label>Jahr<input type="number" min="1900" max="9998" value={year} onChange={event => setYear(event.target.value)} /></label>
      <label><input type="checkbox" checked={showArchived} onChange={event => setShowArchived(event.target.checked)} /> Archivierte anzeigen</label>
      <button className="button" onClick={() => { setEditing('new'); setEntryResult(null); }}>Kosten erfassen</button>
    </div>
    {entryResult && <p role="status">{entryResult.text} <a href={entryResult.href}>{entryResult.link}</a></p>}
    {editing === 'new' && <CostEntryForm assets={assets} meters={metering.meters} nkExpenses={expenses.expenses} defaultTarget={target} onCancel={() => setEditing(null)} onSaveExpense={async body => {
      await create(body); setEditing(null); showMessage({ type: 'success', text: 'Umlagefähige Kosten erfasst.' });
    }} onSaveBooking={async body => {
      await apiClient.POST('/api/v1/cost-bookings', { body }); setEditing(null);
      setEntryResult({ text: 'Nicht umlagefähige Kosten erfasst.', href: '#annual-costs', link: 'In Jahreskosten anzeigen' });
    }} onSaveDepreciation={async body => {
      await apiClient.POST('/api/v1/depreciation/assets', { body }); setEditing(null);
      setEntryResult({ text: 'AfA-Posten erfasst.', href: '#depreciation', link: 'In Abschreibungen anzeigen' });
    }} />}
    <ExpenseDevelopmentChart year={Number(year) || new Date().getFullYear()} category={category || null} target={target || null} revision={expenses} />
    <div className="settlement-table-scroll"><table className="data-table">
      <thead><tr><th>Kostenart</th><th>Ziel</th><th>Wert</th><th>Zeitraum</th><th>Abrechnung</th><th>Aktionen</th></tr></thead>
      <tbody>{visible.map(item => <Fragment key={item.id}>
        <tr onClick={() => { if (!item.is_archived) setEditing(item); }}>
          <td><strong>{item.label}</strong><br />{item.expense_category} · {item.beneficiary_name}{item.is_archived && ' · Archiviert'}</td>
          <td>{targetLabels.get(`${item.object_type}:${item.object_id}`) ?? `${item.object_type} #${item.object_id}`}</td>
          <td>{item.amount} €{item.total_amount && <><br />Gesamt: {item.total_amount} €</>}</td>
          <td>{item.period_start}{item.is_open_ended ? ' – offen' : item.period_end ? ` – ${item.period_end}` : ''}</td>
          <td>{item.charge_type === 'one_time' && item.period_end && item.booking_date == null ? 'Gesamtkosten' : item.charge_type} · {item.allocation_method}</td>
          <td onClick={event => event.stopPropagation()}>
            {!item.is_archived && <button className="button button-small button-outline" onClick={() => setEditing(item)}>Bearbeiten</button>}{' '}
            <button className="button button-small button-outline" onClick={() => setDocumentExpenseId(documentExpenseId === item.id ? null : item.id)}>Dokumente</button>{' '}
            {item.is_archived && <button className="button button-small button-outline" onClick={() => void act(() => restore(item.id), 'Kosten wiederhergestellt.')}>Wiederherstellen</button>}{' '}
            {showDeleteActions && item.is_archived && <button className="button button-small button-outline" onClick={() => { if (window.confirm('Kosten endgültig löschen?')) void act(() => remove(item.id), 'Kosten gelöscht.'); }}>Löschen</button>}
          </td>
        </tr>
        {editing !== 'new' && editing?.id === item.id && <tr><td colSpan={6}>
          <ExpenseForm key={item.id} initial={item} assets={assets} meters={metering.meters} onCancel={() => setEditing(null)} onSave={async body => {
            await update(item.id, body); setEditing(null); showMessage({ type: 'success', text: 'Kosten gespeichert.' });
          }} onArchive={showDeleteActions ? async () => {
            await act(async () => { await archive(item.id); setEditing(null); }, 'Kosten archiviert.');
          } : undefined} />
        </td></tr>}
      </Fragment>)}</tbody>
    </table></div>
    {visible.length === 0 && <p className="hint">Keine Kosten gefunden.</p>}
    {documentExpenseId !== null && <LinkedDocumentsPanel ownerType="expenses" ownerId={documentExpenseId} />}
  </section>;
}
