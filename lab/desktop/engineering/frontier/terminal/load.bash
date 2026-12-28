# Sourced in interactive Bash. Row 1 stays above the output scroll region.
stty -echo
rm -f finish traffic
: > input
printf '\033[2J\033[3J\033[2;26r\033[26;1H'
python3 -IS pump.py "$1" &
pump=$!
while IFS= read -r line && [[ $line != finish ]]; do
    printf '%s\n' "$line" >> input
    case "$line" in
        amber) swatch=$'\033[48;2;232;164;29m  \033[0m ' ;;
        teal)  swatch=$'\033[48;2;29;164;232m  \033[0m ' ;;
        *)     swatch= ;;
    esac
    printf '\0337\033[H\033[2K%s\033[1;38;2;103;231;179mBash received  %s\033[0m\0338' "$swatch" "$line"
done
: > finish
wait "$pump" && printf '\033[r\033[2J\033[HCOMPLETE\n'
stty echo
