// Chat API types mirroring the backend models

export interface ChatRequest {
  message: string;
  session_id?: string;
}

export interface ChatResponse {
  session_id: string;
  response: string;
  state: string;
  collections?: Collection[];
  queryables?: string[];
  features?: GeoJSON.Feature[];
  request_used?: string;
  auth_required: boolean;
  auth_type?: string;
}

export interface Collection {
  id: string;
  title: string;
  description: string;
}

export interface HealthResponse {
  status: string;
  version: string;
  active_sessions: number;
}

// Chat message types for the frontend

export type MessageRole = 'user' | 'agent';

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  timestamp: number;
  features?: GeoJSON.Feature[];
  requestUsed?: string;
}

// Conversation state
export type ConversationState =
  | 'idle'
  | 'need_base_url'
  | 'need_auth'
  | 'need_collection'
  | 'need_properties'
  | 'ready'
  | 'complete';
