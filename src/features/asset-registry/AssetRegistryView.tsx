import React, { useState } from 'react';
import { useAssetRegistry } from './useAssetRegistry';
import { AssetForm, type AssetRecord, type AssetSaveInput, type AssetType } from './AssetForm';
import type { components } from '../../api/schema';
import { useGlobalMessages } from '../../app/AppShell';
import { useSettings } from '../settings';
import { InlineListItem } from '../../components/InlineListItem';

type AssetList = components['schemas']['AssetListResponse'];
type Property = AssetList['properties'][number];
type Building = AssetList['buildings'][number];
type Unit = AssetList['units'][number];
type Room = AssetList['rooms'][number];

export function AssetRegistryView() {
  const { assets, isLoading, error, createOrganization, createProperty, createBuilding, createUnit, createRoom, updateProperty, updateBuilding, updateUnit, updateRoom, archiveProperty, archiveBuilding, archiveUnit, archiveRoom, deleteProperty, deleteBuilding, deleteUnit, deleteRoom, restoreAsset } = useAssetRegistry();
  const { appSettings } = useSettings();
  const { showMessage } = useGlobalMessages();

  const showDelete = appSettings?.show_delete_actions ?? false;

  const [creatingType, setCreatingType] = useState<AssetType | null>(null);
  const [editingItem, setEditingItem] = useState<{ type: AssetType; data: AssetRecord } | null>(null);
  const [filterText, setFilterText] = useState('');
  const [creatingOrganization, setCreatingOrganization] = useState(false);
  const [organizationName, setOrganizationName] = useState('');
  const [organizationType, setOrganizationType] = useState<'private' | 'property_management'>('private');
  const [savingOrganization, setSavingOrganization] = useState(false);
  const [preferredOrganizationId, setPreferredOrganizationId] = useState<number | null>(null);

  if (isLoading) return <div>Lade Objekte...</div>;
  if (error) return <div className="message error">Fehler beim Laden: {error.message}</div>;

  const handleCreateOrganization = async (event: React.FormEvent) => {
    event.preventDefault();
    setSavingOrganization(true);
    try {
      const organization = await createOrganization({ name: organizationName.trim(), organization_type: organizationType });
      setPreferredOrganizationId(organization.id);
      setOrganizationName('');
      setCreatingOrganization(false);
      setCreatingType('property');
      setEditingItem(null);
      showMessage({ type: 'success', text: 'Organisation erstellt.' });
    } catch (cause) {
      showMessage({ type: 'error', text: cause instanceof Error ? cause.message : String(cause) });
    } finally {
      setSavingOrganization(false);
    }
  };

  const handleSave = async (change: AssetSaveInput) => {
    try {
      if (editingItem) {
        const id = editingItem.data.id;
        switch (change.type) {
          case 'property': await updateProperty(id, change.data); break;
          case 'building': await updateBuilding(id, change.data); break;
          case 'unit': await updateUnit(id, change.data); break;
          case 'room': await updateRoom(id, change.data); break;
        }
        showMessage({ type: 'success', text: 'Änderungen gespeichert.' });
        setEditingItem(null);
      } else {
        switch (change.type) {
          case 'property': await createProperty(change.data); break;
          case 'building': await createBuilding(change.data); break;
          case 'unit': await createUnit(change.data); break;
          case 'room': await createRoom(change.data); break;
        }
        showMessage({ type: 'success', text: 'Objekt erstellt.' });
        setCreatingType(null);
      }
    } catch (cause) {
      showMessage({ type: 'error', text: `Fehler: ${cause instanceof Error ? cause.message : String(cause)}` });
    }
  };

  const handleArchive = async (type: AssetType, id: number) => {
    try {
      const archiveFns = { property: archiveProperty, building: archiveBuilding, unit: archiveUnit, room: archiveRoom };
      await archiveFns[type](id);
      showMessage({ type: 'success', text: 'Objekt archiviert.' });
    } catch (cause) {
      showMessage({ type: 'error', text: `Fehler: ${cause instanceof Error ? cause.message : String(cause)}` });
    }
  };

  const handleDelete = async (type: AssetType, id: number) => {
    if (!window.confirm('Wirklich löschen?')) return;
    try {
      const deleteFns = { property: deleteProperty, building: deleteBuilding, unit: deleteUnit, room: deleteRoom };
      await deleteFns[type](id);
      showMessage({ type: 'success', text: 'Objekt gelöscht.' });
    } catch (cause) {
      showMessage({ type: 'error', text: `Fehler: ${cause instanceof Error ? cause.message : String(cause)}` });
    }
  };

  const handleRestore = async (type: AssetType, id: number) => {
    try {
      await restoreAsset(type, id);
      showMessage({ type: 'success', text: 'Objekt wiederhergestellt.' });
    } catch (cause) {
      showMessage({ type: 'error', text: `Fehler: ${cause instanceof Error ? cause.message : String(cause)}` });
    }
  };

  const renderActions = (type: AssetType, item: AssetRecord) => {
    if (!showDelete && !item.is_archived) return null;
    return (
      <div style={{ display: 'flex', gap: '0.5rem' }}>
        
        {item.is_archived ? (
          <>
            <button className="button button-small button-outline" onClick={() => handleRestore(type, item.id)}>
              Wiederherstellen
            </button>
            {showDelete && (
              <button className="button button-small button-outline" onClick={() => handleDelete(type, item.id)}>
                Löschen
              </button>
            )}
          </>
        ) : (
          <button className="button button-small button-outline" onClick={() => handleArchive(type, item.id)}>
            Archivieren
          </button>
        )}
      </div>
    );
  };

  const renderItemRow = (type: AssetType, item: AssetRecord, title: string, details: string, paddingLeft: number = 0) => {
    const isEditing = editingItem?.type === type && editingItem?.data.id === item.id;
    return (
      <InlineListItem
        key={`${type}-${item.id}`}

        isEditing={isEditing}
        isArchived={item.is_archived}
        paddingLeft={paddingLeft}
        onEdit={() => {
          setCreatingType(null);
          setCreatingOrganization(false);
          setEditingItem({ type, data: item });
        }}
        
        
        renderDisplay={() => (
          <>
            <div>
              <strong>{title}</strong>
              <span style={{ marginLeft: '1rem', color: '#666', fontSize: '0.9em' }}>{details}</span>
              {item.is_archived && <span className="tag" style={{ marginLeft: '0.5rem' }}>Archiviert</span>}
            </div>
            {!isEditing && renderActions(type, item)}
          </>
        )}
        renderForm={() => (
          <AssetForm 
            type={type} 
            initialData={item} 
            onSave={handleSave} onCancel={() => setEditingItem(null)}
             
              organizations={assets?.organizations}
              properties={assets?.properties}
            buildings={assets?.buildings}
            units={assets?.units}
          />
        )}
      />
    );
  };

  // Grouping logic for the hierarchical tree
  // Tree: Properties -> Buildings -> Units -> Rooms
  // Also need to show orphaned buildings, units, rooms at the top level
  
  
  const matches = (text: string) => text?.toLowerCase().includes(filterText.toLowerCase());
  
  const filteredProperties = assets?.properties.filter(p => matches(p.name) || matches(p.street) || matches(p.city)) || [];
  const filteredBuildings = assets?.buildings.filter(b => matches(b.name) || matches(b.street) || matches(b.city)) || [];
  const filteredUnits = assets?.units.filter(u => matches(u.label)) || [];
  const filteredRooms = assets?.rooms.filter(r => matches(r.label)) || [];

  const shouldShowProperty = (p: Property) => filteredProperties.includes(p) || assets?.buildings.filter(b => b.property_id === p.id).some(shouldShowBuilding);
  const shouldShowBuilding = (b: Building) => filteredBuildings.includes(b) || assets?.units.filter(u => u.building_id === b.id).some(shouldShowUnit) || (b.property_id && filteredProperties.find(prop => prop.id === b.property_id));
  const shouldShowUnit = (u: Unit) => filteredUnits.includes(u) || assets?.rooms.filter(r => r.unit_id === u.id).some(shouldShowRoom) || (u.building_id && filteredBuildings.find(b => b.id === u.building_id));
  const shouldShowRoom = (r: Room) => filteredRooms.includes(r) || (r.unit_id && filteredUnits.find(u => u.id === r.unit_id));
  const getUnitDetails = (u: Unit) => {
    const building = assets?.buildings.find(b => b.id === u.building_id);
    const property = building?.property_id ? assets?.properties.find(p => p.id === building.property_id) : null;
    const actualRooms = assets?.rooms.filter(r => r.unit_id === u.id).length || 0;
    
    let parts = [];
    if (property) parts.push(`Anlage: ${property.name}`);
    if (building) parts.push(`Gebäude: ${building.name}`);
    if (u.street) parts.push(`${u.street}, ${u.city}`);
    else if (building?.street) parts.push(`${building.street}, ${building.city}`);
    
    parts.push(`${u.area_sqm || 0} qm`);
    parts.push(`Zimmer: ${u.room_count || 0} (Erfasst: ${actualRooms})`);
    
    return parts.join(' | ');
  };


  const getRoomDetails = (r: Room) => {
    const unit = assets?.units.find(u => u.id === r.unit_id);
    let parts = [];
    if (unit) parts.push(`Wohnung: ${unit.label}`);
    if (r.area_sqm) parts.push(`${r.area_sqm} qm`);
    return parts.join(' | ');
  };
  return (
    <div className="asset-registry-view">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
        <h2>Objektverwaltung</h2>
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
          <input 
            type="text" 
            placeholder="Suchen..." 
            value={filterText} 
            onChange={e => setFilterText(e.target.value)} 
            className="input"
          />
          <button className="button button-outline" type="button" onClick={() => { setCreatingOrganization(true); setCreatingType(null); setEditingItem(null); }}>Organisation anlegen</button>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
          <select 
            className="input" 
            value={creatingType || ''} 
            onChange={e => {
              setEditingItem(null);
              setCreatingOrganization(false);
              setCreatingType((e.target.value || null) as AssetType | null);
            }}
          >
            <option value="">-- Objekt erzeugen --</option>
            <option value="property">Anlage erzeugen</option>
            <option value="building">Gebäude erzeugen</option>
            <option value="unit">Wohnung erzeugen</option>
            <option value="room">Zimmer erzeugen</option>
          </select>
          </div>
        </div>
      </div>

      {assets?.organizations.length === 0 && <p role="status" className="hint">Für die erste Anlage bitte eine Organisation anlegen.</p>}
      {creatingOrganization && <form className="panel inline-edit" onSubmit={event => void handleCreateOrganization(event)}>
        <h3>Organisation anlegen</h3>
        <div className="form-grid">
          <label>Name<input required value={organizationName} onChange={event => setOrganizationName(event.target.value)} /></label>
          <label>Art<select value={organizationType} onChange={event => setOrganizationType(event.target.value as 'private' | 'property_management')}>
            <option value="private">Private Vermietung</option>
            <option value="property_management">Hausverwaltung</option>
          </select></label>
        </div>
        <div className="actions"><button className="button" type="submit" disabled={savingOrganization}>Speichern</button>{' '}
          <button className="button button-outline" type="button" onClick={() => setCreatingOrganization(false)}>Abbrechen</button></div>
      </form>}

      {creatingType && (
        <div style={{ marginBottom: '2rem', padding: '1rem', border: '1px solid #ccc', borderRadius: '4px' }}>
          <div style={{ marginBottom: '1rem' }}>
            <label style={{ marginRight: '1rem' }}><strong>Objekttyp:</strong></label>
            <select className="input" value={creatingType} onChange={e => setCreatingType(e.target.value as AssetType)}>
              <option value="property">Anlage</option>
              <option value="building">Gebäude</option>
              <option value="unit">Wohnung</option>
              <option value="room">Zimmer</option>
            </select>
          </div>
          <AssetForm 
            key={creatingType}
            type={creatingType}
            organizations={assets?.organizations}
            preferredOrganizationId={preferredOrganizationId}
            onSave={handleSave} 
            onCancel={() => setCreatingType(null)} 
            properties={assets?.properties}
            buildings={assets?.buildings}
            units={assets?.units}
          />
        </div>
      )}

      <div className="asset-list">
        {/* Render Properties and their children */}
        {assets?.properties.filter(shouldShowProperty).map(p => (
          <div key={`p-${p.id}`}>
            {renderItemRow('property', p, p.name, `${p.street}, ${p.city}`)}
            
            {/* Buildings inside property */}
            {assets.buildings.filter(b => b.property_id === p.id && shouldShowBuilding(b)).map(b => (
              <div key={`b-${b.id}`}>
                {renderItemRow('building', b, `Gebäude: ${b.name}`, `${b.street}, ${b.city}`, 2)}
                
                {/* Units inside building */}
                {assets.units.filter(u => u.building_id === b.id && shouldShowUnit(u)).map(u => (
                  <div key={`u-${u.id}`}>
                    {renderItemRow('unit', u, `Wohnung: ${u.label}`, getUnitDetails(u), 4)}
                    
                    {/* Rooms inside unit */}
                    {assets.rooms.filter(r => r.unit_id === u.id && shouldShowRoom(r)).map(r => (
                      <React.Fragment key={`r-${r.id}`}>
                        {renderItemRow('room', r, `Zimmer: ${r.label}`, getRoomDetails(r), 6)}
                      </React.Fragment>
                    ))}
                  </div>
                ))}
              </div>
            ))}
          </div>
        ))}

        {/* Render orphaned Buildings */}
        {assets?.buildings.filter(b => !b.property_id && shouldShowBuilding(b)).map(b => (
          <div key={`ob-${b.id}`}>
            {renderItemRow('building', b, `Gebäude: ${b.name}`, `${b.street}, ${b.city}`)}
            
            {assets.units.filter(u => u.building_id === b.id && shouldShowUnit(u)).map(u => (
              <div key={`ou-${u.id}`}>
                {renderItemRow('unit', u, `Wohnung: ${u.label}`, getUnitDetails(u), 2)}
                
                {assets.rooms.filter(r => r.unit_id === u.id && shouldShowRoom(r)).map(r => (
                  <React.Fragment key={`or-${r.id}`}>
                    {renderItemRow('room', r, `Zimmer: ${r.label}`, getRoomDetails(r), 4)}
                  </React.Fragment>
                ))}
              </div>
            ))}
          </div>
        ))}

        {/* Render orphaned Units */}
        {assets?.units.filter(u => !u.building_id && shouldShowUnit(u)).map(u => (
          <div key={`oou-${u.id}`}>
            {renderItemRow('unit', u, `Wohnung: ${u.label}`, getUnitDetails(u))}
            
            {assets.rooms.filter(r => r.unit_id === u.id && shouldShowRoom(r)).map(r => (
              <React.Fragment key={`oor-${r.id}`}>
                {renderItemRow('room', r, `Zimmer: ${r.label}`, getRoomDetails(r), 2)}
              </React.Fragment>
            ))}
          </div>
        ))}

        {/* Render orphaned Rooms (though they require a unit, just in case) */}
        {assets?.rooms.filter(r => !assets.units.find(u => u.id === r.unit_id) && shouldShowRoom(r)).map(r => (
          <React.Fragment key={`ooor-${r.id}`}>
            {renderItemRow('room', r, `Zimmer: ${r.label} (Wohnung nicht gefunden)`, getRoomDetails(r))}
          </React.Fragment>
        ))}
      </div>
    </div>
  );
}
