import { useState } from 'react';
import { useDepreciation } from './useDepreciation';
import { targetOptions } from '../asset-registry';

export function DepreciationView() {
  const [year, setYear] = useState(new Date().getFullYear());
  const { assets, assetRegistry, schedule, loading, error, refresh } = useDepreciation(year);
  const targets = targetOptions(assetRegistry);

  return <section className="panel panel-wide">
    <h2>Abschreibung</h2>
    <div className="inline-form"><label>Jahr<input type="number" min="1900" max="9999" value={year} onChange={event => setYear(Number(event.target.value))} /></label></div>
    {loading && !schedule && <p>Lade Abschreibungen…</p>}
    {error && <p role="alert" className="message error">{error} <button onClick={() => void refresh()}>Erneut laden</button></p>}
    <h3>AfA-Objekte</h3><table className="data-table"><thead><tr><th>Zielobjekt</th><th>Objekt</th><th>Anschaffungskosten</th><th>Abschreibbarer Anteil</th><th>Nutzungsdauer</th><th>Inbetriebnahme</th></tr></thead><tbody>
      {assets.map(item => <tr key={item.id}><td>{targets.find(target => target.value === `${item.object_type}:${item.object_id}`)?.label}</td><td>{item.asset_name}</td><td>{item.acquisition_cost} €</td><td>{item.building_share_percent} %</td><td>{item.useful_life_years} Jahre</td><td>{item.placed_in_service}</td></tr>)}
    </tbody></table>
    <h3>Jahresplan {year}</h3><table className="data-table"><thead><tr><th>Objekt</th><th>AfA-Basis</th><th>Monate</th><th>Jahreswert</th></tr></thead><tbody>
      {schedule?.rows.map(row => <tr key={row.id}><td>{row.asset_name}</td><td>{row.depreciable_basis} €</td><td>{row.months_in_year}</td><td>{row.yearly_depreciation} €</td></tr>)}
    </tbody></table>{schedule && <p><strong>Gesamt-AfA: {schedule.total} €</strong></p>}
  </section>;
}
