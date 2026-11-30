# Task Development

The one-time task example is `src/tasks/MyOneTimeTask.py`; the background trigger example is `src/tasks/MyTriggerTask.py`.

## Create a Task

- Inherit from `BaseTask` for a task that runs when the user starts it.
- Inherit from `TriggerTask` for periodic background checks.
- Put shared behavior in `src/tasks/MyBaseTask.py`.

Task classes typically set their name, description, defaults, and widgets in `__init__()`, then implement automation in `run()`.

## Register a Task

Register the module path and class name in `src/config.py`:

```python
'onetime_tasks': [
    ['src.tasks.MyFirstTask', 'MyFirstTask'],
    ['ok', 'DiagnosisTask'],
],
```

Use `trigger_tasks` for background tasks.

## Common Capabilities

- Add defaults with `default_config`.
- Select widget types with `config_type`.
- Recognize text with `self.ocr()`.
- Match templates with `self.find_one()` or `self.find_feature()`.
- Display task state with `self.info_set()`.
- Send notifications with `self.log_info(..., notify=True)`.

With `custom_tasks` enabled, scripts can also be created and edited in the GUI.

## Weapon Switch Task

`src/tasks/SwitchWeaponTask.py` switches the weapon in Fengyun with a hotkey:

1. Press the hotkey (`f12` by default) to start, then press `B` to open the backpack.
2. Find the target weapon icon in the backpack item area with template matching.
3. Click the weapon in the backpack to pick it up, move the mouse to the weapon slot, and click the weapon slot to place it.
4. If the swapped-out weapon is still held by the cursor, click the original backpack cell to put it back; skip when the game already swapped it.
5. Press `B` to close the backpack if the script opened it.
6. The mouse position is recorded before switching and restored afterwards, including on failure.

Mark the weapon icon template first:

- On the Template page, mark the weapon icon from a backpack screenshot; use names such as `weapon_sword` and `weapon_knife` that match the task's `Weapon Template` list.
- Crop only the icon, without the cell border or stack count, for a more stable match.
- To toggle between two weapons, mark both icons and add their names to the `Weapon Template` list; each press equips the first match found in the backpack and returns the swapped-out weapon to its original cell.

Task options:

- `Hotkey`: global trigger key, `f12` by default. The key is not suppressed, so do not use a key already bound in game.
- `Backpack Key`: `b` by default.
- `Weapon Template`: list of target weapon template names, searched in order and the first match wins.
- `Weapon Slot X` / `Weapon Slot Y`: relative center of the weapon slot, estimated from a 2560x1458 backpack screenshot.
- `Backpack Area Left/Top/Right/Bottom`: template search area, covering the item grid by default.
- `Action Wait`, `Recognition Timeout`: seconds to wait for the server/UI after a click, and for the backpack UI after opening it.
- `Close Backpack After Switch`: closes only the backpack opened by the script.

The hotkey listener uses `pynput` and is active as soon as the app starts, so Start/Pause is not required. The project uses foreground `Pynput` input, so the game window must be in front when the hotkey is pressed.

### Template screenshots are mostly black

If a template screenshot has content only in the top-left quarter and the rest is black, the app is using BitBlt instead of WGC:

- At 200% scaling Fengyun renders at 1280x729, and Windows upscales it to 2560x1458. BitBlt/PrintWindow captures the pre-scale 1280x729 surface and pads it into a 2560x1458 bitmap, so only the top-left corner is filled.
- This usually happens when ok-fy is started before the game: WGC cannot initialize without the window and the app falls back to BitBlt.
- Fix: keep the game open, restart ok-fy or press Start/Pause once so capture is selected again. `use WGC capture` in the log means it is correct.
- The project now handles this in `src/globals.py`: when the game window appears while BitBlt is active, it refreshes capture once to prefer WGC.
- Do not mark templates on the black screenshots; take a new one.

### Sharing with others / different resolutions

The task uses relative coordinates, but the backpack and equipment panel move with resolution and UI scaling, so calibrate once on each machine:

1. Press `B` in game to open the backpack.
2. Open ok-fy, go to the Switch Weapon task settings, and click "Calibrate Coordinates (Slot/Bag)".
3. On the screenshot, click the weapon slot center, then the top-left and bottom-right corners of the backpack item area, and click Save.
4. The task writes `Weapon Slot X/Y` and `Backpack Area Left/Top/Right/Bottom` automatically.

Weapon icon templates are scaled proportionally to the screenshot resolution. If the other machine does not scale the UI proportionally and the weapon is not found, re-capture and mark the template at that resolution, then export it on the Template page (Save → Split + assets).

## AI-Assisted Development

The repository includes these Agent Skills:

- `$ok-script-tasks`: create, modify, and register task classes.
- `$ok-script-codegen`: generate automation logic from descriptions or screenshots.
- `$ok-script-i18n`: synchronize translations for tasks and configuration.

## Verify

```powershell
python main_debug.py
python -m unittest tests.TestMain
python -m unittest tests.TestSwitchWeaponTask
```

Place additional tests under `tests/`; the release workflow runs test files from that directory.
