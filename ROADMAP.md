# Development Roadmap

## Product direction

Build a cohesive, expandable 2D survival game in tested milestones. Each
milestone should produce a playable build, keep simulation systems separate
from presentation, and preserve a working baseline before the next layer is
added. The initial prototype deliberately focuses on movement, camera,
procedural ground, props, and collision rather than simulating unfinished
survival features.

## Architecture

Keep `main.py` as the thin Pygame entry point. `src/game.py` is the composition
root that coordinates systems; domain modules own their respective state and
rules. `settings.py` holds shared tuning, `data/` holds editable game content,
and `assets/` holds original art, fonts, and sound. JSON persistence should be
versioned and mediated by a dedicated save module rather than serializing
runtime objects.

When the game grows, organize modules around clear ownership:

- **World:** deterministic seed, chunk manager, terrain/biome generation,
  prop/resource placement, spatial queries, exploration state.
- **Actors:** player, wildlife, enemies, movement and AI state machines.
- **Survival:** health, hunger, thirst, stamina, temperature, weather, time.
- **Environment:** biome-aware weather transitions, world time, lighting,
  precipitation, and local environmental effects.
- **Items:** item definitions, inventory/equipment, gathering, crafting, loot.
- **Construction:** placement validation, rotations, removal, storage, shelter.
- **Presentation:** camera, sprite/animation and audio managers, UI screens.
- **Application:** game state transitions, settings, save slots, objective flow.

Avoid circular dependencies: systems receive the small services or data they
need from the composition root; they should not import the whole game object.
Use stable IDs and JSON-friendly data at save boundaries. Keep procedural
generation deterministic from a world seed plus chunk coordinates so saves and
exploration remain reproducible.

## Milestones

### 0. Playable movement and world prototype — implemented

- Pygame window and frame loop.
- WASD movement, sprint, player rendering, and camera follow.
- Deterministic chunked grassland with generated pixel-art trees and rocks.
- Nearby obstacle queries and axis-separated player collision.
- Focused unit tests and run instructions.

### 1. Procedural world and biomes — implemented

- Generate connected, seed-stable terrain from smooth noise and stream it in
  bounded, cached chunks.
- Add forest, grassland, desert, snow, mountain, and swamp palettes with
  biome-specific vegetation, resource and wildlife spawn rules, temperature,
  and movement characteristics.
- Add lakes, solid terrain/object collision, explored-area tracking, and a
  minimap. Persist the active world seed and allow a new seed with **N**.
- Verify deterministic generation, biome coverage, collision, exploration,
  and chunk rendering performance.

### 2. Resource gathering and interaction — implemented

- Add definitions and configurable drops for wood, branches, stone, fiber,
  berries, mushrooms, water, iron, coal, copper, and rare crystals.
- Add biome-spawned gatherable nodes, hold-to-gather interaction, tool
  requirements and durability, depletion and timed regeneration.
- Add a stack-limited inventory, tool belt, progress and collection feedback,
  and versioned persistence for inventory and gathered-node state.

### 3. Inventory, equipment, and crafting — implemented

- Add a fixed-slot inventory with stack limits, item movement, stack splitting,
  dropping/pickup, consumable use, and versioned slot persistence.
- Load item definitions and crafting recipes from JSON; support timed crafting
  with ingredient checks, output-capacity handling, and saved craft progress.
- Add equipment slots and backpack capacity, gathering bonuses, and persistent
  equipment and dropped ground items.
- Add focused regression tests for all configured recipes and item/save flows.

### 4. Player survival loop — implemented

- Simulate health, hunger, thirst, stamina, temperature, time-of-day, and
  seeded, biome-dependent weather using editable balancing values.
- Add consumables and temporary food buffs, equipment temperature/stamina
  effects, water-container refills, placed campfires, sleep, damage, and
  respawn.
- Persist survival state and test need decay, climate, equipment, sleep,
  death/respawn, and save migration.

### 5. Building and storage — implemented

- Add configurable definitions and costs for 18 structures, with grid
  previews, rotation, terrain/collision checks, and persistent placement.
- Implement floors, walls, doors, roofs, stairs, stations, water collectors,
  storage chests, and a shelter check requiring a floor, roof, and four closed
  barriers.
