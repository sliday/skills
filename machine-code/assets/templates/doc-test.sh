#!/bin/bash
# Hostile text and hostile folders, through the load and save that the menus use. No window opens.
# Add a line for each bug you meet. After a change to load, text or save: plant a bug once and see this fail.
cd "$(dirname "$0")" || exit 1
A=$PWD/TITLE.app/Contents/MacOS/TITLE
T=$(mktemp -d "${TMPDIR:-/tmp}/TITLE.XXXXXX") || exit 1       # small files, macOS clears this folder by itself
n=0 bad=0
ok() { n=$((n + 1)); if [ "$2" != "$3" ]; then bad=$((bad + 1)); echo "FAIL $1: got '$2', want '$3'"; fi; }
sum() { shasum < "$1" 2>&1; }
same() {                                     # name, printf format: the file must come back byte for byte
  printf "$2" > "$T/in"; "$A" --copy "$T/in" "$T/out" > "$T/say" 2>&1; ok "$1 status" $? 0
  ok "$1" "$(sum "$T/out")" "$(sum "$T/in")"; rm -f "$T/out"
}
same empty ''
same plain 'one\ntwo\n'
same no-newline-at-end 'one\ntwo'
same crlf 'one\r\ntwo\r\n'
same mixed-line-ends 'one\r\ntwo\nthree\rfour\r\n'
same byte-order-mark '\357\273\277one\n'
same emoji 'a \360\237\221\251\342\200\215\360\237\232\200 b\n'
same combining 'e\314\201 \303\251\n'
same nul-byte 'a\000b\n'
same line-separators 'a\342\200\250b\342\200\251c\n'
yes 'a long line of text with an umlaut ü and a rocket 🚀' | head -n 100000 > "$T/big"
"$A" --copy "$T/big" "$T/out" > "$T/say"; ok 'big file' "$(sum "$T/out")" "$(sum "$T/big")"; rm -f "$T/big"

# half an emoji in the editor: the text around it must stay
printf 'before ' > "$T/in"; "$A" --edit "$T/in" "$T/out" > "$T/say" 2>&1; ok 'half an emoji, status' $? 0
hex() { od -An -tx1 | tr -d ' \n'; }
ok 'half an emoji' "$(hex < "$T/out")" "$(printf 'before typed\357\277\275 after' | hex)"

refuse() { "$A" --copy "$1" "$2" > "$T/say" 2>&1; ok "$3" "$? $(cat "$T/say")" "1 error $4"; }
printf 'caf\351\n' > "$T/latin1"
rm -f "$T/out"; refuse "$T/latin1" "$T/out" 'not UTF-8' 1001; ok 'not UTF-8, nothing written' "$(ls "$T/out" 2> /dev/null)" ''
refuse "$T" "$T/out" 'a folder' 1002
mkfifo "$T/pipe"; refuse "$T/pipe" "$T/out" 'a pipe' 1002
refuse "$T/none" "$T/out" 'no such file' 2

printf 'new\n' > "$T/in"
printf 'old\n' > "$T/ro"; chmod 444 "$T/ro"; refuse "$T/in" "$T/ro" 'read-only file' 13; ok 'read-only file, old text' "$(cat "$T/ro")" old
mkdir "$T/dir"; printf 'old\n' > "$T/dir/f"; chmod 555 "$T/dir"
refuse "$T/in" "$T/dir/f" 'read-only folder' 13; ok 'read-only folder, old text' "$(cat "$T/dir/f")" old
ok 'nothing left behind' "$(ls -A "$T/dir")" f; chmod 755 "$T/dir"

mkdir "$T/small"; printf 'old\n' > "$T/small/f"; head -c 5000 /dev/zero | tr '\0' x > "$T/in5"        # a disk that takes the first bytes only
(trap '' XFSZ; ulimit -f 4; "$A" --copy "$T/in5" "$T/small/f") > "$T/say" 2>&1; ok 'no room' "$? $(cat "$T/say")" '1 error 27'
ok 'no room, old text' "$(cat "$T/small/f")" old; ok 'no room, nothing left behind' "$(ls -A "$T/small")" f

printf 'old\n' > "$T/real"; chmod 640 "$T/real"; xattr -w local.test kept "$T/real"; ln -s real "$T/link"
"$A" --copy "$T/in" "$T/link" > "$T/say" 2>&1
ok 'link stays' "$(readlink "$T/link")" real; ok 'text behind the link' "$(cat "$T/real")" new
ok 'mode stays' "$(stat -f %Lp "$T/real")" 640; ok 'attribute stays' "$(xattr -p local.test "$T/real")" kept
rm -f "$T/out"; (umask 027; "$A" --copy "$T/in" "$T/out" > "$T/say" 2>&1); ok 'new file follows umask' "$(stat -f %Lp "$T/out")" 640
L=$(printf 'n%.0s' $(seq 250)); printf 'old\n' > "$T/$L"; "$A" --copy "$T/in" "$T/$L" > "$T/say" 2>&1; ok 'name of 250 bytes' "$? $(cat "$T/$L")" '0 new'
ln -s nowhere "$T/dead"; refuse "$T/in" "$T/dead" 'link to nothing' 2; ok 'link to nothing stays' "$(readlink "$T/dead")" nowhere
mkdir "$T/acl"; printf 'old\n' > "$T/acl/f"; chmod +a 'everyone deny delete' "$T/acl/f"
refuse "$T/in" "$T/acl/f" 'a file that forbids its delete' 13; ok 'the same, nothing left behind' "$(ls -A "$T/acl")$(cat "$T/acl/f")" fold; chmod -N "$T/acl/f"
cd "$T" && "$A" --copy in fresh > say 2>&1; ok 'relative name' "$? $(cat fresh)" '0 new'
echo "$((n - bad)) passed, $bad failed"
[ $bad = 0 ]
