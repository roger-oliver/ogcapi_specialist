import type { Collection } from '../../types/api';

interface SuggestedActionsProps {
  collections?: Collection[];
  onSelect: (text: string) => void;
}

export function SuggestedActions({ collections, onSelect }: SuggestedActionsProps) {
  if (!collections || collections.length === 0) return null;

  return (
    <div className="px-3 pb-2">
      <p className="text-[10px] text-gray-400 uppercase tracking-wide mb-1.5">
        Suggested collections:
      </p>
      <div className="flex flex-wrap gap-1.5">
        {collections.slice(0, 6).map((c) => (
          <button
            key={c.id}
            onClick={() => onSelect(c.id)}
            className="px-2.5 py-1 text-xs bg-blue-50 text-blue-700 rounded-full hover:bg-blue-100 transition-colors border border-blue-200"
            title={c.description}
          >
            {c.title || c.id}
          </button>
        ))}
      </div>
    </div>
  );
}
