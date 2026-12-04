# Satisfactory Version Changer (unofficial)

![Satisfactory Version Changer](screenshot.png)

## Did a Satisfactory update break your modded game?

Did Satisfactory release a new version and break your modded game? Well, fret no more! We now have
a tool to roll back your game to the version that was working before the update. This lets you keep
enjoying your modded game while you wait for the modders to release their updated versions. No more
waiting for the mod release before you can continue.

## What it is

A small Windows app that puts the **Steam** copy of Satisfactory back on an older game build, so you
can keep playing with mods that haven't been updated for the latest patch yet. It can also set up
Satisfactory Mod Manager (SMM) with the newest version of each of your mods that still supports that
build.

> **Unofficial.** Not made by or affiliated with Coffee Stain Studios, ficsit.app, the Satisfactory
> Modding team, or any mod author. Use at your own risk. The app backs up your saves before it
> installs anything (see below).

## What it does (and doesn't)

- It **doesn't** include or share any game files. Your own Steam downloads the older build with
  Steam's built-in `download_depot` console command, so it only works if you own the game on Steam.
- It **never** asks for or sees your Steam login.
- Steam (not Epic) on Windows only.
- It only talks to the internet to read public mod information from the ficsit.app API (step 4).
  Nothing about you or your PC is sent.

## Download

Get `Satisfactory.Version.Changer.exe` from the
[latest release](https://github.com/Mattrx56/satisfactory-version-changer/releases/latest), or run the source with Python 3.10+:
`python satisfactory_version_changer.py` (no extra packages needed).

The first time, Windows may say **"Windows protected your PC"** because the app isn't signed.
Click **More info**, then **Run anyway**. Some antivirus programs also flag Python apps packaged
as an .exe. If you'd rather not run the .exe, run the source code instead.

## Steps

1. **Close Satisfactory.** Open the app. It finds the game in your Steam libraries by itself. If it
   doesn't, or finds the wrong copy, click **Choose game folder...** and pick the folder with
   `FactoryGameSteam.exe` in it (usually `...\steamapps\common\Satisfactory`). Pick the build you want. It lists known builds, or
   choose "Other build" and paste a manifest ID from
   [SteamDB](https://steamdb.info/depot/526871/manifests/).
2. **1. Download.** Steam's console opens and the command is already copied. Click the box at the
   bottom of the Console tab, press **Ctrl+V**, then **Enter**. It's about 28 GB and Steam shows no
   progress bar, but the app does. Leave Steam open.
3. **2. Install.** First backs up all your saves, then copies the older build over your game. Your
   mods and saves aren't touched.
4. **3. Stop Steam auto-updating.** Exit Steam completely first (Steam menu > Exit), click the
   button, then start Steam again.
5. **Desktop shortcut.** Makes a `Satisfactory` shortcut on your desktop that starts the game's
   `FactoryGameSteam.exe` directly. Use it instead of Steam's Play button, so launching doesn't
   start a game update. Steam still needs to be running.
6. **4. Mods.** Close Satisfactory Mod Manager (also from the system tray). Click
   **Find mod versions for my build**, then **Create SMM profile**. This makes a new SMM profile
   called `Build <number>` with every mod locked to the newest version that supports that build.
   Your old profile is kept. In SMM, open the **Profile** dropdown and pick `Build <number>`: SMM
   sometimes keeps the old profile selected. SMM then installs those versions. If nothing happens,
   click **Mods off**, wait a second, then **Mods on**. Click **Find mod versions for my build** again
   to check: everything should be green, and the app warns you if SMM is still on another profile.
7. Optional: **Delete download** frees the 28 GB download copy. Keeping it lets you switch back
   quickly if Steam updates the game by accident.

## Save backups

**2. Install** zips your whole save folder (`%LOCALAPPDATA%\FactoryGame\Saved\SaveGames`) into
`Documents\Satisfactory save backups\<date time>.zip` before it changes anything. You can also click
**Back up saves** at any time, for example before loading your save on a different build or with
different mods. To restore a save, unzip the backup back into the save folder.

## Keeping the old version

- **Don't** use Steam's "Verify integrity of game files". It puts the latest version back.
- When a new game patch comes out, Steam may still queue it, especially after you launch the game.
  The app shows a red warning when that happens. In Steam, open **Downloads**, pause Satisfactory
  and remove it from the queue (the X). If the update runs anyway, do steps 2 and 3 again.
- **Don't** click "Update" on mods in SMM while you stay on the old build.
- **Multiplayer:** everyone in the session needs the same build and the same mod versions.
  A dedicated server must be on the same build too. Many hosting companies can't install older builds.

## Going back to the latest version

Pick **Latest version on Steam** and click **Go back to latest**. Steam verifies the files and
downloads the current version. The app offers to switch SMM back to your `Default` profile.

## Limits

- Mod pages on ficsit.app usually say a mod works on "this build **or newer**". So the mod lookup is
  reliable when going back to an **older** build, but it can't tell whether an old mod really works on
  a **newer** build than it was made for.
- Mods that aren't on ficsit.app are left as they are.
- Builds older than what your saves were made on may not load those saves.

## Credits

Created by **[Mattrx56](https://github.com/Mattrx56)**: idea, design direction and testing.

Built with **Claude** (Anthropic's AI assistant), using Claude Code.

Thanks to the Satisfactory Modding community, ficsit.app, and SteamDB, whose public information
makes this possible.

## License

MIT, © 2026 Mattrx56. See [LICENSE](LICENSE).
