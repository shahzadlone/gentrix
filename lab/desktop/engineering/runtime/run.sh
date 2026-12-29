#!/usr/bin/env bash
# run.sh STAGE RC8_CLI LLAMA_TAR_GZ QWEN_GGUF NEW_OUTPUT [case ...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
stage=$(realpath "${1:?native stage}")
gents=$(realpath "${2:?rc8 CLI}")
archive=$(realpath "${3:?llama.cpp b13740}")
model=$(realpath "${4:?Qwen2.5 0.5B Instruct Q4_K_M}")
mkdir "${5:?fresh output}"
out=$(realpath "$5")
shift 5
vt=$(realpath "${GHOSTTY_PREFIX:?staged usr}")
sha256sum -c - <<SUM
edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72  $gents
355228a8c582418ab85c38b286445d707b5067ad8a77f37fa129b237f1ea41d8  $archive
74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db  $model
SUM
lane() (
    if [[ $1 == cold ]]; then exec bash "$here/cold/run.sh" "$stage" "$out/cold"; fi
    case $1 in journey|before|after|pending|both|demand|guests|allocation|pressure|visible|fixed|dispatch|conversation|returning|checkpoint|scale) ;; *) exit 2;; esac
    mkdir "$out/$1" "$out/$1/images"
    work=$(mktemp -d "$stage/r.XXXX")
    trap 'rm -rf -- "$work"' EXIT
    cd "$work"
    mkdir ll node work
    case $1 in
        demand|guests|allocation|visible|fixed|returning|checkpoint|scale) ;;
        *) tar xzf "$archive" --strip-components=1 -C ll ;;
    esac
    if [[ $1 == journey ]]; then bash "$here/../frontier/phone/certs.sh" 127.0.0.1 phone tablet; fi
    env -i HOME="$work" XDG_RUNTIME_DIR="$work" TMPDIR="$work" LANG=C.UTF-8 PATH="$vt/bin:$PATH" \
        GENTS="$gents" GENTS_GUI="${GENTS_GUI:-}" PYTHONPATH="$vt/lib/python3.14/site-packages" PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-}" \
        NODE_EXTRA_CA_CERTS="$work/root.pem" unshare -Ucn --pid --fork --mount-proc --kill-child --keep-caps -- sh -ec '
        ip link set lo up
        exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
    ' isolated "${PHONE_PYTHON:?Playwright Python}" -Bu "$here/probe.py" "$stage" "$model" "$vt" "$out/$1" "$1" || {
        tail -n 15 runtime.log gents.log || :
        exit 1
    }
    if [[ $1 == both ]]; then
        GENTS="$gents" bash "$here/agentboot/run.sh" "$stage" "$work/disk" "$out/agentboot"
    fi
)
if (( !$# )); then set -- journey before after pending both cold demand; fi
jobs=()
for name; do lane "$name" > "$out/$name.log" 2>&1 & jobs+=("$!"); done
failed=0
i=0
for name; do
    if wait "${jobs[i]}" && [[ -s $out/$name/results.json ]] &&
        [[ $name != both || -s $out/agentboot/results.json ]]; then
        printf '%s passed\n' "$name"
        if [[ $name == both ]]; then printf 'agentboot passed\n'; fi
    else
        tail -60 "$out/$name.log"
        failed=1
    fi
    i=$((i+1))
done
(( failed == 0 ))