- Add atomic chest transfers, fuel-powered fires and cooking stations,
  rainwater collection, structure damage/repair/salvage, and save migration.
- Cover placement, shelter, station fuel, storage, repair, and save behavior
  with focused tests.

### 6. Wildlife, enemies, and combat — implemented

- Load configurable passive, aquatic, predator, and hostile creature
  definitions, with deterministic biome/day-night spawning and a bounded
  active population.
- Implement idle, wander, forage, drink, sleep, flee, hunt, detect, search,
  chase, pack alert, attack, and return states using line-of-sight and hearing.
- Connect melee damage, survival damage, structure attacks, atomic harvesting,
  loot, remains, save migration, and pixel-art rendering.
- Synthesize occasional nearby wildlife calls when the Pygame mixer is
  available. Full ambience/music and cave interiors remain future work.

### 7. Advanced combat, weapons, and bosses — implemented

- Load melee/ranged weapons and armor from JSON, integrating equipment,
  ammunition, stamina, tool/armor durability, critical hits, combo attacks,
  directional melee, projectiles, blocking, and dodge invincibility.
- Add damage reactions and telegraphed wildlife attacks, plus pixel-art hit
  effects, damage numbers, enemy/boss health bars, screen shake, and synthesized
  combat cues.
- Add the Forest Guardian, Cave Beast, and Ancient Warden with phase-based
  patterns, summons/projectiles, one-time rewards, and persistent progression.
- Migrate existing saves to version 7 and test combat, equipment, projectiles,
  boss reward idempotency, and legacy save loading.

### 8. Dynamic weather and day/night — implemented

- Extend the existing survival clock with configurable day length and speed,
  smooth phase lighting, and a HUD for day, time, weather intensity, and
  temperature.
- Add seeded, duration-based weather fronts weighted for each biome, with
  smooth transitions and persistent current/target weather and timers.
- Render bounded rain, snow, fog, sandstorm, puddle, snow-cover, and lightning
  effects; animate vegetation in wind and synthesize optional weather ambience.
- Apply weather to temperature, thirst, visibility, campfires, water collectors,
  and wildlife shelter behavior without replacing existing AI or survival rules.
- Migrate existing saves to version 8 and test transitions, biome eligibility,
  survival effects, rendering bounds, wildlife reactions, and restoration.

### 9. Application flow and settings — implemented

- Add main menu, five save slots, continue/load/new-game flows, pause and
  restart confirmation, downed/recovery flow, and return-to-menu saving.
- Add persistent resolution, fullscreen, VSync, audio volume/mute, particle
  quality, screen-shake, and UI-scale settings.
- Add a shared audio volume manager and generated ambient music/UI sound cues;
  gracefully run without an initialized audio mixer.

### 10. Persistence, integration, and release preparation — playable; release
packaging remains unverified

- Persist player position and explored map cells in version 9 saves, retain
  legacy migration, validate save data, write atomically, and recover from a
  previous valid backup.
- Add automatic and manual saving, local settings, Windows save-slot paths,
  release documentation, controls, and a PyInstaller command with bundled
  JSON configuration.
- Verify menu/new-game/pause/save/continue and settings persistence with
  automated tests; current regression suite has 91 passing tests.
- Remaining work before a release claim: capture screenshots, conduct a
  longer interactive play/performance session on a normal Windows display,
  and build/test the PyInstaller executable. Runtime-generated visuals and
  sounds remain basic; cave interiors and offline survival simulation are not
  implemented.

## Dependencies and content

- **Runtime dependency now:** Pygame (`pygame>=2.6.1,<3.0`).
- **Python standard library:** JSON, random, math, dataclasses, and unittest
  cover the initial data/generation/test needs; no additional framework is
  needed yet.
- **Future dependencies:** introduce only when an implemented milestone
  demonstrates a need. Keep save data in standard JSON.
- **Assets:** the game currently draws geometry and synthesizes audio at
  runtime; no external assets are bundled. Any future art/audio must be
  original or have suitable redistribution rights, documented with the asset.

## Definition of done per milestone

1. The game launches and the milestone can be played through its intended
   loop.
2. Focused tests cover new rules and relevant edge cases.
3. Existing tests and previously working controls remain valid.
4. Data ownership, dependency changes, and player-facing controls are
   documented.
5. Performance is measured for the systems introduced, not assumed.
