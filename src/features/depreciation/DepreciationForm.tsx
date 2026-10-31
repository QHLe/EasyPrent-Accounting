import { useState, type FormEvent } from 'react';
import type { components } from '../../api/schema';
import { targetOptions } from '../asset-registry';

export function DepreciationForm({ assets, defaultTarget = '', onSave, onCancel }: Readonly<{
  assets: components['schemas']['AssetListResponse'];
  defaultTarget?: string;
  onSave: (body: components['schemas']['AssetWrite']) => Promise<void>;
  onCancel: () => void;
}>) {
  const targets = targetOptions(assets);
  const [targetValue, setTargetValue] = useState(defaultTarget);
  const [assetName, setAssetName] = useState('');
  const [cost, setCost] = useState('');
  const [share, setShare] = useState('100');
  const [life, setLife] = useState('');
  const [serviceDate, setServiceDate] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const target = targets.find(option => option.value === targetValue);
    if (!target) { setError('Bitte ein Zielobjekt wählen.'); return; }
    setSaving(true); setError(null);
    try {
      await onSave({ object_type: target.object_type, object_id: target.object_id, asset_name: assetName.trim(),
        acquisition_cost: cost, building_share_percent: share, useful_life_years: Number(life), placed_in_service: serviceDate });
    } catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setSaving(false); }
  };

  return <form className="panel" onSubmit={event => void submit(event)}>
    <div className="form-grid">
      <label>Zielobjekt<select required value={targetValue} onChange={event => setTargetValue(event.target.value)}>
        <option value="">Zielobjekt wählen</option>{targets.map(target => <option key={target.value} value={target.value}>{target.label}</option>)}
      </select></label>
      <label>Objektname<input required value={assetName} onChange={event => setAssetName(event.target.value)} /></label>
      <label>Anschaffungskosten (EUR)<input required type="number" min="0" step="any" value={cost} onChange={event => setCost(event.target.value)} /></label>
      <label>Abschreibbarer Anteil (%)<input required type="number" min="0" max="100" step="any" value={share} onChange={event => setShare(event.target.value)} /></label>
      <label>Nutzungsdauer (Jahre)<input required type="number" min="1" step="1" value={life} onChange={event => setLife(event.target.value)} /></label>
      <label>Inbetriebnahme<input required type="date" value={serviceDate} onChange={event => setServiceDate(event.target.value)} /></label>
    </div>
    <p>Ein eigener AfA-Posten wird angelegt. Die lineare Abschreibung beginnt im Monat der Inbetriebnahme und läuft über die eingegebene Nutzungsdauer.</p>
    {error && <p role="alert" className="message error">{error}</p>}
    <div className="actions">
      <button className="button" disabled={saving} type="submit">{saving ? 'Speichern…' : 'Speichern'}</button>
      <button className="button button-outline" disabled={saving} type="button" onClick={onCancel}>Abbrechen</button>
    </div>
  </form>;
}
