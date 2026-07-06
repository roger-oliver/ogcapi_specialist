# React OGC API Features Map Viewer — Implementation Plan

## Project Overview

A React single-page application that provides an interactive OpenLayers map centered on the Netherlands, with a floating chat panel for natural language interaction with the OGC API Features Specialist backend. Users type natural language queries, the backend translates them to OGC API requests, returns GeoJSON features, and the map renders them with full geometry support (points, polygons, lines).

---

## Architecture Decisions (Confirmed)

| Decision | Choice |
|----------|--------|
| Location | `frontend/` subdirectory in this repo |
| Map library | OpenLayers (vanilla, no wrapper) |
| Styling | Tailwind CSS |
| Chat UI | Floating collapsible side panel |
| API connection | Configurable base URL (env var / settings) |
| Chat flow | `/api/v1/chat` (stateful multi-turn) |
| Geometry display | Points + Polygons + Lines |
| Map centering | Dynamic auto-fit on results |
| Markdown rendering | react-markdown |
| Feature interaction | Click-to-inspect (popup/panel) |
| Chat persistence | localStorage |
| Build tool | Vite |

---

## Implementation Phases

### Phase 1: Project Scaffolding
1. **Create `frontend/` directory** with Vite + React + TypeScript
   - `npm create vite@latest frontend -- --template react-ts`
2. **Install dependencies:**
   - `ol` (OpenLayers) + types
   - `tailwindcss` + `@tailwindcss/vite` plugin
   - `react-markdown`
   - `react-icons` (for UI icons)
3. **Configure Tailwind** via `tailwind.config.js` and Vite plugin
4. **Set up Vite proxy** for `/api/*` → `http://localhost:8000` (dev mode)
5. **Create `.env.example`** with `VITE_API_BASE_URL=http://localhost:8000`
6. **Folder structure:**
   ```
   frontend/
   ├── src/
   │   ├── api/           # API client layer
   │   ├── components/    # React components
   │   │   ├── Map/       # OpenLayers map components
   │   │   ├── Chat/      # Chat panel components
   │   │   └── UI/        # Shared UI components
   │   ├── hooks/         # Custom React hooks
   │   ├── contexts/      # React contexts (settings, chat state)
   │   ├── utils/         # Helpers (GeoJSON parsing, styling)
   │   ├── types/         # TypeScript interfaces
   │   ├── App.tsx
   │   └── main.tsx
   ├── public/
   ├── index.html
   ├── vite.config.ts
   ├── tailwind.config.js
   ├── tsconfig.json
   └── package.json
   ```

### Phase 2: API Client Layer (`src/api/`)
1. **`chatClient.ts`** — Core API client wrapping `/api/v1/chat`:
   - `sendMessage(message: string, sessionId?: string): Promise<ChatResponse>`
   - `healthCheck(): Promise<HealthResponse>`
   - Uses the `VITE_API_BASE_URL` env var
   - Handles errors (network, 503 when Ollama down, 500 general)
2. **`types.ts`** — TypeScript interfaces mirroring the backend models:
   ```typescript
   interface ChatRequest { message: string; session_id?: string }
   interface ChatResponse {
     session_id: string;
     response: string;        // Markdown text from backend
     state: string;           // idle | need_base_url | need_collection | etc.
     collections?: Collection[];
     queryables?: string[];
     features?: GeoJSON.Feature[];
     request_used?: string;
     auth_required: boolean;
     auth_type?: string;
   }
   interface Collection { id: string; title: string; description: string }
   ```

### Phase 3: Chat Panel (`src/components/Chat/`)
1. **`ChatPanel.tsx`** — Floating collapsible side panel:
   - Fixed right side of screen, ~400px wide
   - Collapsible via toggle button (chevron icon)
   - Scrollable message list
   - Input field at bottom with send button
   - Loading spinner while waiting for response
   - State indicator showing current conversation step
2. **`MessageBubble.tsx`** — Individual message display:
   - User messages: right-aligned, colored background
   - Agent messages: left-aligned, rendered with `react-markdown`
   - Support for inline code blocks (request URLs, JSON snippets)
   - Timestamp on hover
