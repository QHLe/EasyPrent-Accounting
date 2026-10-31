import { useEffect, useState } from 'react';
import type { components } from '../../api/schema';
import { useAnnualCosts } from './useAnnualCosts';
import { targetOptions, type RentalTarget } from '../asset-registry';
import { UndatedInvoices } from './UndatedInvoices';
import { CostBookingForm } from './CostBookingForm';

type Position = components['schemas']['YearlyCostsResponse']['positions'][number];

export function AnnualCostsView() {
  const [year, setYear] = useState(new Date().getFullYear());
  const [target, setTarget] = useState<RentalTarget | null>(null);
  const { assets, nkExpenses, overview, error, loading, create, update, completeDate, refresh } = useAnnualCosts(year, target);
  const targets = targetOptions(assets);
  const selectedTarget = target ? `${target.object_type}:${target.object_id}` : '';
  const [editing, setEditing] = useState<Position | 'new' | null>(null);
  const [message, setMessage] = useState('');

  useEffect(() => {
    if (target === null) setTarget(targetOptions(assets)[0] ?? null);
  }, [assets, target]);

  return <section className="panel panel-wide">
    <h2>Jahreskosten nach Buchungsjahr</h2>
    <div className="inline-form">
      <label>Jahr<input type="number" min="1900" max="9998" value={year} onChange={event => setYear(Number(event.target.value))} /></label>
      <label>Zielobjekt<select value={selectedTarget} onChange={event => { setTarget(targets.find(option => option.value === event.target.value) ?? null); setEditing(null); }}>
        <option value="" disabled>Zielobjekt wählen</option>
        {targets.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select></label>
      <button className="button" disabled={!target} onClick={() => setEditing('new')}>Kostenbuchung erfassen</button>
    </div>
    <p>Rechnungen zählen vollständig im Buchungsjahr. Die NK-Abrechnung verwendet weiterhin ihre bisherigen Kostenpositionen.</p>
    {message && <p role="status">{message}</p>}
    {error && <p role="alert" className="message error">{error} <button onClick={refresh}>Erneut laden</button></p>}
    {editing && assets && <CostBookingForm key={editing === 'new' ? 'new' : editing.source_id}
      assets={assets} nkExpenses={nkExpenses} defaultTarget={selectedTarget}
      initial={editing === 'new' ? undefined : editing} onCancel={() => setEditing(null)} onSave={async body => {
        if (editing === 'new') await create(body);
        else await update(editing.source_id, body);
        setEditing(null); setMessage('Kostenbuchung gespeichert.');
      }} />}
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
          <td>{position.source === 'booking' && <button type="button" className="button button-small button-outline" onClick={() => setEditing(position)}>Buchung bearbeiten</button>}</td>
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
