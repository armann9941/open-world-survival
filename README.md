# Wilderland: Open-World Survival

A modular 2D survival game for Python 3 and Pygame. The current build includes
a procedurally generated open world, biome exploration, resource gathering,
inventory, crafting, equipment, player survival needs, and base construction.
It also includes biome-spawned wildlife, predator and hostile AI, hunting,
weapon combat, armor, projectiles, three persistent boss encounters, and a
biome-aware day/night and dynamic weather system.
The application has a main menu, five save slots, continue/load/new-game
flows, pause and restart confirmation, persistent settings, autosaving, and
recoverable versioned saves. Art and audio are currently generated at runtime;
external asset packs are not required.

## Run

1. Install Python 3.13 (verified with this Pygame dependency).
2. From this folder, create a project-local environment and install the
   dependency:

   ```powershell
   py -3.13 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Start the game:

   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```

VS Code is configured to use `.venv` as the workspace interpreter. If it was
already open, select `.venv\Scripts\python.exe` with **Python: Select
interpreter**, then run `main.py` again.

### Controls

- **Menus:** Arrow keys or **W/S** to navigate, **Enter/Space** to select,
  **Esc** to go back. Mouse clicks are supported.
- **Gameplay:** **WASD** to move, **Shift** to sprint, **Esc** to pause,
  **F5** to save, **N** to request a restart (confirmation required).
- **Gather/combat:** Hold **E** near a gatherable; **E** interacts with
  structures, dropped items, and remains. **Space** attacks; **Q** performs a
  heavy attack or, when held, a charged attack; **Tab** switches weapons;
  **Left Ctrl** dodges; hold the **right mouse button** to block.
- **Inventory/crafting:** **I** opens inventory, **C** opens crafting,
  **1-5** select gathering tools. In inventory, click slots to move items,
  **Q** splits a stack, **X** drops, **U** consumes, **E** equips, and **1-5**
  unequips equipment slots. Craft through the category tabs and recipe list;
  **Enter** starts the selected recipe.
- **Building/survival:** **B** toggles building; click a structure and the
  world to place, **R** rotates, right-click exits. Arrow keys change building
  categories and structures. **F** fuels a nearby fire or fills an equipped
  water container, **G** drinks, **H** repairs, and **R** sleeps when safe at
  night. Storage chests open and close with **E**; click stacks to transfer.

### Saves and settings

Five save slots are stored under
`%LOCALAPPDATA%\Wilderland\saves\slot_1.json` through `slot_5.json`.
Settings are stored at `%LOCALAPPDATA%\Wilderland\settings.json`. A previous
single-world save at `%LOCALAPPDATA%\Wilderland\world.json` is recognized as
the first slot when no numbered first-slot save exists. Writes use temporary
files and retain a `.bak` recovery copy. Saves include the world seed, player
position, explored map, inventory, equipment, structures and chest contents,
survival/time/weather, wildlife, combat durability, and boss progression.
Exploration and generated terrain are deterministic from the saved seed.

The HUD shows the day, time, phase, weather intensity, and local temperature.
Weather transitions are biome weighted; rain, snow, fog, sandstorms, wind, and
lightning affect visibility, wildlife, fires, and survival exposure. Tune day
length and clock speed in `data/survival.json`; weather duration, transition
time, and biome weights are configured in `data/weather.json`.

Run the focused checks with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
The current suite contains 91 tests and uses Python's built-in `unittest`.

## Screenshots

> Placeholder: add screenshots of the main menu, exploration, inventory, and
> weather from a release build when available.

## Architecture

- `main.py` owns Pygame startup and the frame loop.
- `src/game.py` coordinates input, simulation, and drawing.
- `src/player.py` owns player position and axis-separated collision response.
- `src/biomes.py` defines six biome palettes, environment traits, vegetation,
  wildlife, and resource spawn weights.
- `src/world.py` uses seeded smooth noise for terrain and biome regions,
  streams and caches chunks, draws visible terrain, tracks explored areas, and
  supplies nearby prop and water colliders.
- `src/camera.py` converts between world and screen coordinates.
- `data/items.json` and `data/recipes.json` define item metadata and crafting.
- `src/resources.py`, `src/inventory.py`, `src/equipment.py`,
  `src/crafting.py`, `src/tools.py`, and `src/gathering.py` provide item stacks,
  equipment, recipe-driven crafting, tool durability, resource gathering, and
  node state.
- `src/survival.py` simulates needs, stamina, time, and weather-adjusted climate,
  temperature exposure, damage, sleep, and respawn using
  `data/survival.json` tuning. It owns the single world clock and delegates
  biome-weighted weather state and persistence to `src/environment.py`.
