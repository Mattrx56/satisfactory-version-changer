"""Satisfactory Version Changer (unofficial)

Puts the Steam copy of Satisfactory on an older game build, so mods that haven't been updated for
the latest patch keep working, and pins your mods in Satisfactory Mod Manager (SMM) to the newest
versions that support that build.

How it gets an old build: Steam's own console command `download_depot`, which you paste into Steam
yourself. Only works if you own the game on Steam. This app never asks for or sees your Steam login.

Not made by or affiliated with Coffee Stain Studios, ficsit.app or any mod author.
Created by Mattrx56, built with Claude. License: MIT (see LICENSE).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

APP_NAME = "Satisfactory Version Changer"
APP_VERSION = "1.0.4"
USER_AGENT = f"SatisfactoryVersionChanger/{APP_VERSION}"
APP_ID = 526870          # Satisfactory
DEPOT_ID = 526871        # Satisfactory Windows game files

# Known older builds. Add more here: manifest IDs are on https://steamdb.info/depot/526871/manifests/
# size_gb is only used for the progress bar.
PRESETS = [
    {"label": "Build 517554 (1.2.5.0) - last build before the November 2026 patch",
     "build": 517554, "manifest": "1619268426364904509", "size_gb": 28},
]
LATEST_LABEL = "Latest version on Steam (undo the change)"
CUSTOM_LABEL = "Other build - enter a manifest ID from SteamDB"

FICSIT_API = "https://api.ficsit.app/v2/query"
FICSIT_DIR = Path(os.environ.get("APPDATA", "")) / "ficsit"   # SMM 3 / ficsit-cli settings
SMM_PROCESSES = ("Satisfactory Mod Manager.exe", "SatisfactoryModManager.exe")
GAME_PROCESSES = ("FactoryGameSteam.exe", "FactoryGameSteam-Win64-Shipping.exe",
                  "FactoryGame.exe", "FactoryGame-Win64-Shipping.exe")
VERSION_FILE = Path("Engine/Binaries/Win64/FactoryGameSteam-Win64-Shipping.version")
NOT_MODS = {"FactoryGame"}   # dependency names that aren't ficsit.app mods


# ---------------------------------------------------------------- Steam / game detection
def steam_path():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return Path(winreg.QueryValueEx(k, "SteamPath")[0])
    except OSError:
        for p in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam", r"C:\Steam"):
            if Path(p, "steam.exe").exists():
                return Path(p)
    return None


def steam_libraries(steam):
    libs = [steam]
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
            p = Path(m.group(1).replace("\\\\", "\\"))
            if p not in libs:
                libs.append(p)
    return libs


def find_game(steam):
    """Returns (game folder, appmanifest .acf path) or (None, None)."""
    for lib in steam_libraries(steam):
        acf = lib / "steamapps" / f"appmanifest_{APP_ID}.acf"
        if acf.exists():
            m = re.search(r'"installdir"\s+"([^"]+)"', acf.read_text(encoding="utf-8", errors="ignore"))
            folder = lib / "steamapps" / "common" / (m.group(1) if m else "Satisfactory")
            if folder.exists():
                return folder, acf
    return None, None


def read_build(folder):
    """Returns (changelist, game version string) from a game or download folder, or (None, None)."""
    try:
        data = json.loads((Path(folder) / VERSION_FILE).read_text(encoding="utf-8"))
        return int(data.get("Changelist")), data.get("GameVersion", "?")
    except (OSError, ValueError, TypeError):
        return None, None


SETTINGS_FILE = Path(os.environ.get("APPDATA", "")) / "SatisfactoryVersionChanger" / "settings.json"


def load_settings():
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


SAVES_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "FactoryGame" / "Saved" / "SaveGames"


def documents_dir():
    """The user's Documents folder (follows OneDrive/folder redirection)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    except (AttributeError, OSError):
        pass
    return Path.home() / "Documents"


def backup_saves():
    """Zips the whole SaveGames folder into Documents\\Satisfactory save backups\\<date time>.zip.
    Returns the zip path, or None if there are no saves."""
    import datetime
    if not SAVES_DIR.exists() or not any(SAVES_DIR.rglob("*.sav")):
        return None
    out = documents_dir() / "Satisfactory save backups"
    out.mkdir(parents=True, exist_ok=True)
    name = out / datetime.datetime.now().strftime("%Y-%m-%d %H%M%S")
    return Path(shutil.make_archive(str(name), "zip", root_dir=str(SAVES_DIR)))


def is_game_folder(folder):
    return (Path(folder) / VERSION_FILE).exists() and (Path(folder) / "FactoryGame").is_dir()


def acf_for(folder):
    """Steam's appmanifest for a game folder inside <library>\\steamapps\\common\\, or None."""
    folder = Path(folder)
    if folder.parent.name.lower() == "common":
        acf = folder.parent.parent / f"appmanifest_{APP_ID}.acf"
        if acf.exists():
            return acf
    return None


def steam_update_queued(acf):
    """True if Steam has a game update waiting (it would undo the change if it runs)."""
    try:
        text = Path(acf).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    def field(name):
        m = re.search(rf'"{name}"\s+"(\d+)"', text)
        return int(m.group(1)) if m else 0
    target, current = field("TargetBuildID"), field("buildid")
    return bool(target and target != current) or bool(field("StateFlags") & 2)


def running(names):
    try:
        out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.lower()
    except OSError:
        return False
    return any(f'"{n.lower()}"' in out for n in names)


def installed_mods(game):
    """{mod reference: version} for mods in the game's Mods folder (including GameFeatures)."""
    mods = {}
    root = Path(game) / "FactoryGame" / "Mods"
    if not root.exists():
        return mods
    for up in list(root.glob("*/*.uplugin")) + list(root.glob("GameFeatures/*/*.uplugin")):
        if up.parent.name == up.stem:
            try:
                mods[up.stem] = json.loads(up.read_text(encoding="utf-8-sig")).get("VersionName", "?")
            except (OSError, ValueError):
                mods[up.stem] = "?"
    return mods


