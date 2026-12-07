"""The programs skydrop uses beyond Python and Pillow: what each one is for, and how to get it
on Debian, Ubuntu and Mint (apt), macOS (Homebrew) and Windows (winget).

The README's install instructions (Install > Programs skydrop uses) name every program here
with these packages, and every program the code looks for is here: tests/test_v450.py checks
both, so a feature that needs a new program can't ship without its install line.
"""

import sys
from collections import namedtuple

BUILT_IN = ("built in", "")        # part of the system
INSTALLERS = ("installers", "")    # skydrop's installers add it (skydrop.exe carries what it needs)


def apt(package):
    return ("apt", package)


def brew(formula):
    return ("brew", formula)


def cask(name):
    return ("cask", name)


def winget(package_id):
    return ("winget", package_id)


def web(address):
    return ("web", address)


# name: the program as the code looks for it (or the package, for Python's); feature: one of
# FEATURES; linux, macos, windows: how to get it there, or None where it isn't used.
Program = namedtuple("Program", "name feature linux macos windows")

FEATURES = ("Pictures", "Read aloud", "Sound", "Music", "Desktop pop-ups", "Live stream", "GPS",
            "skydrop --window", "Future radar")

PROGRAMS = (
    Program("kitty", "Pictures", apt("kitty"), cask("kitty"), None),
    Program("Ghostty", "Pictures", apt("ghostty"), cask("ghostty"), None),
    Program("Windows Terminal", "Pictures", None, None, winget("Microsoft.WindowsTerminal")),
    Program("piper", "Read aloud", INSTALLERS, INSTALLERS, INSTALLERS),
    Program("espeak-ng", "Read aloud", apt("espeak-ng"), brew("espeak-ng"), None),
    Program("pico2wave", "Read aloud", apt("libttspico-utils"), None, None),
    Program("text2wave", "Read aloud", apt("festival"), None, None),
    Program("spd-say", "Read aloud", apt("speech-dispatcher"), None, None),
    Program("say", "Read aloud", None, BUILT_IN, None),
    Program("Windows' voices", "Read aloud", None, None, BUILT_IN),
    Program("pw-play", "Sound", apt("pipewire-bin"), None, None),
    Program("paplay", "Sound", apt("pulseaudio-utils"), None, None),
    Program("aplay", "Sound", apt("alsa-utils"), None, None),
    Program("ffplay", "Sound", apt("ffmpeg"), brew("ffmpeg"), winget("Gyan.FFmpeg")),
    Program("afplay", "Sound", None, BUILT_IN, None),
    Program("winsound", "Sound", None, None, BUILT_IN),
    # the music plays with the first of these found here (music.ORDER), or the one Settings > Music names
    Program("Windows' own player", "Music", None, None, BUILT_IN),
    Program("mpv", "Music", apt("mpv"), brew("mpv"), winget("shinchiro.mpv")),
    Program("mpg123", "Music", apt("mpg123"), brew("mpg123"), None),
    Program("ffplay", "Music", apt("ffmpeg"), brew("ffmpeg"), winget("Gyan.FFmpeg")),
    Program("pw-play", "Music", apt("pipewire-bin"), None, None),       # with libsndfile 1.1 or later
    Program("paplay", "Music", apt("pulseaudio-utils"), None, None),    # the same
    Program("afplay", "Music", None, BUILT_IN, None),
    Program("notify-send", "Desktop pop-ups", apt("libnotify-bin"), None, None),
    Program("osascript", "Desktop pop-ups", None, BUILT_IN, None),
    Program("PowerShell", "Desktop pop-ups", None, None, BUILT_IN),
    Program("yt-dlp", "Live stream", web("https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"),
            brew("yt-dlp"), winget("yt-dlp.yt-dlp")),
    Program("deno", "Live stream", web("https://deno.land/install.sh"), brew("deno"), winget("DenoLand.Deno")),
    Program("mpv", "Live stream", apt("mpv"), brew("mpv"), winget("shinchiro.mpv")),
    Program("ffmpeg", "Live stream", apt("ffmpeg"), brew("ffmpeg"), winget("Gyan.FFmpeg")),
    Program("xdotool", "Live stream", apt("xdotool"), None, None),
    Program("gpsd", "GPS", apt("gpsd"), brew("gpsd"), None),
    Program("Windows location", "GPS", None, None, BUILT_IN),
    Program("tkinter", "skydrop --window", apt("python3-tk"), brew("python-tk"), None),
    Program("ImageTk", "skydrop --window", apt("python3-pil.imagetk"), INSTALLERS, None),
    Program("numpy", "Future radar", apt("python3-numpy"), INSTALLERS, INSTALLERS),   # the archive adds it too
)

# What the code also runs that every system has (fc-list: fontconfig, on every Linux desktop;
# mode: Windows' own, for a serial GPS): no install line needed.
SYSTEM = ("ps", "open", "xdg-open", "gio", "fc-list", "mode")
# Other names the code looks for, and the program above they belong to.
ALIASES = {"espeak": "espeak-ng", "powershell": "PowerShell", "pwsh": "PowerShell"}


def here():
    """This system as the list names it: "linux", "macos" or "windows"."""
    if sys.platform.startswith("win"):
        return "windows"
    return "macos" if sys.platform == "darwin" else "linux"


COMMANDS = {"apt": "sudo apt install {}", "brew": "brew install {}", "cask": "brew install --cask {}",
            "winget": "winget install {}"}


def web_command(address):
    """The command that installs a program from its own download, as the README gives it."""
    if address.endswith(".sh"):
        return f"curl -fsSL {address} | sh"
    name = address.rstrip("/").rsplit("/", 1)[-1]
    return f"sudo curl -L {address} -o /usr/local/bin/{name} && sudo chmod a+rx /usr/local/bin/{name}"


def install_command(name, system=None):
    """How to get one program on a system (this one unless named): "sudo apt install mpv", "brew
    install --cask kitty", "winget install shinchiro.mpv", its own download's command, or "run
    skydrop's installer again"; "" where it's built in, or isn't used."""
    name = ALIASES.get(name, name)
    for p in PROGRAMS:
        if p.name == name:
            how = getattr(p, system or here())
            if not how or how == BUILT_IN:
                return ""
            if how == INSTALLERS:
                return "run skydrop's installer again"
            if how[0] == "web":
                return web_command(how[1])
            return COMMANDS[how[0]].format(how[1])
    return ""


def packages(system):
    """The packages for one system ("linux", "macos" or "windows"), in the list's order:
    [(how, package)] with how apt, brew, cask, winget or web."""
    out = []
    for p in PROGRAMS:
        how = getattr(p, system)
        if how and how[1] and how not in out:
            out.append(how)
    return out
