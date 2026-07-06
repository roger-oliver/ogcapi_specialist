import type { ChatRequest, ChatResponse, HealthResponse } from '../types/api';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

class ChatClientError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ChatClientError';
    this.status = status;
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const url = `${API_BASE}${path}`;
  const response = await fetch(url, {
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    ...options,
  });

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      detail = body.detail || body.message || detail;
    } catch {
      // ignore parse error
    }
    throw new ChatClientError(detail, response.status);
  }

  return response.json() as Promise<T>;
}

export async function sendMessage(
  message: string,
  sessionId?: string,
): Promise<ChatResponse> {
  const body: ChatRequest = { message };
  if (sessionId) {
    body.session_id = sessionId;
  }
  return request<ChatResponse>('/api/v1/chat', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function healthCheck(): Promise<HealthResponse> {
  return request<HealthResponse>('/api/v1/health');
}

export { ChatClientError };
