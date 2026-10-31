import { useState, type FormEvent } from 'react';
import type { components } from '../../api/schema';
import { targetOptions } from '../asset-registry';

type BookingWrite = components['schemas']['CostBookingWrite'];

export function CostBookingForm({ assets, nkExpenses, initial, defaultTarget = '', fixedRecoverable, onSave, onCancel }: Readonly<{
  assets: components['schemas']['AssetListResponse'];
  nkExpenses: components['schemas']['ExpenseResponse'][];
  initial?: BookingWrite;
  defaultTarget?: string;
  fixedRecoverable?: boolean;
  onSave: (body: BookingWrite) => Promise<void>;
  onCancel: () => void;
}>) {
  const targets = targetOptions(assets);
  const [targetValue, setTargetValue] = useState(initial ? `${initial.object_type}:${initial.object_id}` : defaultTarget);
  const [label, setLabel] = useState(initial?.label ?? '');
  const [date, setDate] = useState(initial?.booking_date ?? '');
  const [amount, setAmount] = useState(initial?.amount ?? '');
  const [recoverable, setRecoverable] = useState(initial?.is_recoverable ?? false);
  const [expenseId, setExpenseId] = useState(String(initial?.expense_id ?? ''));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isRecoverable = fixedRecoverable ?? recoverable;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const target = targets.find(option => option.value === targetValue);
    if (!target) { setError('Bitte ein Zielobjekt wählen.'); return; }
    setSaving(true); setError(null);
    try {
      await onSave({ object_type: target.object_type, object_id: target.object_id, label: label.trim(),
        booking_date: date, amount, is_recoverable: isRecoverable,
        ...(expenseId ? { expense_id: Number(expenseId) } : {}) });
    } catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setSaving(false); }
  };

  return <form className="panel" onSubmit={event => void submit(event)}>
    <div className="form-grid">
      <label>Zielobjekt<select required value={targetValue} onChange={event => setTargetValue(event.target.value)}>
        <option value="">Zielobjekt wählen</option>{targets.map(target => <option key={target.value} value={target.value}>{target.label}</option>)}
      </select></label>
      <label>Bezeichnung<input required value={label} onChange={event => setLabel(event.target.value)} /></label>
      <label>{isRecoverable ? 'Buchungsdatum' : 'Rechnungsdatum'}<input required type="date" value={date} onChange={event => setDate(event.target.value)} /></label>
      <label>Betrag (EUR)<input required type="number" step="0.01" value={amount} onChange={event => setAmount(event.target.value)} /></label>
      {fixedRecoverable === undefined && <label>Umlagefähigkeit<select value={recoverable ? 'yes' : 'no'} onChange={event => setRecoverable(event.target.value === 'yes')}>
        <option value="no">Nicht umlagefähig</option><option value="yes">Umlagefähig</option>
      </select></label>}
      <label>NK-Kostenposition (optional)<select value={expenseId} onChange={event => setExpenseId(event.target.value)}>
        <option value="">Keine Zuordnung</option>{nkExpenses.map(expense => <option key={expense.id} value={expense.id}>{expense.label} (#{expense.id})</option>)}
      </select></label>
    </div>
    {!isRecoverable && <p>Das Rechnungsdatum ist zugleich das Buchungsdatum und bestimmt das Buchungsjahr.</p>}
    {error && <p role="alert" className="message error">{error}</p>}
    <div className="actions">
      <button className="button" disabled={saving} type="submit">{saving ? 'Speichern…' : 'Speichern'}</button>
      <button type="button" className="button button-outline" disabled={saving} onClick={onCancel}>Abbrechen</button>
    </div>
  </form>;
}
