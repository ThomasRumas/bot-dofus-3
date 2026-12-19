# bot-dofus-3

A study to automate harvesting resources on [Dofus 3.0](https://www.dofus.com) using only
**computer vision and desktop automation** — driving the game the way a real human would,
through the screen and keyboard rather than any game private API.

The goal is a bot that *sees* the game and reacts to it, without hooking into the client.

## State of the project

This is an early-stage research project. What works today:

- **Interaction.** Moving the character (cardinal directions), clicking on the screen, and
  bringing the Dofus window into focus.
- **A farming loop.** Play a starting map by hand, then let the bot replay a configured path
  of moves a number of times, with random delays between actions.

What is **not** done yet — the core of the study:

- **Vision.** Reading what is on screen (pixels, regions, OCR) on our own.
- **Harvest-resource detection.** Recognising the resources to collect and deciding when /
  where to harvest.

Right now the bot only *interacts*; the eyes (vision + detection) are the next big piece of
work.

## How it works

The code is split into small, testable services under `src/bot_dofus_3/services/`:

| Service | Responsibility |
| --- | --- |
| `client` | All real input via `pyautogui` (clicks, movement hotkeys). |
| `movement` | Direction (N/S/W/E) to keyboard-combo mapping. |
| `window` | Locates the Dofus window and converts window coordinates to screen coordinates. |
| `focus` | Brings Dofus to the foreground (macOS via AppleScript). |
| `logger` | Timestamped log lines to stdout or a file. |
| `farm` | The config-driven farming loop. |

`cli.py` wires everything together and exposes the entry point.

## Requirements

- **Python 3.14** (managed through [uv](https://docs.astral.sh/uv/)).
- **uv** to install dependencies and run the project.
- **Tesseract OCR** installed on your system (needed once vision is wired in):
  - macOS: `brew install tesseract`
  - Debian/Ubuntu: `sudo apt install tesseract-ocr`
- **macOS accessibility permission.** `pyautogui` must be allowed to send keyboard/mouse
  events. Grant it under *System Settings → Privacy & Security → Accessibility*.

## Installation

Clone the repo, then install the dependencies:

```bash
uv sync
```

## Building the harvest database

The bot needs a database of which resource sits on which map cell. The client does not ship
that join, so it is reconstructed locally. The whole data job runs in **Docker** (it needs the
.NET client extractor); results are written to a folder on your machine, never into the image.

```bash
# <dofus-folder> is the install that contains Content/ (or DofusContent/Content)
./docker/run-data-job.sh "/path/to/your/dofus-folder" ./data
```

That builds the image and runs three idempotent steps into `./data`:

1. **extract** the client database (`map_resources.sqlite`),
2. **fetch** the dofus-maps cache (`dofus_maps_harvest.json`, `dofus_maps_resources.json`),
3. **build** the gfx → resource mapping (`gfx_mapping` + `map_resource` tables, report CSV).

The same steps run locally with `uv` if you prefer (see
`docs/data/harvest-resources.md` §6 for the details and the mermaid flow). The bot itself still
runs locally with `uv run python -m bot_dofus_3.cli`.

## Usage

Start the bot:

```bash
uv run python -m bot_dofus_3.cli
```

Then follow the on-screen instructions:

1. In Dofus, use `/travel` to reach the first map of the path.
2. Play that first map manually to collect.
3. Return to the terminal and press **Enter** to let the bot run the configured loop.

The path, direction order, occurrence count and delays are read from a JSON config (see
`examples/farm_example.json`).

## Development

Run the tests, linter and type checker:

```bash
uv run pytest      # test suite
uv run ruff        # linter
uv run ty          # type checker
```

## Disclaimer

This project is a research/study tool. Automating play may violate Dofus's rules of service;
use it at your own risk and only on accounts you own.
