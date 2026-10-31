import { useEffect, useState, type FormEvent } from 'react';
import { useAnnualCosts } from './useAnnualCosts';
import { targetOptions } from '../asset-registry/targetOptions';
import type { RentalTarget } from '../asset-registry/targetOptions';
import { UndatedInvoices } from './UndatedInvoices';

export function AnnualCostsView() {
  const [year, setYear] = useState(new Date().getFullYear());
  const [target, setTarget] = useState<RentalTarget | null>(null);
  const [bookingTarget, setBookingTarget] = useState('');
  const { assets, nkExpenses, overview, error, loading, create, update, completeDate, refresh } = useAnnualCosts(year, target);
  const targets = targetOptions(assets);
  const selectedTarget = target ? `${target.object_type}:${target.object_id}` : '';
  const [adding, setAdding] = useState(false);
  const [label, setLabel] = useState('');
  const [bookingDate, setBookingDate] = useState('');
  const [amount, setAmount] = useState('');
  const [recoverable, setRecoverable] = useState(false);
  const [expenseId, setExpenseId] = useState('');
  const [editingId, setEditingId] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [message, setMessage] = useState('');

  useEffect(() => {
    if (target === null) setTarget(targetOptions(assets)[0] ?? null);
  }, [assets, target]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const destination = targets.find(option => option.value === bookingTarget);
    if (!destination) return;
    setSaving(true);
    setFormError(null);
    try {
      const body = { object_type: destination.object_type, object_id: destination.object_id, label: label.trim(),
        booking_date: bookingDate, amount, is_recoverable: recoverable,
        ...(expenseId ? { expense_id: Number(expenseId) } : {}) };
      if (editingId === null) await create(body);
      else await update(editingId, body);
      setAdding(false); setLabel(''); setBookingDate(''); setAmount('');
      setExpenseId(''); setEditingId(null);
      setMessage('Kostenbuchung gespeichert.');
    } catch (cause) {
      setFormError(cause instanceof Error ? cause.message : String(cause));
    } finally { setSaving(false); }
  };

  return <section className="panel panel-wide">
    <h2>Jahreskosten nach Buchungsjahr</h2>
    <div className="inline-form">
      <label>Jahr<input type="number" min="1900" max="9998" value={year} onChange={event => setYear(Number(event.target.value))} /></label>
      <label>Zielobjekt<select value={selectedTarget} onChange={event => { setTarget(targets.find(option => option.value === event.target.value) ?? null); setAdding(false); }}>
        <option value="" disabled>Zielobjekt wählen</option>
        {targets.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select></label>
      <button className="button" disabled={!target} onClick={() => {
        setAdding(true); setEditingId(null); setLabel(''); setBookingDate(''); setAmount('');
        setBookingTarget(selectedTarget);
        setExpenseId(''); setRecoverable(false); setFormError(null);
      }}>Kostenbuchung erfassen</button>
    </div>
    <p>Rechnungen zählen vollständig im Buchungsjahr. Die NK-Abrechnung verwendet weiterhin ihre bisherigen Kostenpositionen.</p>
    {message && <p role="status">{message}</p>}
    {error && <p role="alert" className="message error">{error} <button onClick={refresh}>Erneut laden</button></p>}
    {adding && <form className="panel" onSubmit={event => void submit(event)}>
      <div className="form-grid">
        <label>Zielobjekt der Buchung<select required value={bookingTarget} onChange={event => setBookingTarget(event.target.value)}>
          {targets.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select></label>
        <label>Bezeichnung<input required value={label} onChange={event => setLabel(event.target.value)} /></label>
        <label>Buchungsdatum<input required type="date" value={bookingDate} onChange={event => setBookingDate(event.target.value)} /></label>
        <label>Betrag (EUR)<input required type="number" step="0.01" value={amount} onChange={event => setAmount(event.target.value)} /></label>
        <label>Umlagefähigkeit<select value={recoverable ? 'yes' : 'no'} onChange={event => {
          setRecoverable(event.target.value === 'yes');
          if (event.target.value === 'no') setExpenseId('');
        }}>
          <option value="no">Nicht umlagefähig</option><option value="yes">Umlagefähig</option>
        </select></label>
        {recoverable && <label>NK-Kostenposition (optional)<select value={expenseId} onChange={event => setExpenseId(event.target.value)}>
          <option value="">Keine Zuordnung</option>
          {nkExpenses.map(expense => <option key={expense.id} value={expense.id}>{expense.label} (#{expense.id})</option>)}
        </select></label>}
      </div>
      {formError && <p role="alert" className="message error">{formError}</p>}
      <div className="actions"><button className="button" disabled={saving} type="submit">Speichern</button>
        <button type="button" className="button button-outline" disabled={saving} onClick={() => setAdding(false)}>Abbrechen</button></div>
    </form>}
    {loading && <p>Lade Jahreskosten…</p>}
    {assets && !targets.length && <p>Bitte zuerst ein Mietobjekt anlegen.</p>}
    {overview && <>
      <p><strong>Umlagefähige Kosten: {overview.recoverable_total} €</strong></p>
      <p><strong>Nicht umlagefähige Kosten: {overview.non_recoverable_total} €</strong></p>
      <p><strong>Abschreibungen: {overview.depreciation_total} €</strong></p>
      <div className="settlement-table-scroll"><table className="data-table">
        <thead><tr><th>Buchungsdatum</th><th>Bezeichnung</th><th>Zielobjekt</th><th>Betrag</th><th>Umlagefähigkeit</th><th>Herkunft</th><th>NK-Zuordnung</th><th>Aktion</th></tr></thead>
        <tbody>{overview.positions.map(position => <tr key={`${position.source}:${position.source_id}`}>
          <td>{position.booking_date}</td><td>{position.label}</td>
          <td>{targets.find(option => option.value === `${position.object_type}:${position.object_id}`)?.label}</td><td>{position.amount} €</td>
          <td>{position.is_recoverable ? 'Umlagefähig' : 'Nicht umlagefähig'}</td>
          <td>{position.source === 'booking' ? 'Kostenbuchung' : 'Bestehende NK-Kostenposition'}</td>
          <td>{position.expense_id ? `${nkExpenses.find(expense => expense.id === position.expense_id)?.label ?? 'NK-Kostenposition'} (#${position.expense_id})` : '—'}</td>
          <td>{position.source === 'booking' && <button type="button" className="button button-small button-outline" onClick={() => {
            setEditingId(position.source_id); setLabel(position.label); setBookingDate(position.booking_date);
            setAmount(position.amount); setRecoverable(position.is_recoverable); setExpenseId(String(position.expense_id ?? ''));
            setBookingTarget(`${position.object_type}:${position.object_id}`);
            setFormError(null); setAdding(true);
          }}>Buchung bearbeiten</button>}</td>
        </tr>)}</tbody>
      </table></div>
      {!overview.positions.length && <p>Keine Kostenbuchungen für dieses Jahr.</p>}
      <h3>Abschreibungsjahreswerte</h3>
      <div className="settlement-table-scroll"><table className="data-table">
        <thead><tr><th>Abschreibungsobjekt</th><th>Zielobjekt</th><th>AfA-Basis</th><th>Monate</th><th>Jahreswert</th></tr></thead>
        <tbody>{overview.depreciation_positions.map(position => <tr key={position.id}>
          <td>{position.asset_name}</td><td>{targets.find(target => target.value === `${position.object_type}:${position.object_id}`)?.label}</td>
          <td>{position.depreciable_basis} €</td><td>{position.months_in_year}</td><td>{position.yearly_depreciation} €</td>
        </tr>)}</tbody>
      </table></div>
      {!overview.depreciation_positions.length && <p>Keine Abschreibungsobjekte für dieses Zielobjekt.</p>}
      <UndatedInvoices invoices={overview.missing_booking_dates} targets={targets} onComplete={completeDate} />
    </>}
  </section>;
}