# ---------------------------------------------------------------- version ranges (semver subset)
def parse_ver(s):
    s = str(s).strip().lstrip("vV=")
    core, _, pre = s.partition("-")
    core = core.split("+")[0]
    nums = []
    for part in core.split(".")[:3]:
        nums.append(int(part) if part.isdigit() else 0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums), pre


def ver_key(s):
    nums, pre = parse_ver(s)
    return nums, 0 if pre else 1, pre


def _cmp(a, b):
    ka, kb = ver_key(a), ver_key(b)
    return (ka > kb) - (ka < kb)


def satisfies(version, cond):
    """True if `version` is within `cond` (e.g. '>=1.2.3', '^3.12.0', '~1.0', '2026.3.12', '>=1 <2', 'a || b')."""
    cond = (cond or "").strip()
    if cond in ("", "*", "x", "latest"):
        return True
    for alt in cond.split("||"):
        tokens = re.findall(r"(>=|<=|>|<|=|\^|~)?\s*([0-9xX*][0-9A-Za-z.\-+*]*)", alt)
        if tokens and all(_check(version, op, v) for op, v in tokens):
            return True
    return False


def _check(version, op, v):
    if any(c in v for c in "xX*"):   # wildcard like 3.x
        fixed = [p for p in v.split(".") if p not in ("x", "X", "*")]
        return list(parse_ver(version)[0][:len(fixed)]) == [int(p) for p in fixed if p.isdigit()]
    c = _cmp(version, v)
    if op == ">=":
        return c >= 0
    if op == ">":
        return c > 0
    if op == "<=":
        return c <= 0
    if op == "<":
        return c < 0
    (ma, mi, pa), _ = parse_ver(v)
    if op == "^":
        upper = (ma + 1, 0, 0) if ma else ((0, mi + 1, 0) if mi else (0, 0, pa + 1))
    elif op == "~":
        upper = (ma, mi + 1, 0)
    else:                             # '=' or a bare version means exactly that version
        return c == 0
    return c >= 0 and parse_ver(version)[0] < upper


