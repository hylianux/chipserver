#!/bin/sh
set -eu
export PULSE_SERVER=unix:/nonexistent          # no sound, ever
Xvfb :9 -screen 0 1280x860x24 -nolisten tcp >/dev/null 2>&1 &
sleep 1
DISPLAY=:9 chipserver-desktop --local >/tmp/app.log 2>&1 &
D=$HOME/.local/share/io.github.hylianux.chipserver
for i in $(seq 60); do [ -f "$D/port" ] && curl -s "127.0.0.1:$(cat "$D/port")/" | grep -q chipserver && break; sleep 1; done
U=127.0.0.1:$(cat "$D/port")
# first run: create the admin (local, so no setup code), then use that session
J=/tmp/cookies
echo "first run: $(curl -s "$U/web/me" | grep -o '"setup": *true' || echo 'no setup screen!')"
curl -s -c $J -X POST "$U/web/setup" -H 'content-type: application/json' \
    -d '{"name":"tester","password":"testpass123","confirm":"testpass123"}' >/dev/null
echo "signed in as: $(curl -s -b $J "$U/web/me" | grep -o '"user": *"[^"]*"')"
echo "server from: $(ps -eo args | grep -o '^[^ ]*/chipserver/chipserver/chipserver' | head -1)"
curl -s -b $J -X POST "$U/web/admin/sources/add" -H 'content-type: application/json' -H "origin: http://$U" \
    -d '{"path":"/music","label":"test"}' >/dev/null
sleep 3
for i in $(seq 120); do curl -s -b $J "$U/web/admin/scan" | grep -q '"running": *false' && break; sleep 2; done
echo "tunes: $(curl -s -b $J "$U/web/tracks?size=1" | grep -o '"total": *[0-9]*' | grep -o '[0-9]*$')"
for f in sid sc68 sap xm ahx hsc d00 v2m bp; do
    id=$(curl -s -b $J "$U/web/tracks?format=$f&size=1" | grep -o '"id": *"[^"]*"' | head -1 | cut -d'"' -f4)
    [ -n "$id" ] || { echo "$f: no track found"; continue; }
    curl -s -b $J -o "/tmp/$f.opus" "$U/rest/stream?v=1.16.1&c=t&id=$id"
    echo "$f: $(ffprobe -v error -show_entries format=duration -of csv=p=0 "/tmp/$f.opus" 2>&1) s"
done
