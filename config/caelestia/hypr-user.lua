-- Correct Caelestia Lua Binds & Monitor Rules
hl.bind("SUPER + B", hl.dsp.exec_cmd("google-chrome-stable"))
hl.bind("PRINT", hl.dsp.exec_cmd("grim -g \"$(slurp)\" - | wl-copy"))
hl.bind("SUPER + PRINT", hl.dsp.exec_cmd("grim - | wl-copy"))

hl.config({
    monitor = "eDP-1, 1920x1080@144, 0x0, 1"
})
