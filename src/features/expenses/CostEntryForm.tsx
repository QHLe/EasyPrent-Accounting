import { useState } from 'react';
import type { components } from '../../api/schema';
import { CostBookingForm } from '../annual-costs';
import { DepreciationForm } from '../depreciation';
import { ExpenseForm } from './ExpenseForm';

export function CostEntryForm({ assets, meters, nkExpenses, defaultTarget, onSaveExpense, onSaveBooking, onSaveDepreciation, onCancel }: Readonly<{
  assets: components['schemas']['AssetListResponse'];
  meters: components['schemas']['MeterResponse'][];
  nkExpenses: components['schemas']['ExpenseResponse'][];
  defaultTarget: string;
  onSaveExpense: (body: components['schemas']['ExpenseWrite']) => Promise<void>;
  onSaveBooking: (body: components['schemas']['CostBookingWrite']) => Promise<void>;
  onSaveDepreciation: (body: components['schemas']['AssetWrite']) => Promise<void>;
  onCancel: () => void;
}>) {
  const [kind, setKind] = useState('recoverable');
  const [saving, setSaving] = useState(false);

  const save = async (operation: () => Promise<void>) => {
    setSaving(true);
    try { await operation(); }
    finally { setSaving(false); }
  };

  return <div className="panel">
    <h3>Kosten erfassen</h3>
    <label>Kostentyp<select disabled={saving} value={kind} onChange={event => setKind(event.target.value)}>
      <option value="depreciation">AfA-Kosten</option>
      <option value="recoverable">Umlagefähige Kosten</option>
      <option value="non_recoverable">Nicht umlagefähige Kosten</option>
    </select></label>
    {kind === 'recoverable' && <ExpenseForm assets={assets} meters={meters} defaultTarget={defaultTarget} onSave={body => save(() => onSaveExpense(body))} onCancel={onCancel} />}
    {kind === 'non_recoverable' && <CostBookingForm assets={assets} nkExpenses={nkExpenses} defaultTarget={defaultTarget} fixedRecoverable={false} onSave={body => save(() => onSaveBooking(body))} onCancel={onCancel} />}
    {kind === 'depreciation' && <DepreciationForm assets={assets} defaultTarget={defaultTarget} onSave={body => save(() => onSaveDepreciation(body))} onCancel={onCancel} />}
  </div>;
}
