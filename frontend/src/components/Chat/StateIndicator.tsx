import type { ConversationState } from '../../types/api';

const STATE_LABELS: Record<string, string> = {
  idle: 'Ready',
  need_base_url: 'Need server URL',
  need_auth: 'Authentication required',
  need_collection: 'Select collection',
  need_properties: 'Set filters',
  ready: 'Ready to query',
  complete: 'Results shown',
};

export function StateIndicator({ state }: { state: ConversationState }) {
  const label = STATE_LABELS[state] || state;

  if (state === 'idle') return null;

  return (
    <div className="px-3 py-1.5 border-b border-gray-100 bg-gray-50">
      <div className="flex items-center gap-2">
        <span className="relative flex h-2 w-2">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-blue-400 opacity-75" />
          <span className="relative inline-flex rounded-full h-2 w-2 bg-blue-500" />
        </span>
        <span className="text-[11px] text-gray-500">{label}</span>
      </div>
    </div>
  );
}
