"""The programs skydrop uses beyond Python and Pillow: what each one is for, and how to get it
on Debian, Ubuntu and Mint (apt), macOS (Homebrew) and Windows (winget).

The README's install instructions (Install > Programs skydrop uses) name every program here
with these packages, and every program the code looks for is here: tests/test_v450.py checks
both, so a feature that needs a new program can't ship without its install line.
"""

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

FEATURES = ("Pictures", "Read aloud", "Sound", "Desktop pop-ups", "Live stream", "GPS",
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


def packages(system):
    """The packages for one system ("linux", "macos" or "windows"), in the list's order:
    [(how, package)] with how apt, brew, cask, winget or web."""
    out = []
    for p in PROGRAMS:
        how = getattr(p, system)
        if how and how[1] and how not in out:
            out.append(how)
    return out
