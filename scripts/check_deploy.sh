#!/bin/sh
# Which version is live? New code ACKs an uncompiled ruleset in ~0.1 s, old code waits for Gemini (3-7 s).
URL=${1:-https://ruet-hackathone-production.up.railway.app}
SID="DEPLOYCHECK-$(date +%s)-$$"
curl -s -o /dev/null -w "SESSION_START ACK: HTTP %{http_code} in %{time_total}s\n" -H 'Content-Type: application/json' \
  -X POST "$URL/decide" -d '{"session_id":"'$SID'","seq":1,"type":"SESSION_START","ts":"2026-12-10T22:00:00+06:00","received_at":"2026-12-10T22:00:00+06:00","config":{"night_start":"2026-12-10T22:00:00+06:00","night_end":"2026-12-11T04:00:00+06:00","hold_capacity_per_hour":5,"gap_timeout_ms":1500,"accounts":[{"account_id":"A-1","customer_id":"C-1","balance":1000}],"rules":{"version":"L","default":{"decision":"APPROVE","reason":"NONE"},"rules":[{"id":"R-L","priority":1,"enabled":true,"text":"If the amount is '$(date +%s)' Taka or more, hold it for the analysts as mule activity and keep checking the rest."}]}}}'
