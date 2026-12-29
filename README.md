# Dofus Studio (`bot-dofus-3`)

Dofus Studio is a local-first harvesting assistant for Dofus 3. It observes the
game window, reads hover tooltips with OCR, and controls the character through
ordinary mouse and keyboard input.

It does not intercept network traffic, decode Protocol Buffers, inject code into
the client, or use a private game API.

## What you can achieve

| Goal | What the studio provides |
| --- | --- |
| Plan harvesting | Choose a job, zone, and resources, then generate and preview a multi-map route. The planner caps planned harvest waypoints at 30; the preview can include additional transit maps. |
| Harvest automatically | Visit known interactive cells, read their tooltips, and harvest available selected resources. |
| Monitor and stop | Follow run state and map progress; request a cooperative stop at the next checkpoint. |
| Explore harvest data | Browse 86 harvest resources and their discovered positions on world maps. |
| Validate mappings | Confirm a resource/GFX association globally so future runs target it more reliably. |
| Track mapping quality | Review resource pairs, confidence scores, and association rankings. |

## Screenshots

### 1. Harvest workspace

Select a job, zone, and resources, generate a route, preview it, then start the
run. The character must already stand on the route's first map.

![Harvest workspace with a generated route](docs/screenshots/harvest-workspace.png)

### 2. Map explorer

Browse harvest resources by job and reveal their discovered positions on a world
map.

![Map explorer with harvest resource positions](docs/screenshots/map-explorer.png)

### 3. Review mappings

Select a resource and map, inspect its cells, and confirm that a cell's GFX
belongs to the selected resource. The confirmation applies globally to that GFX.

![Review mappings with a map grid](docs/screenshots/review-mappings.png)

### 4. Dashboard

Review resource counts, confirmed pairs, average confidence, and the best
available resource/GFX associations.

![Dashboard mapping quality](docs/screenshots/dashboard.png)

## How it works

1. An offline data job extracts map and resource data from a local Dofus client
   installation and caches compatible dofus-maps data.
2. The FastAPI studio serves the Vue interface and REST API on localhost.
3. A harvest run focuses the Dofus window, captures it, hovers known cells, and
   uses Tesseract OCR to read tooltips.
4. Available selected resources are harvested with simulated mouse input.
5. Discoveries are written back to the local database, improving future runs.

The bot is driven through the studio UI or its localhost HTTP API; there is no
user-facing CLI.

## How this differs from Protocol Buffer / MITM bots

Some bots obtain game state by intercepting network traffic and decoding private
protocols, often Google Protocol Buffers, through a MITM proxy or client
modification. Dofus Studio deliberately takes the opposite approach.

| Aspect | Dofus Studio | Typical protocol/MITM bot |
| --- | --- | --- |
| State source | Screen pixels and OCR | Intercepted or decoded network messages |
| Client interaction | Ordinary mouse and keyboard input | Protocol commands, hooks, or injected code |
| Network interception | None | Proxy, certificate, or traffic decoding |
| Client modification | None | Often required |
| Protocol coupling | None | Tied to private message schemas |
| Main failure modes | OCR errors, window focus, visible UI | Protocol changes, broken decoding, proxy failures |
| Information available | What the player can see | Potentially packet-level state, depending on the protocol |

This design avoids depending on undocumented network schemas. In exchange, it
sees only what is visible on screen and must behave like a user at the desktop.

## Current limitations

- One run at a time.
- The character must already be on the first map of a generated route.
- Map transitions replay generated directions without verifying arrival.
- OCR depends on the tooltip being visible, legible, and correctly localized.
- Windows focus relies on `SetForegroundWindow`, which the OS can refuse when another app holds the foreground — the run ends in `error` instead of typing into the wrong window.
- Combat detection exists as an extension point but is not currently wired to
  pause runs.
- The map viewer streams terrain tiles and therefore needs network access.
- Automated play may violate Dofus's terms of service.

## Quick start

### Requirements

- Python 3.14 and [uv](https://docs.astral.sh/uv/)
- Node.js 24
- Tesseract OCR with French language data
- Docker for the offline data job
- macOS Accessibility permission for the terminal or Python process
- Map-movement shortcuts added in the Dofus game client: the bot changes maps by
  pressing hotkeys (`Alt` + arrow keys by default), so the client must have a
  shortcut bound for moving up, down, left, and right. Example — the movement
  shortcuts in the client's options:

  ![Dofus client movement shortcuts](docs/screenshots/shortcuts.png)

### Build the harvest database

Run this from the repository root. Replace the path with a Dofus installation
that contains `Content/` or `DofusContent/Content`:

```bash
./docker/run-data-job.sh "/path/to/your/dofus-folder" ./data
```

The job extracts the client database, fetches the dofus-maps cache and marker
icons, and resolves global GFX-to-resource associations. Results are written to
`./data`, never into the Docker image.

### Start the studio

```bash
cd frontend && npm install && npm run build
cd ..
uv run --project backend python -m bot_dofus_3.studio
```

Open <http://127.0.0.1:8000>.

For frontend development, start the backend in one terminal and Vite in another:

```bash
uv run --project backend python -m bot_dofus_3.studio
```

```bash
cd frontend && npm run dev
```

Vite serves the UI on <http://127.0.0.1:5173> and proxies `/api` and `/maps` to
the studio.

## Daily use

1. Start Dofus and position the character on the intended map.
2. Open the studio.
3. Choose a job, zone, and resources.
4. Generate and inspect the route.
5. Start the run.
6. Monitor progress and stop when needed.
7. Use Review mappings when the bot discovers uncertain resources.

A stop request is cooperative: the runner finishes its current cell or map
checkpoint before ending with the partial result it reached.

## Development

Run the backend checks from the `backend/` project root:

```bash
cd backend
uv run pytest
uv run ruff check .
uv run ty check .
```

## Further documentation

- [Studio and mapping model](docs/studio.md)
- [Harvest loop](docs/harvest-loop.md)
- [Path runs](docs/flows/path-run.md)
- [Review confirmation](docs/flows/review-confirmation.md)
- [Architecture context](docs/architecture/context.md)
- [Container architecture](docs/architecture/containers.md)
- [Backend components](docs/architecture/components-backend.md)
- [Harvest data pipeline](docs/data/harvest-resources.md)
- [Dependency inventory](docs/dependencies.md)

## Disclaimer

This is a research project. Automating play may violate Dofus's rules of
service. Use it at your own risk and only on accounts you own.