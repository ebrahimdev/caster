# dmgbuild settings: the window people see when they open Caster's DMG.
# Deliberately plain: Caster on the left, Applications on the right.
# (First-launch steps live on the GitHub page and in the release notes.)
# Used by scripts/build_app.sh as:  dmgbuild -s scripts/dmg_settings.py -D app=... Caster out.dmg
app = defines.get("app", "dist/Caster.app")  # noqa: F821  (dmgbuild provides `defines`)

format = "UDZO"
filesystem = "HFS+"
files = [app]
symlinks = {"Applications": "/Applications"}

window_rect = ((200, 160), (540, 320))
default_view = "icon-view"
show_status_bar = False
show_tab_view = False
show_toolbar = False
show_pathbar = False
show_sidebar = False
icon_size = 128
text_size = 13
icon_locations = {
    "Caster.app": (140, 140),
    "Applications": (400, 140),
}
