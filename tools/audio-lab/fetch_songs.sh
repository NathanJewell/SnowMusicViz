#!/bin/bash
# Downloads the 32 Creative Commons test songs (CC-BY Kevin MacLeod / incompetech + CC netlabel releases
# on archive.org) into songs/, then cuts 90 s mono excerpts into wav/ (needs the venv, see README.md).
cd "$(dirname "$0")"; mkdir -p songs wav
for t in "Exit the Premises" "Basic Implosion" "Hitman" "Severe Tire Damage" "Volatile Reaction" "Local Forecast - Elevator" \
         "Gymnopedie No 1" "Dreamer" "Funkorama" "Ouroboros" "Movement Proposition" "Sneaky Snitch" "Pamgaea" "Club Diver" \
         "Darkling" "Raving Energy" "Electro Sketch" "Night Vigil" "Bossa Antigua" "Cool Vibes" "Industrial Cinematic" \
         "Breaktime" "Groove Grove" "Hep Cats" "Daily Beetle" "Big Rock"; do
  [ -f "songs/$t.mp3" ] || curl -sfL -o "songs/$t.mp3" "https://incompetech.com/music/royalty-free/mp3-royaltyfree/${t// /%20}.mp3" || echo "failed: $t"
done
get() { [ -f "songs/AO_${1:0:20}.mp3" ] || curl -sfL -o "songs/AO_${1:0:20}.mp3" "https://archive.org/download/$1/$2" || echo "failed: $1"; }
get Dee3-TheDnb-trax DNB7_vbr.mp3
get tkep017 tkep017-a1-blokone-gio_bleue.mp3
get rest033-kay_grove_-_brothers_ep rest033-05-kay_grove_-_brothers_pnfa_remix.mp3
get dig017_tromenia_ep dig017_02_blurix_-_tromonia.mp3
get ariesbeatschilltrap Aries_Beats_-_Chill_Trap.mp3
get Hfr011-mizukisLastChance-tacticalAssault AnOrisonOfSonmi451.mp3
./venv/bin/python excerpt.py songs wav