- `src/environment.py` loads `data/weather.json`, restores weather transitions,
  renders bounded precipitation and ground effects, applies day/night lighting
  and wind animation, and synthesizes optional weather ambience and delayed
  thunder.
- `src/combat.py` loads weapons and armor from `data/weapons.json`, handling
  attacks, stamina, durability, armor mitigation, dodging, blocking, and
  projectiles. `src/bosses.py` manages encounters from `data/bosses.json`, and
  `src/combat_audio.py` synthesizes combat cues when audio is available.
- `src/building.py` loads construction definitions from
  `data/structures.json` and manages grid placement, collisions, shelters,
  storage, fuel, water collection, damage, and persistence.
- `src/wildlife.py` loads creature definitions from `data/creatures.json`,
  streams seeded biome wildlife near the player, and manages AI, combat,
  remains, hunting, and loot.
- `src/wildlife_audio.py` synthesizes nearby creature calls when the Pygame
  audio mixer is initialized with a compatible format.
- `src/save.py` persists world, player position and exploration, inventory,
  crafting, survival, structures, storage, gathered-node state, wildlife,
  combat durability, and boss progression. Version 1–9 saves are supported;
  version 9 adds persisted player position and explored map cells.
- `src/application.py`, `src/user_settings.py`, and `src/audio.py` manage menu
  and game-flow states, five save slots, display/audio settings, shared volume
  levels, and generated ambient/UI audio.
- `settings.py` centralizes display and movement tuning.

Biome movement modifiers and temperatures are surfaced in the HUD. Snow,
mountain, and swamp terrain slow movement; water and solid environment objects
block the player. Chunk terrain is rasterized once when generated and cached,
so the frame loop draws only nearby chunks. Inventory starts with 24 slots,
with a basic backpack adding 12; item stack limits are defined per item. New
worlds still start with the five gathering tools. Needs drain gradually and can
be tuned in `data/survival.json`. A shelter requires a floor and roof with four
closed wall barriers; a single wall does not provide shelter. Structure
definitions and placement costs are editable in `data/structures.json`.

Wildlife definitions, biome spawn weights, stats, and loot tables are editable
in `data/creatures.json`. Actors have bounded perception, line-of-sight and
hearing checks, day/night schedules, predator and pack behavior, hostile
attacks, structure damage, and persistent harvestable remains. Creatures are
drawn with runtime pixel-art shapes; procedural wildlife calls play when the
Pygame audio mixer is available. The Cave Beast is found at generated mountain
cave entrances; cave interiors are not implemented yet. Boss encounters begin
after exploration away from the starting area, and the Ancient Warden unlocks
after defeating the other two bosses.
Health, hunger, thirst, and stamina are not simulated while the game process
is closed. Weather particles and local puddle/snow patches are visual state and
are recreated after loading; the active weather and its transition are saved.

## Project structure

```text
main.py                 Pygame entry point and frame loop
settings.py             Shared display and movement tuning
src/                    Game, world, survival, actors, UI, save and audio modules
data/                   JSON definitions for items, recipes, creatures and systems
tests/                  unittest regression suite
README.md               Setup, controls, architecture and release notes
ROADMAP.md              Milestones and known scope
```

## Known limitations

- There are no bundled screenshots, licensed external art, or recorded audio.
  The current visuals and sound cues are generated at runtime; synthesized
  ambient music is intentionally simple.
- Cave entrances exist, but explorable cave interiors are not implemented.
- Health, hunger, thirst, and stamina pause while the application is closed.
- The game and Windows packaging instructions have not yet been validated
  through a PyInstaller build on a clean Windows machine.

## Windows executable (optional)

From the project directory, install PyInstaller into the active environment
and build the entry point:

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm --onefile --windowed --name Wilderland --add-data "data;data" main.py
```

The executable should appear under `dist\Wilderland.exe`. The `--add-data`
option bundles the JSON configuration directory used by the game. This command
is guidance, not a verified build; test the produced executable and
save/settings paths before distribution.

## GitHub release checklist

1. Run the test command above and launch `main.py` from a clean environment.
2. Review the changed files and confirm no `.venv`, save files, or local
   settings are included.
3. Add original screenshots and any properly licensed asset attributions.
4. Publish the project with this README and `requirements.txt`; describe
   PyInstaller packaging as unverified until a Windows build has been tested.

## Credits and asset attribution

The project is implemented in Python with Pygame. Current world and creature
visuals and audio cues are generated by the game at runtime; no third-party
art or audio assets are bundled.

See [ROADMAP.md](ROADMAP.md) for the development milestones and feature scope.
