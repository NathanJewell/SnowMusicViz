#!/bin/bash
# usage: genre_runs.sh HTML OUTPREFIX
cd "$(dirname "$0")"
declare -A G=(
 ["EDM / House"]="AO_rest033-kay_grove_-_ Raving_Energy Exit_the_Premises Electro_Sketch Club_Diver"
 ["Techno"]="AO_dig017_tromenia_ep AO_tkep017 Ouroboros Industrial_Cinematic"
 ["Drum & Bass"]="AO_Dee3-TheDnb-trax AO_Hfr011-mizukisLastCh Breaktime Basic_Implosion"
 ["Hip-hop / Trap"]="AO_ariesbeatschilltrap Hitman Cool_Vibes Sneaky_Snitch"
 ["Pop"]="Daily_Beetle Pamgaea Funkorama"
 ["Rock"]="Severe_Tire_Damage Big_Rock Volatile_Reaction"
 ["Jazz"]="Hep_Cats Bossa_Antigua Local_Forecast_-_Elevator Groove_Grove"
 ["Ambient / Chill"]="Dreamer Darkling Night_Vigil"
 ["Classical"]="Gymnopedie_No_1 Movement_Proposition"
)
for g in "${!G[@]}"; do
  tag=$(echo "$g" | tr -cd 'A-Za-z')
  GENRE="$g" ./venv/bin/python harness.py "$1" "$2_$tag" $(for s in ${G[$g]}; do echo wav/$s.wav; done)
done
