# OGC API Features Specialist — Frontend

React single-page application for interacting with the OGC API Features Specialist backend via natural language. Features an OpenLayers map centered on the Netherlands with a floating chat panel for geospatial queries.

## Prerequisites

- **Node.js** 18+ (recommended: 20+)
- **Backend** running on `http://localhost:8000` (see parent directory `README.md`)
- **Ollama** with `qwen2.5-coder:7b` model pulled (used by the backend)

## Quick Start

```bash
# Install dependencies
npm install

# Start the dev server (http://localhost:5173)
npm run dev
```

The Vite dev server proxies `/api/*` requests to `http://localhost:8000`, so the backend must be running for the app to work.

## Scripts

| Command | Description |
|---------|-------------|
| `npm run dev` | Start Vite dev server with hot reload on port 5173 |
| `npm run build` | Type-check + production build to `dist/` |
| `npm run preview` | Preview the production build locally |
| `npm run lint` | Run ESLint |

## Configuration

### Environment Variables

Create a `.env` file (a `.env.example` is provided):

```
VITE_API_BASE_URL=http://localhost:8000
```

### In-App Settings

Click the gear icon (top-right) to configure:

- **API Base URL** — Backend URL (default: `http://localhost:8000`)
- **Default OGC Server** — Pre-filled server URL for the chat agent (default: `https://demo.pygeoapi.io/master`)

Settings are persisted to `localStorage`.

## Usage

1. **Start the backend** (from the parent directory):
   ```bash
   # Option A: Docker Compose
   docker compose up -d

   # Option B: Bare metal
   # Terminal 1: ollama serve
   # Terminal 2: uvicorn api_server:app --port 8000
   ```

2. **Start the frontend**:
   ```bash
   cd frontend
   npm run dev
   ```

3. **Open** http://localhost:5173

4. **Chat with the agent** — the floating panel on the right guides you through:
   - Entering an OGC server URL (or use the pre-configured default)
   - Selecting a collection (e.g., `dutch_castles`, `lakes`)
   - Applying filters in natural language (e.g., "provincie = Gelderland")
   - Viewing results as GeoJSON features on the map

### Example Queries

| Query | What happens |
|-------|-------------|
| `Show me castles in Gelderland` | Agent connects, selects `dutch_castles`, filters by province |
| `Show me lakes` | Agent connects, selects `lakes`, returns all features |
| `Windmills in the Netherlands` | Agent detects `dutch_windmills` collection |
| `Railway lines in Wales` | Agent detects `ogr_gpkg_wales_railway_lines` |

### Map Features

- **OSM tiles** centered on the Netherlands (zoom 8)
- **Auto-fit** — map zooms to fit returned features
- **Click-to-inspect** — click any feature to see its properties
- **Geometry styling** — blue dots (points), green lines, orange polygons
- **Zoom controls** — bottom-left buttons + mouse wheel
- **Reset view** — re-center on Netherlands
- **Legend** — shows geometry types and feature count

### Chat Features

- **Markdown rendering** — agent responses support bold, code blocks, lists
- **Session persistence** — chat history saved to `localStorage` (last 100 messages)
- **Collapsible panel** — toggle with the blue button (top-right)
- **State indicator** — shows current conversation phase
- **Suggested actions** — clickable collection buttons when available
- **Keyboard shortcuts** — Enter to send, Shift+Enter for newline, Escape to close popups

## Project Structure

```
frontend/
├── src/
│   ├── api/
│   │   └── chatClient.ts          # API client (/api/v1/chat, /api/v1/health)
│   ├── components/
│   │   ├── Chat/
│   │   │   ├── ChatPanel.tsx      # Floating collapsible side panel
│   │   │   ├── ChatInput.tsx      # Auto-resizing textarea
│   │   │   ├── MessageBubble.tsx  # Message display with markdown
│   │   │   ├── SuggestedActions.tsx  # Quick-action collection buttons
│   │   │   └── StateIndicator.tsx # Conversation phase indicator
│   │   ├── Map/
│   │   │   ├── MapContainer.tsx   # OpenLayers map with OSM tiles
│   │   │   ├── FeatureLayer.tsx   # GeoJSON rendering + auto-fit
│   │   │   ├── FeatureStyler.ts   # Auto-style by geometry type
│   │   │   ├── FeaturePopup.tsx   # Click-to-inspect property popup
│   │   │   ├── MapControls.tsx    # Zoom, reset, feature count
│   │   │   └── MapLegend.tsx      # Geometry type legend
│   │   └── UI/
│   │       └── SettingsModal.tsx  # API URL + OGC server config
│   ├── contexts/
│   │   ├── ChatContext.tsx        # Chat state + session management
│   │   └── SettingsContext.tsx    # App settings + localStorage
│   ├── types/
│   │   └── api.ts                 # TypeScript interfaces
│   ├── App.tsx                    # App shell + layout
│   ├── main.tsx                   # Provider tree entry point
│   └── index.css                  # Tailwind + OpenLayers + markdown styles
├── public/
├── index.html
├── vite.config.ts
├── tsconfig.json
├── package.json
└── .env / .env.example
```

## Tech Stack

| Library | Purpose |
|---------|---------|
| React 19 | UI framework |
| Vite | Build tool + dev server |
| TypeScript | Type safety |
| Tailwind CSS 4 | Utility-first styling |
| OpenLayers 10 | Map rendering + GeoJSON display |
| react-markdown | Markdown rendering in chat |
| react-icons | UI icons |

## Troubleshooting

| Problem | Solution |
|---------|----------|
| "Failed to connect to API" | Ensure backend is running on port 8000 |
| "Ollama is not running" | Start Ollama: `ollama serve` |
| Map tiles not loading | Check internet connection (OSM tiles from CDN) |
| Blank map | Ensure `ol/ol.css` is imported (check `index.css`) |
| Build errors | Run `npm install` to ensure all deps are installed |

## Production Build

```bash
npm run build          # outputs to dist/
npm run preview        # preview at http://localhost:4173
```

The `dist/` folder can be served by any static file server. Update `VITE_API_BASE_URL` in `.env` to point to your production backend before building.
