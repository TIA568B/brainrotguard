#!/usr/bin/env bash
# Register a SEPARATE phone number as the KidSafe Signal account, through the running signal-cli
# daemon's JSON-RPC (multi-account mode). The daemon keeps running, so nothing else holds its data
# directory, and the new account is picked up live.
#
#   1. Get a captcha: open https://signalcaptchas.org/registration/generate.html, solve it, then
#      right-click "Open Signal" and copy the link (it starts with signalcaptcha://).
#   2. prod/signal_register.sh register +44KIDSAFE_NUMBER [--voice]
#        paste the signalcaptcha:// link when asked (hidden). Signal sends an SMS (or calls with --voice;
#        Signal usually wants one SMS attempt first and allows a voice call after about 60 s).
#   3. prod/signal_register.sh verify +44KIDSAFE_NUMBER +44YOUR,+44PARTNER
#        type the 6-digit code when asked (hidden). Saves BRG_SIGNAL_ACCOUNT / BRG_SIGNAL_ADMIN in
#        prod/.env, names the profile "KidSafe", restarts signal-cli and the app, prints status.
#   4. prod/signal_make_group.sh +44YOUR +44PARTNER    (approvals group)
#
#   prod/signal_register.sh status        accounts known to signal-cli + prod status
#
# The captcha link and the code are secrets: they are read from stdin (hidden on a terminal, or
# piped), sent to signal-cli on stdin, and never put in argv, env, files, logs or shell history.
# If the number had a Signal registration lock, set it with: verify ... --pin (asks for it, hidden).
set -euo pipefail
source "$(dirname "$0")/lib.sh"

need_running() {
  for c in kidsafe-signal kidsafe-prod; do
    [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] || { echo "$c is not running (deploy first)"; exit 1; }
  done
}
show_status() {
  echo "signal-cli accounts: $(echo '{}' | sig_rpc listAccounts 15 | python3 -c 'import json,sys; print(", ".join((a.get("number") or "?") for a in (json.load(sys.stdin) or [])) or "none")')"
  "$PROD_DIR/status.sh" || true
}

cmd="${1:-}"; shift || true
case "$cmd" in
  register)
    NUM="${1:?usage: register <KIDSAFE_NUMBER> [--voice]}"; is_e164 "$NUM" || { echo "number must be E.164, e.g. +44KIDSAFE_NUMBER"; exit 2; }
    VOICE=false; [ "${2:-}" = "--voice" ] && VOICE=true
    need_running
    read_secret "Paste the signalcaptcha:// link"
    case "$SECRET" in signalcaptcha://*) ;; *) echo "that is not a signalcaptcha:// link"; exit 2;; esac
    printf '%s' "$SECRET" | python3 -c 'import json,sys; print(json.dumps({"account":sys.argv[1],"voice":sys.argv[2]=="true","captcha":sys.stdin.read()}))' "$NUM" "$VOICE" \
      | sig_rpc register 60 >/dev/null
    unset SECRET
    echo "registration requested for $NUM: a code is on its way by $([ "$VOICE" = true ] && echo 'voice call' || echo SMS)."
    echo "next: prod/signal_register.sh verify $NUM <YOUR_NUMBER>[,<PARTNER_NUMBER>]"
    ;;
  verify)
    NUM="${1:?usage: verify <KIDSAFE_NUMBER> <ADMIN_NUMBERS> [--pin]}"; ADMINS="${2:?admin number(s), comma separated}"
    is_e164 "$NUM" || { echo "KidSafe number must be E.164"; exit 2; }
    IFS=, read -ra A <<< "$ADMINS"
    for a in "${A[@]}"; do is_e164 "$a" || { echo "admin number $a is not E.164"; exit 2; }; [ "$a" != "$NUM" ] || { echo "admin must be your own number, not the KidSafe number"; exit 2; }; done
    need_running
    read_secret "Verification code"
    CODE="${SECRET//-/}"; unset SECRET
    [[ "$CODE" =~ ^[0-9]{6}$ ]] || { echo "the code must be 6 digits"; exit 2; }
    PIN=""; if [ "${3:-}" = "--pin" ]; then read_secret "Registration lock PIN"; PIN="$SECRET"; unset SECRET; fi
    printf '%s\n%s' "$CODE" "$PIN" | python3 -c 'import json,sys
code,_,pin=sys.stdin.read().partition("\n"); p={"account":sys.argv[1],"verificationCode":code}
if pin: p["pin"]=pin
print(json.dumps(p))' "$NUM" | sig_rpc verify 60 >/dev/null
    unset CODE PIN
    env_set BRG_SIGNAL_ACCOUNT "$NUM"
    env_set BRG_SIGNAL_ADMIN "$ADMINS"
    echo "{\"account\":\"$NUM\",\"name\":\"KidSafe\"}" | sig_rpc updateProfile 30 >/dev/null || echo "note: profile name not set (not required)"
    DC restart signal-cli >/dev/null
    wait_healthy 30 kidsafe-signal || echo "warning: signal-cli not healthy yet"
    DC up -d app >/dev/null
    wait_healthy 30 || echo "warning: app not healthy yet"
    echo "registered $NUM; admins: $ADMINS"
    show_status
    ;;
  status)
    need_running; show_status ;;
  *)
    sed -n '2,24p' "$0"; exit 2 ;;
esac