# ---------------------------------------------------------------- ficsit.app lookups
class ModDatabase:
    """Reads mod versions from the public ficsit.app API (no login, nothing about you is sent)."""

    def __init__(self):
        self.cache = {}

    def _query(self, query):
        req = urllib.request.Request(FICSIT_API, data=json.dumps({"query": query}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
        if data.get("errors"):
            raise RuntimeError(data["errors"][0].get("message", "ficsit.app error"))
        return data["data"]

    def versions(self, ref):
        """List of versions for a mod reference (newest first), or None if it isn't on ficsit.app."""
        if ref in self.cache:
            return self.cache[ref]
        if not re.fullmatch(r"[A-Za-z0-9_]+", ref) or ref in NOT_MODS:
            self.cache[ref] = None
            return None
        out = []
        for page in range(10):
            q = ('{ getModByReference(modReference:%s){ versions(filter:{limit:100, offset:%d, '
                 'order_by: created_at, order: desc}){ version game_version targets{ targetName } '
                 'dependencies{ mod_id condition optional } } } }' % (json.dumps(ref), page * 100))
            mod = self._query(q).get("getModByReference")
            if mod is None:
                self.cache[ref] = None
                return None
            batch = mod.get("versions") or []
            out.extend(batch)
            if len(batch) < 100:
                break
        self.cache[ref] = out
        return out


def fits_build(v, build, target):
    targets = {t.get("targetName") for t in (v.get("targets") or [])}
    return (target in targets or not targets) and satisfies(f"{build}.0.0", v.get("game_version") or "")


def resolve(db, roots, build, target="Windows", progress=None):
    """Picks, for every mod in `roots` and everything they need, the newest version that supports
    game `build` and agrees with what the other picked versions ask for.
    Returns (chosen {ref: version}, problems {ref: reason})."""
    roots = set(roots)
    needed, constraints, chosen, problems = set(roots), {}, {}, {}

    def ok_versions(ref, conds):
        vs = db.versions(ref)
        if vs is None:
            return None
        return [v for v in vs if fits_build(v, build, target)
                and all(satisfies(v["version"], c) for c in conds)]

    for _ in range(40):
        changed = False
        for ref in sorted(needed):
            if progress:
                progress(ref)
            conds = list(constraints.get(ref, {}).values())
            cands = ok_versions(ref, conds)
            if cands is None:
                problems[ref] = "Not on ficsit.app - left as it is"
                chosen.pop(ref, None)
                continue
            if not cands:
                anyb = ok_versions(ref, [])
                problems[ref] = ("No version supports this game build" if not anyb else
                                 "Other mods need a version that doesn't support this build: "
                                 + ", ".join(f"{k} wants {c}" for k, c in constraints[ref].items()))
                chosen.pop(ref, None)
                continue
            problems.pop(ref, None)

            def deps_possible(v):   # one step look-ahead: every required dependency has a usable version
                for d in v.get("dependencies") or []:
                    if d.get("optional") or d["mod_id"] in NOT_MODS:
                        continue
                    dv = ok_versions(d["mod_id"], [d.get("condition") or ""])
                    if dv is not None and not dv:
                        return False
                return True

            cands.sort(key=lambda v: ver_key(v["version"]), reverse=True)
            best = next((v for v in cands if deps_possible(v)), cands[0])
            if chosen.get(ref) is not best:
                chosen[ref], changed = best, True

        new_needed, new_constraints = set(roots), {}
        for ref, v in chosen.items():
            for d in v.get("dependencies") or []:
                dep = d["mod_id"]
                if dep in NOT_MODS:
                    continue
                new_constraints.setdefault(dep, {})[ref] = d.get("condition") or ""
                if not d.get("optional"):
                    new_needed.add(dep)
        if new_needed != needed or new_constraints != constraints:
            changed = True
        needed, constraints = new_needed, new_constraints
        chosen = {k: v for k, v in chosen.items() if k in needed}
        problems = {k: v for k, v in problems.items() if k in needed}
        if not changed:
            break
    return {k: v["version"] for k, v in chosen.items()}, problems


# ---------------------------------------------------------------- SMM settings
def _same_path(a, b):
    return os.path.normcase(os.path.normpath(str(a))) == os.path.normcase(os.path.normpath(str(b)))


def _load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _save_json(p, data):
    p = Path(p)
    shutil.copy2(p, p.with_name(p.name + ".bak"))
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")


def smm_available():
    return (FICSIT_DIR / "profiles.json").exists() and (FICSIT_DIR / "installations.json").exists()


def smm_profile_for(game):
    """Name of the SMM profile this game folder uses, or None.
    (installations.json can hold server passwords: only the path/profile fields are ever read.)"""
    try:
        inst = _load_json(FICSIT_DIR / "installations.json")
    except (OSError, ValueError):
        return None
    for i in inst.get("installations", []):
        if _same_path(i.get("path", ""), game):
            return i.get("profile")
    return None


def smm_profile_mods(game):
    """(profile name, {ref: entry}) of the SMM profile this game uses."""
    try:
        profiles = _load_json(FICSIT_DIR / "profiles.json")
    except (OSError, ValueError):
        return None, {}
    name = smm_profile_for(game) or profiles.get("selected_profile") or "Default"
    return name, dict(profiles.get("profiles", {}).get(name, {}).get("mods", {}))


def smm_write_pinned_profile(game, profile_name, base_name, pinned, unresolved):
    """Creates/overwrites `profile_name` with every mod in `pinned` locked to that exact version, and
    switches this game folder to it. Mods in `unresolved` are copied from the base profile but turned off
    (not-on-ficsit.app mods keep their setting). The base profile itself is not changed."""
    prof_file, inst_file = FICSIT_DIR / "profiles.json", FICSIT_DIR / "installations.json"
    profiles, inst = _load_json(prof_file), _load_json(inst_file)
    base = profiles.get("profiles", {}).get(base_name, {})
    mods = {}
    for ref, why in unresolved.items():
        if ref in base.get("mods", {}):
            entry = dict(base["mods"][ref])
            if not why.startswith("Not on ficsit.app"):
                entry["enabled"] = False
            mods[ref] = entry
    for ref, ver in pinned.items():
        mods[ref] = {"version": f"={ver}", "enabled": True}
    profiles.setdefault("profiles", {})[profile_name] = {
        "name": profile_name, "mods": mods,
        "required_targets": base.get("required_targets") or ["Windows"]}
    profiles["selected_profile"] = profile_name
    found = False
    for i in inst.setdefault("installations", []):
        if _same_path(i.get("path", ""), game):
            i["profile"], found = profile_name, True
    if not found:
        inst["installations"].append({"path": str(game), "profile": profile_name, "vanilla": False})
        inst["selected_installation"] = str(game)
    _save_json(prof_file, profiles)
    _save_json(inst_file, inst)


def smm_switch_profile(game, name):
    profiles, inst = _load_json(FICSIT_DIR / "profiles.json"), _load_json(FICSIT_DIR / "installations.json")
    if name not in profiles.get("profiles", {}):
        return False
    for i in inst.get("installations", []):
        if _same_path(i.get("path", ""), game):
            i["profile"] = name
    profiles["selected_profile"] = name
    _save_json(FICSIT_DIR / "profiles.json", profiles)
    _save_json(FICSIT_DIR / "installations.json", inst)
    return True


# ---------------------------------------------------------------- UI
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} {APP_VERSION}  (unofficial)")
        ico = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "icon.ico"   # bundled in the .exe
        if ico.exists():
            try:
                self.iconbitmap(default=str(ico))   # this window and its dialogs
            except tk.TclError:
                pass
        # fit the screen: leave room for the taskbar and the title bar
        h = max(520, min(800, self.winfo_screenheight() - 100))
        self.geometry(f"900x{h}+30+10")
        self.minsize(780, 520)
        self.steam = steam_path()
        self.game, self.acf = find_game(self.steam) if self.steam else (None, None)
        saved = load_settings().get("game_folder")
        if saved and is_game_folder(saved):
            self.game, self.acf = Path(saved), acf_for(saved)
        self.depot_dir = (self.steam / "steamapps" / "content" / f"app_{APP_ID}" / f"depot_{DEPOT_ID}") if self.steam else None
        self.busy = False
        self.current_build = None
        self.resolved = None    # (build, base profile, pinned, problems)
        self._build_ui()
        self.refresh()

    # ---- layout
    def _build_ui(self):
        BG, CARD, LINE = "#eceff3", "#ffffff", "#d5dae1"
        INK, MUTED = "#1f2328", "#5b6470"
        ORANGE, ORANGE_HI, ORANGE_OFF = "#f59a23", "#ffb04d", "#f6d9b0"
        HEADER = "#22262d"
        base = ("Segoe UI", 10)

        self.configure(bg=BG)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", font=base, background=CARD, foreground=INK, bordercolor=LINE,
                        lightcolor=CARD, darkcolor=CARD, focuscolor=ORANGE)
        style.configure("TFrame", background=CARD)
        style.configure("Outer.TFrame", background=BG)
        style.configure("TLabel", background=CARD, foreground=INK)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Foot.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Head.TLabel", font=("Segoe UI Semibold", 12))
        style.configure("Warn.TLabel", foreground="#b00020")
        style.configure("TLabelframe", background=CARD, bordercolor=LINE, relief="solid", borderwidth=1)
        style.configure("TLabelframe.Label", background=CARD, foreground=INK, font=("Segoe UI Semibold", 11))
        style.configure("TButton", background="#e4e8ee", foreground=INK, borderwidth=0, padding=(10, 5),
                        focuscolor="#e4e8ee")
        style.map("TButton", background=[("disabled", "#eef0f3"), ("active", "#d6dbe3")],
                  foreground=[("disabled", "#a0a7b0")])
        style.configure("Accent.TButton", background=ORANGE, foreground="#1b1b1b", padding=(12, 6),
                        font=("Segoe UI Semibold", 10), focuscolor=ORANGE)
        style.map("Accent.TButton", background=[("disabled", ORANGE_OFF), ("active", ORANGE_HI)],
                  foreground=[("disabled", "#8c7a63")])
        style.configure("TCombobox", fieldbackground=CARD, background=CARD, arrowcolor=INK, padding=4)
        style.map("TCombobox", fieldbackground=[("readonly", CARD)], selectbackground=[("readonly", CARD)],
                  selectforeground=[("readonly", INK)])
        style.configure("TEntry", fieldbackground=CARD, padding=4)
        style.configure("Horizontal.TProgressbar", troughcolor="#e6e9ee", background=ORANGE, bordercolor="#e6e9ee",
                        lightcolor=ORANGE, darkcolor=ORANGE, thickness=8)
        style.configure("Treeview", background=CARD, fieldbackground=CARD, rowheight=24, borderwidth=0)
        style.configure("Treeview.Heading", background="#f2f4f7", foreground=MUTED, relief="flat",
                        font=("Segoe UI Semibold", 9))
        style.map("Treeview", background=[("selected", "#fde7c7")], foreground=[("selected", INK)])
        style.configure("Vertical.TScrollbar", background="#dfe3e9", troughcolor=CARD, bordercolor=CARD,
                        arrowcolor=MUTED)

        # header: icon, name and what it does
        head = tk.Frame(self, bg=HEADER, height=84)
        head.pack(fill="x")
        head.pack_propagate(False)
        png = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "icon.png"
        try:
            self._logo = tk.PhotoImage(file=str(png)).subsample(5)   # 256 px -> about 52 px
            tk.Label(head, image=self._logo, bg=HEADER).pack(side="left", padx=(16, 12))
        except tk.TclError:
            pass
        names = tk.Frame(head, bg=HEADER)
        names.pack(side="left", fill="y", pady=(14, 10))
        tk.Label(names, text=APP_NAME, bg=HEADER, fg="white", font=("Segoe UI Semibold", 16)).pack(anchor="w")
        tk.Label(names, text="Roll your game back to a build your mods still support", bg=HEADER, fg="#b9c0ca",
                 font=("Segoe UI", 10)).pack(anchor="w")
        tk.Label(head, text=f"v{APP_VERSION}  ·  unofficial", bg="#323842", fg="#d6dbe2", padx=10, pady=3,
                 font=("Segoe UI", 9)).pack(side="right", padx=16)
        tk.Frame(self, bg=ORANGE, height=3).pack(fill="x")

        body = ttk.Frame(self, style="Outer.TFrame")
        body.pack(fill="both", expand=True, padx=12, pady=(8, 0))
        pad = {"pady": 4}

        info = ttk.LabelFrame(body, text=" Your game ", padding=(10, 4, 10, 6))
        info.pack(fill="x", **pad)
        grow = ttk.Frame(info)
        grow.pack(fill="x")
        ttk.Button(grow, text="Choose game folder...", command=self.choose_folder).pack(side="right")
        ttk.Button(grow, text="Back up saves", command=self.backup_now).pack(side="right", padx=8)
        left = ttk.Frame(grow)
        left.pack(side="left", fill="x", expand=True)
        self.lbl_build = ttk.Label(left, text="", style="Head.TLabel")
        self.lbl_build.pack(anchor="w")
        self.lbl_game = ttk.Label(left, text="", style="Muted.TLabel", wraplength=520, justify="left")
        self.lbl_game.pack(anchor="w")
        self.lbl_queue = ttk.Label(info, text="", style="Warn.TLabel", wraplength=820, justify="left")
        self.lbl_queue.pack(anchor="w")

        sw = ttk.LabelFrame(body, text=" Change game version ", padding=(10, 4, 10, 8))
        sw.pack(fill="x", **pad)
        row = ttk.Frame(sw)
        row.pack(fill="x", pady=(0, 6))
        ttk.Label(row, text="Version").pack(side="left")
        self.cmb = ttk.Combobox(row, state="readonly", width=72,
                                values=[p["label"] for p in PRESETS] + [CUSTOM_LABEL, LATEST_LABEL])
        self.cmb.current(0)
        self.cmb.pack(side="left", padx=10)
        self.cmb.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.custom_row = ttk.Frame(sw)
        ttk.Label(self.custom_row, text="Manifest ID").pack(side="left")
        self.ent_manifest = ttk.Entry(self.custom_row, width=24)
        self.ent_manifest.pack(side="left", padx=10)
        ttk.Label(self.custom_row, text="from steamdb.info/depot/526871/manifests", style="Muted.TLabel").pack(side="left")

        self.btns = ttk.Frame(sw)
        self.btns.pack(fill="x", pady=2)
        self.btn_dl = ttk.Button(self.btns, text="1. Download", style="Accent.TButton", command=self.download)
        self.btn_dl.pack(side="left")
        self.btn_inst = ttk.Button(self.btns, text="2. Install", style="Accent.TButton", command=self.install)
        self.btn_inst.pack(side="left", padx=8)
        self.btn_upd = ttk.Button(self.btns, text="3. Stop Steam auto-updating", style="Accent.TButton",
                                  command=self.set_update_on_launch)
        self.btn_upd.pack(side="left")
        self.btn_lnk = ttk.Button(self.btns, text="Desktop shortcut", command=self.desktop_shortcut)
        self.btn_lnk.pack(side="left", padx=8)
        self.btn_clean = ttk.Button(self.btns, text="Delete download", command=self.delete_download)
        self.btn_clean.pack(side="right")

        self.lbl_status = ttk.Label(sw, text="", style="Muted.TLabel", wraplength=820, justify="left")
        self.lbl_status.pack(anchor="w", pady=(6, 4))
        self.prog = ttk.Progressbar(sw, mode="determinate", maximum=100)
        self.prog.pack(fill="x")

        mods = ttk.LabelFrame(body, text=" 4. Mods (Satisfactory Mod Manager) ", padding=(10, 4, 10, 8))
        mods.pack(fill="both", expand=True, **pad)
        top = ttk.Frame(mods)
        top.pack(fill="x", pady=(0, 4))
        self.btn_find = ttk.Button(top, text="Find mod versions for my build", style="Accent.TButton",
                                   command=self.find_mods)
        self.btn_find.pack(side="left")
        self.btn_prof = ttk.Button(top, text="Create SMM profile", style="Accent.TButton", command=self.make_profile,
                                   state="disabled")
        self.btn_prof.pack(side="left", padx=8)
        self.lbl_mods = ttk.Label(mods, text="", wraplength=820, justify="left")
        self.lbl_mods.pack(anchor="w", pady=(0, 4))
        cols = ("mod", "you", "pick", "status")
        frame = tk.Frame(mods, bg=LINE, padx=1, pady=1)   # thin border around the list
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=cols, show="headings", height=5)
        for c, w, t in zip(cols, (200, 110, 110, 360), ("Mod", "You have", "For this build", "")):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.tag_configure("bad", foreground="#b00020")
        self.tree.tag_configure("chg", foreground="#9a5b00")
        self.tree.tag_configure("ok", foreground="#1b7a1b")

        foot = ttk.Frame(self, style="Outer.TFrame")
        foot.pack(fill="x", padx=14, pady=(2, 6))
        ttk.Label(foot, text="Unofficial tool. Not made by Coffee Stain Studios, ficsit.app or any mod author.",
                  style="Foot.TLabel").pack(side="left")
        ttk.Label(foot, text="by Mattrx56  ·  built with Claude", style="Foot.TLabel").pack(side="right")

    # ---- helpers
    def choice(self):
        """{'label','build','manifest','size_gb'}; manifest None = latest; build None = unknown (custom)."""
        label = self.cmb.get()
        if label == LATEST_LABEL:
            return {"label": label, "build": None, "manifest": None, "size_gb": None}
        if label == CUSTOM_LABEL:
            m = self.ent_manifest.get().strip()
            return {"label": label, "build": None, "manifest": m if re.fullmatch(r"\d{10,20}", m) else "",
                    "size_gb": None}
        return next(p for p in PRESETS if p["label"] == label)

    def status(self, text):
        self.lbl_status.config(text=text)

    def refresh(self):
        if self.game:
            self.lbl_game.config(text=f"Game folder: {self.game}")
        elif not self.steam:
            self.lbl_game.config(text="Steam was not found on this PC. This tool only works with the Steam version. "
                                      "If Steam is installed, click 'Choose game folder...'.")
        elif not self.game:
            self.lbl_game.config(text=f"Steam: {self.steam}\nSatisfactory wasn't found in your Steam libraries. "
                                      "Click 'Choose game folder...' to pick it.")
        else:
            self.lbl_game.config(text=f"Game folder: {self.game}")
        b, gv = read_build(self.game) if self.game else (None, None)
        self.current_build = b
        self.lbl_build.config(text=f"Installed: version {gv}, build {b}" if b else "Installed build: unknown")
        self.lbl_queue.config(text=("Steam has a game update queued. If it runs, it undoes the change. In Steam, open "
                                    "Downloads, pause Satisfactory and remove it from the queue (the X)."
                                    if self.acf and steam_update_queued(self.acf) else ""))

        c = self.choice()
        latest = c["label"] == LATEST_LABEL
        if c["label"] == CUSTOM_LABEL:
            self.custom_row.pack(fill="x", padx=8, pady=(0, 4), before=self.btns)
        else:
            self.custom_row.pack_forget()
        if not self.busy:
            self.btn_dl.config(state="normal" if (self.game and not latest) else "disabled")
            self.btn_inst.config(text="Go back to latest (Steam verify)" if latest else "2. Install",
                                 state="normal" if self.game else "disabled")
            self.btn_upd.config(state="normal" if (self.acf and not latest) else "disabled")
            self.btn_find.config(state="normal" if (self.game and b) else "disabled")
            self.btn_lnk.config(state="normal" if self.game else "disabled")
        if self.busy:
            return
        if latest:
            self.status("Going back to the latest version uses Steam's 'Verify integrity of game files'.")
            return
        if c["build"] and b == c["build"]:
            self.status(f"You're already on build {b}. Next: step 4 below to match your mods.")
            return
        db, _ = read_build(self.depot_dir) if self.depot_dir else (None, None)
        if db and (db == c["build"] or (c["build"] is None and db != b)):
            self.status(f"Build {db} is downloaded. Close Satisfactory (Steam can stay open), then click '2. Install'.")
        elif db and db == b:
            self.status(f"The download folder holds build {db}, which you already have installed.")
        elif db:
            self.status(f"A different build ({db}) is in the download folder. Click '1. Download' to get the one you picked.")
        else:
            self.status("Click '1. Download' to get this version from Steam.")

    # ---- 1. download through Steam's console
    def download(self):
        c = self.choice()
        if not c["manifest"]:
            messagebox.showerror("Manifest ID", "Enter a manifest ID (a long number) from\n"
                                                "steamdb.info/depot/526871/manifests")
            return
        cmd = f"download_depot {APP_ID} {DEPOT_ID} {c['manifest']}"
        self.clipboard_clear()
        self.clipboard_append(cmd)
        self.update()
        try:
            os.startfile("steam://open/console")
        except OSError:
            pass
        messagebox.showinfo("Download in Steam",
                            "Steam's console is opening.\n\n"
                            "1. Click the box at the bottom of Steam's Console tab.\n"
                            "2. Press Ctrl+V to paste (already copied), then Enter:\n\n"
                            f"     {cmd}\n\n"
                            "It's about 28 GB and Steam shows no progress bar. This app watches the "
                            "download and tells you when it's done. Leave Steam open.\n\n"
                            "If the console tab doesn't open, paste this into your browser's address bar: "
                            "steam://open/console")
        self.busy = True
        self.btn_dl.config(state="disabled")
        try:   # only look at console log lines written after this click
            self._log_start = (self.steam / "logs" / "console_log.txt").stat().st_size
        except OSError:
            self._log_start = 0
        if c["size_gb"]:
            self.prog.config(mode="determinate", value=0)
        else:
            self.prog.config(mode="indeterminate")
            self.prog.start(50)
        self._watch_download(c["build"], c["size_gb"], -1)

    @staticmethod
    def _folder_size(p):
        total = 0
        for root, _, files in os.walk(p):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
        return total

    def _watch_download(self, want, size_gb, last_size, stable=0):
        log = self.steam / "logs" / "console_log.txt"
        done = False
        try:
            with open(log, "rb") as fh:
                fh.seek(self._log_start if log.stat().st_size >= self._log_start else 0)
                tail = fh.read().decode("utf-8", errors="ignore")
            done = f"depot_{DEPOT_ID}" in tail and "Depot download complete" in tail
        except OSError:
            pass
        size = self._folder_size(self.depot_dir) if self.depot_dir.exists() else 0
        stable = stable + 1 if (size == last_size and size > 0) else 0
        gb = size / 1024 ** 3
        if size_gb:
            self.prog.config(value=min(99, gb / size_gb * 100))
        if done or stable >= 12:   # Steam's log says done, or no growth for 2 minutes
            b, _ = read_build(self.depot_dir)
            self.busy = False
            self.prog.stop()
            self.prog.config(mode="determinate", value=100 if b and (want is None or b == want) else 0)
            if b and (want is None or b == want):
                self.status(f"Download finished: build {b} ({gb:.1f} GB). Close Satisfactory (Steam can stay "
                            "open), then click '2. Install'.")
            else:
                self.status(f"Download stopped at {gb:.1f} GB and the files are build {b}, not {want}. "
                            "If Steam is still downloading, click '1. Download' again to keep watching. If Steam's "
                            "console showed an error, check the manifest ID.")
            self.refresh()
            return
        self.status(f"Downloading in Steam... {gb:.1f} GB so far. Leave Steam open.")
        self.after(10000, self._watch_download, want, size_gb, size, stable)

    # ---- 2. install (copy over the game folder)
    def install(self):
        c = self.choice()
        if c["label"] == LATEST_LABEL:
            if not messagebox.askyesno("Go back to latest",
                                       "Steam will check the game files and download the latest version.\n"
                                       "Your mods stay installed but may not work on the latest build.\n\nContinue?"):
                return
            if smm_available() and not running(SMM_PROCESSES):
                prof = smm_profile_for(self.game)
                if prof and prof.startswith("Build ") and messagebox.askyesno(
                        "SMM profile", f"Satisfactory Mod Manager uses the profile '{prof}' that this app made.\n"
                                       "Switch it back to 'Default'?"):
                    try:
                        smm_switch_profile(self.game, "Default")
                    except (OSError, ValueError):
                        pass
            os.startfile(f"steam://validate/{APP_ID}")
            return
        if running(GAME_PROCESSES):
            messagebox.showwarning("Game is running", "Close Satisfactory first.")
            return
        b, _ = read_build(self.depot_dir) if self.depot_dir else (None, None)
        if not b or (c["build"] and b != c["build"]):
            messagebox.showerror("Not downloaded", f"The download folder has build {b}, not the one you picked.\n"
                                                   "Use '1. Download' first.")
            return
        if not messagebox.askyesno("Install", f"Copy build {b} over your game in\n{self.game}?\n\n"
                                              "Your mods and saves are not touched, and your saves are backed up "
                                              "first. Close Satisfactory Mod Manager first."):
            return
        z, err = self._backup()
        if err and not messagebox.askyesno("Backup failed", f"Couldn't back up your saves:\n{err}\n\n"
                                                            "Install anyway?"):
            self.refresh()
            return
        self._last_backup = z
        self.busy = True
        for w in (self.btn_dl, self.btn_inst, self.btn_upd, self.btn_clean):
            w.config(state="disabled")
        threading.Thread(target=self._copy, args=(Path(self.depot_dir), Path(self.game), b), daemon=True).start()

    def _copy(self, src, dst, build):
        files = [Path(r) / f for r, _, fs in os.walk(src) for f in fs]
        total = sum(f.stat().st_size for f in files) or 1
        done = 0
        try:
            for f in files:
                rel = f.relative_to(src)
                target = dst / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)
                done += f.stat().st_size
                self.after(0, self._progress, done, total, rel)
        except OSError as e:
            self.after(0, self._copy_done, False, str(e), build)
            return
        self.after(0, self._copy_done, True, "", build)

    def _progress(self, done, total, rel):
        self.prog.config(value=done / total * 100)
        self.status(f"Installing... {done / 1024 ** 3:.1f} of {total / 1024 ** 3:.1f} GB  ({rel.name})")

    def _copy_done(self, ok, err, build):
        self.busy = False
        for w in (self.btn_clean,):
            w.config(state="normal")
        self.refresh()
        if not ok:
            messagebox.showerror("Install failed", f"Copy failed:\n{err}\n\nUse Steam's 'Verify integrity' to repair.")
        elif self.current_build == build:
            z = getattr(self, "_last_backup", None)
            messagebox.showinfo("Done", f"Your game is now build {build}.\n\n"
                                        + (f"Your saves were backed up to\n{z}\n\n" if z else "")
                                        +
                                        "Next: click '3. Stop Steam auto-updating' (needs Steam closed), then step 4 "
                                        "for your mods.\n\nDon't use 'Verify integrity of game files' while you want to "
                                        "stay on this version: it puts the latest version back.")
        else:
            messagebox.showwarning("Check", f"Copy finished but the game reports build {self.current_build}.")

    # ---- 3. Steam update setting
    def set_update_on_launch(self):
        if running(("steam.exe",)):
            messagebox.showinfo("Close Steam", "Steam must be fully closed for this (Steam menu > Exit).\n"
                                               "Then click this button again.")
            return
        text = self.acf.read_text(encoding="utf-8", errors="ignore")
        new, n = re.subn(r'("AutoUpdateBehavior"\s+)"\d+"', r'\g<1>"1"', text)
        if n == 0:
            new = re.sub(r'("StateFlags"\s+"\d+")', r'\1\n\t"AutoUpdateBehavior"\t\t"1"', text, count=1)
        shutil.copy2(self.acf, str(self.acf) + ".bak")
        self.acf.write_text(new, encoding="utf-8")
        messagebox.showinfo("Done", "Steam is now set to update Satisfactory only when you launch it.\n\n"
                                    "When a NEW game patch comes out, Steam may still queue it. If you see "
                                    "Satisfactory in Steam's Downloads, pause it and remove it from the queue.\n\n"
                                    "You can start Steam again.")
        self.refresh()

    # ---- save backups
    def _backup(self):
        """Backs up saves; returns (zip path or None, error text or None)."""
        self.config(cursor="watch")
        self.status("Backing up your saves...")
        self.update()
        try:
            return backup_saves(), None
        except (OSError, ValueError) as e:
            return None, str(e)
        finally:
            self.config(cursor="")

    def backup_now(self):
        z, err = self._backup()
        self.refresh()
        if err:
            messagebox.showerror("Backup failed", f"Couldn't back up your saves:\n{err}")
        elif z:
            messagebox.showinfo("Saves backed up", f"All your saves are backed up to\n{z}\n\nTo restore one, unzip it "
                                                   f"back into\n{SAVES_DIR}")
            try:
                os.startfile(z.parent)
            except OSError:
                pass
        else:
            messagebox.showinfo("No saves", f"No saves were found in\n{SAVES_DIR}")

    # ---- pick the game folder by hand (when Steam detection fails or finds the wrong copy)
    def choose_folder(self):
        folder = filedialog.askdirectory(title="Choose the Satisfactory game folder (the one with FactoryGameSteam.exe)",
                                         initialdir=str(self.game) if self.game else None)
        if not folder:
            return
        folder = Path(folder)
        if not is_game_folder(folder):
            messagebox.showerror("Not the game folder",
                                 f"{folder}\n\nThis doesn't look like the Satisfactory game folder. Pick the folder that "
                                 "has FactoryGameSteam.exe and the FactoryGame folder in it, usually\n"
                                 "...\\steamapps\\common\\Satisfactory")
            return
        acf = acf_for(folder)
        if not acf:
            if not messagebox.askyesno("Not in a Steam library",
                                       "This folder isn't inside a Steam library (...\\steamapps\\common\\), so the app "
                                       "can't change Steam's update setting for it. Downloading an older build still "
                                       "needs Steam.\n\nUse this folder anyway?"):
                return
        self.game, self.acf = folder, acf
        if not self.steam:
            self.steam = steam_path()
        save_settings(dict(load_settings(), game_folder=str(folder)))
        self.resolved = None
        self.btn_prof.config(state="disabled")
        self.tree.delete(*self.tree.get_children())
        self.lbl_mods.config(text="", style="TLabel")
        self.refresh()

    # ---- desktop shortcut straight to the game's exe
    def desktop_shortcut(self):
        exe = Path(self.game) / "FactoryGameSteam.exe"
        if not exe.exists():
            messagebox.showerror("Not found", f"Couldn't find {exe}")
            return
        script = ("$s = New-Object -ComObject WScript.Shell; "
                  "$p = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Satisfactory.lnk'; "
                  "$l = $s.CreateShortcut($p); $l.TargetPath = $env:SVC_TARGET; "
                  "$l.WorkingDirectory = $env:SVC_DIR; $l.IconLocation = $env:SVC_TARGET; $l.Save(); $p")
        env = dict(os.environ, SVC_TARGET=str(exe), SVC_DIR=str(self.game))
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           capture_output=True, text=True, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            messagebox.showerror("Failed", f"Couldn't make the shortcut:\n{r.stderr.strip()}")
            return
        messagebox.showinfo("Shortcut made", f"Made a 'Satisfactory' shortcut on your desktop that starts\n{exe}\n\n"
                                             "Use it instead of Steam's Play button, so Steam doesn't start a game "
                                             "update when you launch. Steam still needs to be running.")

    # ---- 4. mods
    def _roots(self):
        """Mods to keep: the enabled mods in this game's SMM profile, or the installed mods without SMM."""
        if smm_available():
            base, mods = smm_profile_mods(self.game)
            roots = [k for k, v in mods.items() if v.get("enabled", True)]
            if roots:
                return base, roots
        return None, list(installed_mods(self.game))

    def find_mods(self):
        if not self.current_build:
            return
        base, roots = self._roots()
        if not roots:
            messagebox.showinfo("No mods", "No mods were found in Satisfactory Mod Manager or the game's Mods folder.")
            return
        self.btn_find.config(state="disabled")
        self.btn_prof.config(state="disabled")
        self.lbl_mods.config(text=f"Looking up {len(roots)} mods on ficsit.app for build {self.current_build}...",
                             style="TLabel")
        build = self.current_build

        def work():
            try:
                pinned, problems = resolve(ModDatabase(), roots, build,
                                           progress=lambda r: self.after(0, self.lbl_mods.config,
                                                                         {"text": f"Checking {r}..."}))
                self.after(0, self._show_mods, build, base, roots, pinned, problems, None)
            except Exception as e:   # network or API error
                self.after(0, self._show_mods, build, base, roots, {}, {}, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _show_mods(self, build, base, roots, pinned, problems, err):
        self.btn_find.config(state="normal")
        self.tree.delete(*self.tree.get_children())
        if err:
            self.lbl_mods.config(text=f"Couldn't reach ficsit.app: {err}")
            return
        mine = installed_mods(self.game)
        rows = []
        for ref in set(pinned) | set(problems):
            have, pick = mine.get(ref), pinned.get(ref)
            if ref in problems:
                st, tag = problems[ref], ("chg" if problems[ref].startswith("Not on") else "bad")
            elif have == pick:
                st, tag = "OK", "ok"
            elif have:
                st, tag = f"SMM will switch to {pick}", "chg"
            else:
                st, tag = f"SMM will install {pick}", "chg"
            rows.append(({"bad": 0, "chg": 1, "ok": 2}[tag], ref.lower(), (ref, have or "-", pick or "-", st), tag))
        for _, _, values, tag in sorted(rows):
            self.tree.insert("", "end", values=values, tags=(tag,))
        bad = [r for r, why in problems.items() if not why.startswith("Not on")]
        warn = ""
        if smm_available():
            want = f"Build {build}"
            using = smm_profile_for(self.game)
            try:
                exists = want in _load_json(FICSIT_DIR / "profiles.json").get("profiles", {})
            except (OSError, ValueError):
                exists = False
            if exists and using and using != want:
                warn = (f"\nSatisfactory Mod Manager is using the profile '{using}' for this game, not '{want}'. "
                        f"In SMM, open the Profile dropdown and pick '{want}', then check again.")
        else:
            warn = "\nSatisfactory Mod Manager isn't set up, so a profile can't be made. Install these versions by hand."
        self.lbl_mods.config(text=(f"Build {build}: {len(pinned)} mods have a version for this build"
                                   + (f", {len(bad)} don't (they'll be turned off): {', '.join(sorted(bad))}" if bad else ".")
                                   + warn), style="Warn.TLabel" if warn else "TLabel")
        self.resolved = (build, base, pinned, problems)
        self.btn_prof.config(state="normal" if (smm_available() and pinned) else "disabled")

    def make_profile(self):
        if not self.resolved:
            return
        build, base, pinned, problems = self.resolved
        if running(SMM_PROCESSES):
            messagebox.showinfo("Close SMM", "Close Satisfactory Mod Manager first (also from the system tray), "
                                             "then click this button again.")
            return
        name = f"Build {build}"
        base = base or smm_profile_for(self.game) or "Default"
        if base == name:
            base = "Default"
        try:
            smm_write_pinned_profile(self.game, name, base, pinned, problems)
        except (OSError, ValueError) as e:
            messagebox.showerror("Failed", f"Couldn't update SMM's settings:\n{e}")
            return
        messagebox.showinfo("SMM profile ready",
                            f"Made the SMM profile '{name}' with {len(pinned)} mods locked to versions that support "
                            f"build {build}, and selected it for this game. Your profile '{base}' is unchanged.\n\n"
                            "Now:\n"
                            f"1. Open Satisfactory Mod Manager. In the Profile dropdown, pick '{name}' "
                            "(SMM sometimes keeps the old profile selected).\n"
                            "2. SMM should install those versions (progress bar at the bottom). If nothing "
                            "happens, click 'Mods off', wait a second, then 'Mods on'.\n"
                            "3. When it's done, click 'Find mod versions for my build' here again: everything "
                            "should be green.\n\n"
                            "Don't click 'Update' on mods in SMM while you stay on this build.")

    def delete_download(self):
        if not self.depot_dir or not self.depot_dir.exists():
            messagebox.showinfo("Nothing to delete", "There's no downloaded build.")
            return
        if messagebox.askyesno("Delete download", f"Delete the downloaded files in\n{self.depot_dir}?\n\n"
                                                  "Only do this after installing. Your game is not affected.\n"
                                                  "(Keeping it lets you switch back quickly if Steam updates the game.)"):
            shutil.rmtree(self.depot_dir, ignore_errors=True)
            self.refresh()


def selftest(lookup=False):
    s = steam_path()
    g, a = find_game(s) if s else (None, None)
    b = read_build(g) if g else None
    print("steam:", s, "| game:", g, "| build:", b, "| update queued:", steam_update_queued(a) if a else None)
    base, roots = (smm_profile_mods(g)[0], None) if (g and smm_available()) else (None, None)
    print("smm:", smm_available(), "| profile:", base, "| installed mods:", len(installed_mods(g)) if g else 0)
    assert satisfies("2026.3.28", "2026.3.28") and not satisfies("2026.4.2", "2026.3.28")
    assert satisfies("3.12.1", "^3.12.0") and not satisfies("4.0.0", "^3.12.0")
    assert satisfies("517554.0.0", ">=491125") and not satisfies("517554.0.0", ">=520140")
    assert satisfies("1.2.3", ">=1.0.0 <2.0.0") and satisfies("1.4.0", "~1.3 || ^1.4")
    print("version checks: ok")
    if lookup and g and b and b[0]:
        app_roots = [k for k, v in smm_profile_mods(g)[1].items() if v.get("enabled", True)] if smm_available() \
            else list(installed_mods(g))
        pinned, problems = resolve(ModDatabase(), app_roots, b[0])
        mine = installed_mods(g)
        print(f"lookup for build {b[0]}: {len(pinned)} pinned, {len(problems)} problems")
        for k in sorted(pinned, key=str.lower):
            print(f"  {k}: {pinned[k]}" + ("" if mine.get(k) == pinned[k] else f"   (installed {mine.get(k)})"))
        for k, why in sorted(problems.items()):
            print(f"  !! {k}: {why}")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest(lookup="--lookup" in sys.argv)
        sys.exit(0)
    try:   # own taskbar entry and icon, instead of Python's, when run from source
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SatisfactoryVersionChanger")
    except (AttributeError, OSError):
        pass
    App().mainloop()
