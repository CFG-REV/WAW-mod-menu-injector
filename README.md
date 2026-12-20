# World at War Mod Menu Builder

This tool injects a dvar-based mod menu into a clean Call of Duty: World at War Xbox 360 save, or extracts a menu from an existing save.

## Files in this folder

- `build_menu.py` — the builder and menu extractor.
- `clean_savegame.svg` — (You need your own) the clean Xbox 360 save package used as the base for every injected menu.
- `mod_menu.cfg` — the menu configuration the builder injects.

The builder does not change `clean_savegame.svg` or `mod_menu.cfg`. It writes the new save as `modded_savegame.svg`.

## Inject a menu into a clean save

1. Make a backup of your original save.
2. Confirm that `clean_savegame.svg` is the clean save package you want to use. It should be a whole save package exported from Horizon, based on a campaign save from the `mak` map. Keep it in this folder with `build_menu.py`.
3. Edit `mod_menu.cfg`: put one `dvar value` pair on each line. Blank lines and lines beginning with `#` or `//` are ignored. Dvar names must be unique, ignoring case.
4. Run the builder from this folder:

   ```text
   python build_menu.py
   ```

5. Choose **1** to inject `mod_menu.cfg`. The builder puts the menu into a copy of `clean_savegame.svg` and writes `modded_savegame.svg` in this folder.
6. Open `modded_savegame.svg` in Horizon and choose **Rehash and Resign**.
7. Copy the resulting save to your Xbox 360 USB storage device and use it on the console.

You can also run the injection directly:

```text
python build_menu.py inject mod_menu.cfg
```

To inject a different config file stored in this folder, provide its filename:

```text
python build_menu.py inject another_menu.cfg
```

## Extract a menu from a save

Run the builder and choose **2**, then provide a save named `extract.svg` in this folder. Alternatively, pass a save path directly:

```text
python build_menu.py extract path\to\save.svg
```

The extracted dvars are written to `extracted_menu.cfg`.

## Menu format and limits

Each active config line has the form `name value`. Button tokens such as `{BTN_A}`, `{BTN_BACK}`, and `{CHR_23}` can be used in values; the builder converts them to in-game icon characters.

The builder warns when a menu exceeds 79 chunks. The number of dvars that fit depends on their names and values, and larger menus have crashed while loading. Keep menus below the warning threshold and test with a backup save.

## Requirements and safety

- Python 3 to run the script.
- Horizon to rehash and resign the built save before using it on an Xbox 360.
- Always keep an untouched backup and remember that a save can fail in-game even when the builder's package checks pass.
