# Wilderland: Open-World Survival

**Explore a procedurally generated wilderness. Gather resources, craft equipment, build shelters, hunt wildlife, and survive changing environments.**

Wilderland is a modular 2D open-world survival game built with **Python 3 and Pygame**. Explore six distinct biomes, develop your equipment, construct a base, face hostile creatures, and challenge three persistent bosses.

The game features procedural world generation, resource gathering, crafting, survival mechanics, building, wildlife AI, combat, dynamic weather, and a persistent save system. Its visuals and audio cues are generated at runtime, so no external asset packs are required.

---

## Features

### 🌍 Exploration and World Generation
- Procedurally generated, seed-based open world.
- Six distinct biomes with unique terrain and environmental characteristics.
- Chunk-based world generation and caching.
- Resource, vegetation, and wildlife distribution based on biome.
- Exploration tracking and persistent world seeds.

### 🪓 Survival and Resource Gathering
- Gather wood, stone, fiber, berries, mushrooms, ores, and other resources.
- Use tools with individual durability.
- Manage health, hunger, thirst, stamina, and temperature.
- Hunt wildlife and collect resources from remains.
- Build shelters to protect yourself from environmental conditions.

### 🎒 Inventory and Crafting
- 24-slot base inventory, expandable with a backpack.
- Stackable items and equipment management.
- Recipe-driven crafting system.
- Craft weapons, tools, consumables, and construction materials.
- Item definitions and recipes managed through JSON data files.

### 🏕️ Building and Construction
- Construct foundations, floors, walls, doors, windows, and roofs.
- Build campfires, storage chests, workbenches, beds, and other structures.
- Store items in persistent chests.
- Repair and maintain structures.
- Build enclosed shelters for environmental protection.

### 🐺 Wildlife and Combat
- Passive wildlife, predators, and hostile creatures.
- AI behaviors including wandering, hunting, fleeing, chasing, and attacking.
- Melee and ranged combat.
- Weapons, armor, blocking, dodging, projectiles, and durability.
- Three persistent boss encounters:
  - Forest Guardian
  - Cave Beast
  - Ancient Warden

### 🌦️ Dynamic Environment
- Continuous day/night cycle.
- Biome-aware weather transitions.
- Rain, snow, fog, sandstorms, wind, and lightning.
- Environmental effects on visibility, wildlife, fires, and survival.
- Weather and time state persistence.

### 💾 Save System
- Five independent save slots.
- New Game, Continue, and Load Game flows.
- Autosaving and manual saving.
- Versioned saves with backup recovery.
- Persistent player, inventory, equipment, structures, exploration, wildlife, weather, and boss progression.
- Settings saved independently.

---

## Screenshots
### Main Menu
![Main Menu](screenshots/main-menu.png)

### Exploration
![Exploration](screenshots/exploration.png)

### Inventory
![Inventory](screenshots/inventory.png)


---

## Installation

### Requirements
- Windows (instructions below).
- Python 3.13.
- Pygame dependency specified in `requirements.txt`.

### 1. Clone or download the repository

Download the repository using GitHub's **Code → Download ZIP** option, then extract it.

### 2. Open the project directory

Open the extracted folder in VS Code or PowerShell.

### 3. Create a virtual environment

```powershell
py -3.13 -m venv .venv
```

### 4. Install dependencies

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 5. Launch the game

```powershell
.\.venv\Scripts\python.exe main.py
```

---

## Controls

| Action | Control |
|---|---|
| Move | WASD |
| Sprint | Shift |
| Pause | Esc |
| Save | F5 |
| Request restart | N |
| Interact / Gather | Hold E near gatherable objects |
| Attack | Space |
| Heavy / Charged attack | Q |
| Switch weapon | Tab |
| Dodge | Left Ctrl |
| Block | Hold right mouse button |
| Inventory | I |
| Crafting | C |
| Select gathering tools | 1–5 |
| Toggle building mode | B |
| Rotate building | R |
| Fuel fire / Fill water container | F |
| Drink | G |
| Repair | H |
| Sleep | R when safe at night |
| Chest interaction | E |

Additional interactions:
- Use the mouse to select inventory slots, recipes, and building options.
- In inventory, Q splits stacks, X drops items, U consumes items, and E equips items.
- In building mode, click to place structures and right-click to exit.
- In storage chests, click stacks to transfer items.

---

## Save Files and Configuration

Game data is stored in the Windows local application data directory:

```text
%LOCALAPPDATA%\Wilderland\
├── saves/
│   ├── slot_1.json
│   ├── slot_2.json
│   ├── slot_3.json
│   ├── slot_4.json
│   └── slot_5.json
└── settings.json
```

Save files use versioning, temporary-file replacement, and backup recovery.

The game persists the world seed, player position, explored map, inventory, equipment, structures, storage, gathered resources, wildlife, combat durability, survival state, weather, and boss progression.

---

## Project Architecture

The project uses a modular architecture to separate gameplay systems.

| Directory / File | Responsibility |
|---|---|
| `main.py` | Pygame startup and main loop |
| `settings.py` | Display and movement configuration |
| `src/` | Core gameplay modules |
| `data/` | JSON-based game definitions and configuration |
| `tests/` | Automated regression tests |

Major systems include:

- `world.py` – Procedural terrain, biome generation, chunk streaming, and exploration.
- `player.py` – Player movement and collision.
- `inventory.py` – Item stacks and inventory management.
- `crafting.py` – Recipe-driven crafting.
- `gathering.py` – Resource gathering and node state.
- `survival.py` – Player needs, time, temperature, and survival simulation.
- `environment.py` – Weather, lighting, precipitation, and environmental ambience.
- `building.py` – Construction, shelters, storage, and structure persistence.
- `wildlife.py` – Creature spawning, AI, hunting, and loot.
- `combat.py` – Weapons, armor, attacks, blocking, dodging, and projectiles.
- `bosses.py` – Boss encounters and progression.
- `save.py` – Persistent world and player state.
- `application.py` – Menus and game-flow management.
- `audio.py` – Generated audio and volume management.

Game items, recipes, weapons, creatures, bosses, structures, and environmental tuning are configurable through JSON files in `data/`.

See [ROADMAP.md](ROADMAP.md) for development milestones and project scope.

---

## Running Tests

The project includes a regression test suite using Python's built-in `unittest` framework.

Run:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The current test suite contains **91 tests**.

---

## Known Limitations

- Visuals and audio cues are generated at runtime; there are no bundled external art or audio packs.
- Explorable cave interiors are not implemented yet.
- Health, hunger, thirst, and stamina stop simulating while the application is closed.
- Weather particles and local puddle/snow effects are recreated after loading.
- Windows executable packaging has not yet been verified on a clean Windows machine.

---

## Building a Windows Executable

An optional Windows executable can be created using PyInstaller.

Install PyInstaller:

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
```

Build:

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm --onefile --windowed --name Wilderland --add-data "data;data" main.py
```

The expected output is:

```text
dist\Wilderland.exe
```

**Note:** This packaging command is currently unverified. Test the executable, bundled data, and save paths before distributing it.

---

## Credits and Technology

- **Language:** Python 3
- **Game Framework:** Pygame
- **Data Storage:** JSON
- **Testing:** Python unittest

World visuals, creature artwork, and audio cues are generated at runtime. No third-party art or audio assets are currently bundled.

---

## License

See [LICENSE](LICENSE) for licensing information.
