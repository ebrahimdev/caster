# dmgbuild settings: the window people see when they open Caster's DMG.
# Used by scripts/build_app.sh as:  dmgbuild -s scripts/dmg_settings.py -D app=... Caster out.dmg
#
# No background picture on purpose: Finder places DMG backgrounds differently
# across macOS versions (badly on macOS 26), so the first-launch steps ship as a
# picture file that Finder previews right in the window and opens in Preview.
import os

app = defines.get("app", "dist/Caster.app")  # noqa: F821  (dmgbuild provides `defines`)
root = os.path.dirname(os.path.dirname(os.path.abspath(app)))
guide = os.path.join(root, "assets", "First time? Open me.png")

format = "UDZO"
filesystem = "HFS+"
files = [app, guide]
symlinks = {"Applications": "/Applications"}

window_rect = ((200, 140), (600, 460))
default_view = "icon-view"
show_status_bar = False
show_tab_view = False
show_toolbar = False
show_pathbar = False
show_sidebar = False
icon_size = 96
text_size = 13
show_icon_preview = True   # show the guide picture itself, not a generic PNG icon
icon_locations = {
    "Caster.app": (150, 110),
    "Applications": (450, 110),
    "First time? Open me.png": (300, 290),
}