3. **`ChatInput.tsx`** — Text input with:
   - Multi-line textarea (Shift+Enter for newline, Enter to send)
   - Send button (disabled while loading)
   - Placeholder text that changes based on conversation state
4. **`SuggestedActions.tsx`** — Quick-action buttons when the agent suggests collections or properties (clicking inserts text into input)
5. **`StateIndicator.tsx`** — Shows current conversation phase (connected, selecting collection, filtering, etc.)

### Phase 4: Map Component (`src/components/Map/`)
1. **`MapContainer.tsx`** — Main OpenLayers map wrapper:
   - Initializes OpenLayers `Map` with OSM tile layer
   - Default center: Netherlands (~52.1°N, 5.3°E), zoom level 8
   - Exposes map instance via React ref/context for child access
   - Handles resize events
2. **`FeatureLayer.tsx`** — Manages GeoJSON feature overlay:
   - Accepts `GeoJSON.Feature[]` as props
   - Converts GeoJSON → OpenLayers features using `ol/format/GeoJSON`
   - Adds features to a vector layer
   - Auto-fits map view to feature extent using `view.fit()`
   - Clears previous features when new results arrive
3. **`FeatureStyler.ts`** — Auto-style by geometry type:
   - Points → circle markers with distinct color (e.g., blue `#3b82f6`)
   - Lines → colored polylines (e.g., green `#22c55e`)
   - Polygons → filled semi-transparent polygons (e.g., orange `#f97316` with 0.3 opacity)
   - Different colors for different collections (rotate through a palette)
4. **`FeaturePopup.tsx`** — Click-to-inspect popup:
   - Uses OpenLayers overlay to attach React popup to clicked features
   - Displays all feature properties in a styled card
   - Closes on click-away or Escape key
   - Shows geometry type badge
5. **`MapControls.tsx`** — Custom map controls:
   - Zoom in/out buttons
   - Reset view button (re-center on Netherlands)
   - Feature count badge (shows how many features are currently displayed)
6. **`MapLegend.tsx`** — Simple legend showing geometry type colors and collection name

### Phase 5: Settings & Configuration (`src/contexts/`)
1. **`SettingsContext.tsx`** — App settings with localStorage persistence:
   - `apiBaseUrl`: Backend URL (default `http://localhost:8000`)
   - `defaultOgcServer`: Pre-filled OGC server URL (e.g., `https://demo.pygeoapi.io/master`)
   - `mapCenter`: Default map center coordinates
   - `mapZoom`: Default zoom level
2. **`ChatContext.tsx`** — Chat state management:
   - Message history (array of `{ role, content, timestamp }`)
   - Current `sessionId`
   - Current conversation `state`
   - `isLoading` flag
   - `sendMessage()` action
   - Persistence to `localStorage` on state changes
3. **`SettingsModal.tsx`** — Settings UI accessible from header:
   - API base URL input with validation
   - Default OGC server URL input
   - Clear chat history button
   - About section with version info

### Phase 6: App Shell & Layout (`src/App.tsx`)
1. **Header bar:**
   - App title/logo
   - Settings gear icon → opens settings modal
   - API connection status indicator (green/red dot)
   - Chat toggle button (for mobile)
2. **Main layout:**
   - Full-screen map as background
   - Chat panel overlaid on right side
   - Responsive: on mobile (<768px), chat becomes full-width bottom sheet
3. **Onboarding flow:**
   - First-time greeting from the agent
   - Suggested first query (e.g., "Show me castles in the Netherlands")
   - Pre-filled default OGC server URL if configured

### Phase 7: Polish & UX
1. **Loading states:**
   - Skeleton loading in chat while waiting for response
   - Map loading indicator
2. **Error handling:**
   - Network error toast notifications
   - Ollama not running warning with setup instructions
   - API URL validation feedback
3. **Keyboard shortcuts:**
   - `Ctrl+K` or `/` to focus chat input
   - `Escape` to close popups/settings
   - `Ctrl+L` to clear map features
