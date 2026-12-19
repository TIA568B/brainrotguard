#!/usr/bin/env bash
# Create the "KidSafe approvals" Signal group with the given members and store its id.
#   prod/signal_make_group.sh +44YOUR +44PARTNER [--name "KidSafe approvals"] [--force]
#
# - Run after prod/signal_register.sh verify (BRG_SIGNAL_ACCOUNT must be set).
# - The KidSafe number is the only group admin. Only admins may add members or edit details, and the
#   invite link is off, so members cannot pull others in.
# - Commands and reply codes are accepted only from this group AND only from numbers in
#   BRG_SIGNAL_ADMIN. A stranger who still ends up in the group cannot approve anything.
#   Members not yet in BRG_SIGNAL_ADMIN are added to it.
# - Members must accept the group invite / message request in Signal once.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
NAME="KidSafe approvals"; FORCE=0; MEMBERS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --name) NAME="${2:?}"; shift 2 ;;
    --force) FORCE=1; shift ;;
    *) is_e164 "$1" || { echo "member $1 is not E.164 (e.g. +447700900123)"; exit 2; }; MEMBERS+=("$1"); shift ;;
  esac
done
[ "${#MEMBERS[@]}" -ge 1 ] || { sed -n '2,12p' "$0"; exit 2; }
ACC="$(env_get BRG_SIGNAL_ACCOUNT)"
is_e164 "$ACC" || { echo "BRG_SIGNAL_ACCOUNT is not set: run prod/signal_register.sh first"; exit 1; }
for m in "${MEMBERS[@]}"; do [ "$m" != "$ACC" ] || { echo "do not list the KidSafe number itself"; exit 2; }; done
if [ -n "$(env_get BRG_SIGNAL_GROUP_ID)" ] && [ "$FORCE" != 1 ]; then
  echo "a group is already configured (BRG_SIGNAL_GROUP_ID). Use --force to create a new one."; exit 1
fi
for c in kidsafe-signal kidsafe-prod; do
  [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] || { echo "$c is not running"; exit 1; }
done
GID="$(python3 -c 'import json,sys; print(json.dumps({"account":sys.argv[1],"name":sys.argv[2],"member":sys.argv[3:],
  "setPermissionAddMember":"only-admins","setPermissionEditDetails":"only-admins","link":"disabled"}))' "$ACC" "$NAME" "${MEMBERS[@]}" \
  | sig_rpc updateGroup 60 | python3 -c 'import json,sys; print((json.load(sys.stdin) or {}).get("groupId",""))')"
[ -n "$GID" ] || { echo "signal-cli returned no group id"; exit 1; }
env_set BRG_SIGNAL_GROUP_ID "$GID"
ADM="$(env_get BRG_SIGNAL_ADMIN)"
for m in "${MEMBERS[@]}"; do case ",$ADM," in *",$m,"*) ;; *) ADM="${ADM:+$ADM,}$m" ;; esac; done
env_set BRG_SIGNAL_ADMIN "$ADM"
DC up -d app >/dev/null
wait_healthy 30 || echo "warning: app not healthy yet"
echo "group '$NAME' created with ${#MEMBERS[@]} member(s); approvals now go there. Admins: $ADM"
echo "{\"account\":\"$ACC\",\"groupId\":\"$GID\",\"message\":\"KidSafe is set up. Send /help here. Approval codes look like: A 12\"}" \
  | sig_rpc send 30 >/dev/null && echo "welcome message sent to the group"
