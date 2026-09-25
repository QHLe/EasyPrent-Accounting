import type { MouseEvent, ReactNode } from 'react';

interface Props {
  isEditing: boolean;
  onEdit: () => void;
  renderDisplay: () => ReactNode;
  renderForm: () => ReactNode;
  paddingLeft?: number;
  isArchived?: boolean;
}

export function InlineListItem({ 
  isEditing, 
  onEdit, 
  renderDisplay, 
  renderForm,
  paddingLeft = 0,
  isArchived = false
}: Props) {
  const handleRowClick = (event: MouseEvent<HTMLDivElement>) => {
    if (isEditing || isArchived) return;
    if (event.target instanceof Element && event.target.closest('button, a, input, select, textarea, [role="button"]')) return;
    onEdit();
  };

  return (
    <div style={{ paddingLeft: `${paddingLeft}rem`, marginBottom: '0.5rem' }}>
      <div 
        onClick={handleRowClick}
        style={{ 
          display: 'flex', 
          flexWrap: 'wrap',
          gap: '0.5rem',
          minWidth: 0,
          overflowWrap: 'anywhere',
          justifyContent: 'space-between', 
          alignItems: 'center', 
          padding: '0.5rem', 
          backgroundColor: isArchived ? '#f9f9f9' : '#fff', 
          border: '1px solid #eee', 
          borderRadius: '4px',
          cursor: !isEditing && !isArchived ? 'pointer' : 'default'
        }}
      >
        {renderDisplay()}
      </div>
      {isEditing && (
        <div style={{ marginTop: '0.5rem' }}>
          {renderForm()}
        </div>
      )}
    </div>
  );
}