4. **Responsive design:**
   - Desktop: side panel chat + full map
   - Tablet: collapsible side panel
   - Mobile: bottom sheet chat overlay

---

## Key Technical Considerations

### OpenLayers + React Integration
- OpenLayers map instance stored in a `useRef` and shared via React Context
- Feature layer updated via `useEffect` watching the features array prop
- Popups use OpenLayers `Overlay` attached to a DOM element managed by React
- GeoJSON parsing uses OpenLayers' built-in `ol/format/GeoJSON` (handles CRS, properties, geometry types)

### GeoJSON Feature Rendering
The `/api/v1/chat` endpoint returns features as an array of GeoJSON Feature objects. Each feature has:
```json
{
  "type": "Feature",
  "id": "...",
  "geometry": { "type": "Point|Polygon|LineString", "coordinates": [...] },
  "properties": { "key": "value", ... }
}
```
These are wrapped into a `FeatureCollection` by the frontend before passing to OpenLayers.

### Stateful Chat Flow
The frontend must manage the `session_id` across messages. The flow:
1. User types → `POST /api/v1/chat { message, session_id? }`
2. Backend returns `session_id` → store it
3. Next message includes the `session_id` → conversation continues
4. `state` field tells the UI what to show (collections list, properties, results, etc.)

### Tailwind + OpenLayers CSS
OpenLayers has its own CSS (`ol.css`). Need to import it in `main.tsx` alongside Tailwind's base styles. No conflicts expected since Tailwind targets utility classes.

---

## File Creation Order (Suggested Execution Sequence)

| Step | Files | Description |
|------|-------|-------------|
| 1 | `frontend/package.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/tailwind.config.js`, `frontend/index.html`, `frontend/.env.example` | Project scaffolding |
| 2 | `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/index.css` | App shell with Tailwind base |
| 3 | `frontend/src/types/api.ts` | TypeScript interfaces for API |
| 4 | `frontend/src/api/chatClient.ts` | API client |
| 5 | `frontend/src/contexts/ChatContext.tsx`, `frontend/src/contexts/SettingsContext.tsx` | State management |
| 6 | `frontend/src/components/Map/MapContainer.tsx` | OpenLayers map initialization |
| 7 | `frontend/src/components/Map/FeatureLayer.tsx` | GeoJSON rendering |
| 8 | `frontend/src/components/Map/FeatureStyler.ts` | Geometry auto-styling |
| 9 | `frontend/src/components/Map/FeaturePopup.tsx` | Click-to-inspect |
| 10 | `frontend/src/components/Map/MapControls.tsx` | Custom controls |
| 11 | `frontend/src/components/Chat/ChatPanel.tsx` | Floating chat panel |
| 12 | `frontend/src/components/Chat/MessageBubble.tsx` | Message display with markdown |
| 13 | `frontend/src/components/Chat/ChatInput.tsx` | Text input |
| 14 | `frontend/src/components/Chat/SuggestedActions.tsx` | Quick-action buttons |
| 15 | `frontend/src/components/Chat/StateIndicator.tsx` | Conversation state display |
| 16 | `frontend/src/components/UI/SettingsModal.tsx` | Settings UI |
| 17 | Integration wiring in `App.tsx` | Connect all components |

---

## Open Questions / Potential Concerns

1. **GeoJSON from `/api/v1/chat`**: The backend returns `features` as a `List[Dict]` (raw GeoJSON Feature dicts). These need to be wrapped in a `FeatureCollection` for OpenLayers. The frontend should handle this wrapping.

2. **Large result sets**: If the backend returns hundreds of features, rendering performance could suffer. Consider adding a `limit` parameter or virtual clustering for large datasets. For MVP, the default `limit=10` from the backend should be fine.

3. **CORS**: The backend already has `allow_origins=["*"]`, so the Vite dev server proxy is optional but still recommended for cleaner URLs in development.

4. **Mobile responsiveness**: OpenLayers touch interactions work out of the box. The chat panel needs to adapt to bottom-sheet layout on small screens.

5. **Session cleanup**: The backend stores sessions in memory. The frontend should handle the case where a session expires (backend restart) by starting a new conversation.
