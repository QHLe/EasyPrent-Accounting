import { useState, type FormEvent } from 'react';
import type { components } from '../../api/schema';
import type { TargetOption } from '../asset-registry/targetOptions';

type UndatedInvoice = components['schemas']['UndatedCostPosition'];

export function UndatedInvoices({ invoices, targets, onComplete }: {
  invoices: UndatedInvoice[];
  targets: TargetOption[];
  onComplete: (expenseId: number, bookingDate: string) => Promise<void>;
}) {
  const [dates, setDates] = useState<Record<number, string>>({});
  const [savingId, setSavingId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const complete = async (event: FormEvent, invoice: UndatedInvoice) => {
    event.preventDefault();
    const date = dates[invoice.expense_id];
    if (!date || savingId !== null) return;
    setSavingId(invoice.expense_id); setError(null);
    try { await onComplete(invoice.expense_id, date); }
    catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setSavingId(null); }
  };

  if (!invoices.length) return null;
  return <section className="panel">
    <h3>Buchungsdatum fehlt</h3>
    <p>Diese Bestandsrechnungen sind noch keinem Buchungsjahr zugeordnet und stehen außerhalb der Jahressummen.</p>
    {error && <p role="alert" className="message error">{error}</p>}
    {invoices.map(invoice => <form key={invoice.expense_id} onSubmit={event => void complete(event, invoice)} className="inline-form">
      <p><strong>{invoice.label}</strong> · {invoice.amount} € · {targets.find(target => target.value === `${invoice.object_type}:${invoice.object_id}`)?.label}<br />
        Leistungszeitraum: {invoice.period_start} – {invoice.period_end}</p>
      <label>Buchungsdatum für {invoice.label}<input required type="date" value={dates[invoice.expense_id] ?? ''}
        onChange={event => setDates(previous => ({ ...previous, [invoice.expense_id]: event.target.value }))} /></label>
      <button className="button" type="submit" disabled={savingId !== null}>Datum ergänzen</button>
    </form>)}
  </section>;
}
