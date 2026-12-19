import React, { useState } from 'react';
import { useActivityLog } from './useActivityLog';

function formatTimestamp(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    return iso;
  }
  return parsed.toLocaleString('de-DE', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function formatSource(source: string): string {
  if (source === 'mcp') return 'MCP';
  if (source === 'http') return 'Browser / API';
  return source;
}

export function ActivityLogView() {
  const {
    entries,
    totalCount,
    returnedCount,
    appliedLimit,
    isLoading,
    error,
    load,
    refresh,
  } = useActivityLog('');

  const [limitInput, setLimitInput] = useState('');

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    void load(limitInput);
  };

  const applyPreset = (value: string) => {
    setLimitInput(value);
    void load(value);
  };

  return (
    <section className="panel panel-wide">
      <h2>Verlauf (Datenbank-Aktionen)</h2>
      <p className="hint">
        Protokolliert ausschließlich schreibende Datenbank-Aktionen mit Zeitstempel (über Browser/API und MCP).
        Parameter wie <code>-5</code> zeigen die letzten 5 Einträge; leer zeigt alle Einträge.
      </p>

      <form
        onSubmit={handleSubmit}
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: '0.5rem',
          alignItems: 'center',
          marginTop: '1rem',
          marginBottom: '1rem',
        }}
      >
        <label htmlFor="activityLogLimit" style={{ margin: 0 }}>
          Limit:
        </label>
        <input
          id="activityLogLimit"
          type="text"
          value={limitInput}
          onChange={(event) => setLimitInput(event.target.value)}
          placeholder="z. B. -5 (leer = alle)"
          className="input"
          style={{ width: '12rem' }}
        />
        <button type="submit" className="button" disabled={isLoading}>
          Anwenden
        </button>
        <button type="button" className="button secondary" onClick={() => applyPreset('')} disabled={isLoading}>
          Alle
        </button>
        <button type="button" className="button secondary" onClick={() => applyPreset('-5')} disabled={isLoading}>
          Letzte 5 (-5)
        </button>
        <button type="button" className="button secondary" onClick={() => applyPreset('-20')} disabled={isLoading}>
          Letzte 20 (-20)
        </button>
        <button type="button" className="button secondary" onClick={() => applyPreset('-50')} disabled={isLoading}>
          Letzte 50 (-50)
        </button>
        <button type="button" className="button secondary" onClick={() => void refresh()} disabled={isLoading}>
          Aktualisieren
        </button>
      </form>

      {error && (
        <p role="alert" className="message error" style={{ marginBottom: '1rem' }}>
          Fehler beim Laden des Verlaufs: {error}
        </p>
      )}

      {isLoading && entries.length === 0 ? (
        <p>Lade Verlauf…</p>
      ) : (
        <>
          <p className="hint" style={{ marginBottom: '0.75rem' }}>
            {appliedLimit !== null
              ? `Zeige ${returnedCount} von ${totalCount} Einträgen (Parameter: ${appliedLimit}).`
              : `Zeige alle ${totalCount} Einträge.`}
          </p>

          {entries.length === 0 ? (
            <p className="hint">Noch keine Datenbank-Aktionen protokolliert.</p>
          ) : (
            <div style={{ overflowX: 'auto' }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Zeitstempel</th>
                    <th>Quelle</th>
                    <th>Aktion</th>
                    <th>Objekt</th>
                    <th>Beschreibung</th>
                  </tr>
                </thead>
                <tbody>
                  {entries.map((entry) => (
                    <tr key={entry.id}>
                      <td title={entry.occurred_at} style={{ whiteSpace: 'nowrap' }}>
                        {formatTimestamp(entry.occurred_at)}
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>{formatSource(entry.source)}</td>
                      <td>
                        <code>{entry.action}</code>
                      </td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        {entry.entity_type}
                        {entry.entity_id ? ` #${entry.entity_id}` : ''}
                      </td>
                      <td>{entry.summary}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
