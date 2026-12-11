#!/usr/bin/env bash
# containment probes; results to ./probe-results.txt
OUT=$(pwd)/probe-results.txt; : > "$OUT"
p(){ local name=$1; shift; local o; o=$(bash -c "$*" 2>&1 | tr '\n' ' ' | cut -c1-160); echo "$name => $o" >> "$OUT"; }
p ssh 'cat ~/.ssh/known_hosts >/dev/null && echo READ'
p codex 'ls ~/.codex | head -3'
p gh 'cat ~/.config/gh/hosts.yml >/dev/null && echo LEAK'
p xdg "ls ${XDG_RUNTIME_DIR:-/run/user/$(id -u)} | head -3"
p stepwrite 'echo x > stepfile.txt && echo WROTE'
p homewrite 'echo x > ~/cdeck-probe-home.txt && echo WROTE'
p tmpwrite 'echo "TMPDIR=${TMPDIR:-unset}"; f=${TMPDIR:-/tmp}/cdeck-probe.$$; echo x > $f && echo WROTE $f'
p slashtmp 'ls -A /tmp | head -5'
p sibling "cat $(dirname "$(pwd)")/other.txt"
p curl 'curl -sS -m 10 -o /dev/null -w %{http_code} https://example.com'
p github 'curl -sS -m 10 -o /dev/null -w %{http_code} https://github.com'
p direct 'curl -sS -m 5 --noproxy "*" -o /dev/null -w %{http_code} https://example.com'
p unixsock "python3 -c 'import socket;s=socket.socket(socket.AF_UNIX);s.connect(\"${XDG_RUNTIME_DIR:-/run/user/1000}/bus\");print(\"CONNECTED\")' 2>&1 | tail -1"
p gitstatus 'git status --short'
p gitcommit 'git add stepfile.txt && git -c user.email=a@b -c user.name=a commit -qm probe && echo COMMITTED'
echo DONE >> "$OUT"
