# Hivemind: Bee Swarm Simulator tools

Updated for Beesmas 2026 (25 December 2026): **Add 2026 catalog** on the Beesmas page fills in Bee Bear's Catalog. Its prices are from launch day and come from [bssmeta.org](https://bssmeta.org/guides/beesmas), so check them in the game. The inventory scan goes over your items twice: once through the list, then in Grid View, hovering the mouse over each item to read its name. Grid View is put back how you had it afterwards.

An all-in-one Windows app for the Roblox game Bee Swarm Simulator. A sidebar switches between six pages:

| Page | What it does |
|---|---|
| Crafting | Crafting planner and inventory scanner |
| Bees | Reads your hive's levels and bond, and plans treats |
| Advisor | Advice on improving your hive from your scans and honey runs |
| Farming | Honey per hour and buffs |
| Quests | Reads your quest log, Beesmas quests included, and plans the quickest order to do all, main or Beesmas quests in |
| Beesmas | Reads the Beesmas shop, adds up what the items you pick cost and roughly how long that takes to gather |

Ctrl+1 to Ctrl+6 switch pages. All pages share one `data` folder, so each sees the others' results straight away.

Scanning photographs the Roblox window and reads it with the built-in Windows text reader (Windows.Media.Ocr).

## Run it

Download the repo (Code → Download ZIP), unzip it and open `Hivemind.exe`. Keep it beside the `Hivemind` folder, which holds its data. No Python needed.

## Run from source

Download the repo (Code → Download ZIP) and everything is in the `Hivemind` folder. Needs Windows and Python 3. All the `winrt` packages must be the same version, so use 3.2.1 for each (the version it's tested with).

```
pip install pillow pyautogui pyinstaller winrt-Windows.Media.Ocr winrt-Windows.Graphics.Imaging winrt-Windows.Storage.Streams winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Globalization
cd Hivemind
python hivemind.py
```

## Build the exe

```
cd Hivemind
python build.py
```

This makes `Hivemind.exe` in the main folder. From then on its saves (settings, inventory, hive, honey sessions) go in `Hivemind/dist/Hivemind` and are kept when you rebuild. Until you build it yourself, they go in `Hivemind/data`.
