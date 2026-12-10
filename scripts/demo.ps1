# Live demo of Night Watch for the video. Usage (from repo root):
#   powershell -ExecutionPolicy Bypass -File scripts\demo.ps1 [-Url https://...]
param([string]$Url = "https://ruet-hackathone-production.up.railway.app")

$ErrorActionPreference = "Stop"
$sid = "DEMO-" + (Get-Random -Maximum 99999)
$threshold = 10000 + (Get-Random -Maximum 999)   # fresh rule text -> real live LLM compile

function Show($title, $color) { Write-Host ""; Write-Host ">> $title" -ForegroundColor $color }

function Send($obj, [switch]$Raw) {
    $body = if ($Raw) { $obj } else { $obj | ConvertTo-Json -Depth 12 -Compress }
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        $r = Invoke-WebRequest -Uri "$Url/decide" -Method Post -Body ([Text.Encoding]::UTF8.GetBytes($body)) `
            -ContentType "application/json" -UseBasicParsing
        $code = [int]$r.StatusCode; $content = $r.Content
    } catch {
        $resp = $_.Exception.Response
        $code = [int]$resp.StatusCode
        $content = $_.ErrorDetails.Message  # PowerShell 5.1 keeps the error body here
        if (-not $content) { $content = (New-Object IO.StreamReader($resp.GetResponseStream())).ReadToEnd() }
    }
    $ms = $sw.ElapsedMilliseconds
    $c = if ($code -eq 200) { "Green" } elseif ($code -lt 500) { "Yellow" } else { "Red" }
    Write-Host ("   HTTP {0}  ({1} ms)  {2}" -f $code, $ms, $content) -ForegroundColor $c
}

function T($min) { return (Get-Date "2026-12-10T22:00:00").AddMinutes($min).ToString("yyyy-MM-ddTHH:mm:ss") + "+06:00" }
$cust = @{ id = "C-1"; segment = "SALARIED"; age_band = "26-35"; avg_monthly_out = 30000; home_geo = "Rajshahi";
           account_age_days = 1460; last_active_days = 1 }
function Transfer($seq, $min, $amount, $cp = "X-771") {
    return @{ session_id = $sid; seq = $seq; type = "TRANSFER"; ts = (T $min); received_at = (T $min); customer = $cust;
              account_id = "A-1"; amount = $amount; rail = "NPSB"; device_id = "D-1"; geo = "Dhaka";
              counterparty = @{ account_id = $cp; bank = "Eastern Bank"; name = "Rakib Traders"; first_seen = $null } }
}

Write-Host "NIGHT WATCH live demo -> $Url   (session $sid)" -ForegroundColor Magenta

Show "1. GET /health" Cyan
$h = Invoke-WebRequest -Uri "$Url/health" -UseBasicParsing
Write-Host ("   HTTP {0}  {1}" -f [int]$h.StatusCode, $h.Content) -ForegroundColor Green

Show "2. SESSION_START with a brand-new English rule (ACK instantly, LLM compiles in background)" Cyan
$ruleText = "If the amount is $threshold Taka or more and it's a transfer to a payee they have never paid before, " +
            "hold it for the analysts as mule activity, and keep checking the rest."
Write-Host "   rule: `"$ruleText`"" -ForegroundColor DarkGray
Send @{ session_id = $sid; seq = 1; type = "SESSION_START"; ts = (T 0); received_at = (T 0)
        config = @{ night_start = (T 0); night_end = (T 360); hold_capacity_per_hour = 5; gap_timeout_ms = 1500
                    accounts = @(@{ account_id = "A-1"; customer_id = "C-1"; balance = 80000 })
                    rules = @{ version = "DEMO"; default = @{ decision = "APPROVE"; reason = "NONE" }
                               rules = @(@{ id = "R-MULE-01"; priority = 10; enabled = $true; text = $ruleText }) } } }

Show "3. Small transfer -> APPROVE (rule does not match)" Cyan
Send (Transfer 2 5 500)

Show "4. Big transfer to a new payee -> HOLD by the compiled rule, with facts" Cyan
$big = Transfer 3 10 ($threshold + 5000)
Send $big

Show "5. Same event again (duplicate) -> identical stored answer (idempotency)" Cyan
Send $big

Show "6. Same seq, different payload -> 409 PAYLOAD_MISMATCH" Cyan
Send (Transfer 3 10 1)

Show "7. Validation: negative amount -> 400 INVALID_FIELD" Cyan
Send (Transfer 4 12 -50)

Show "8. Validation: unknown session -> 400 UNKNOWN_SESSION" Cyan
$x = Transfer 4 12 100; $x.session_id = "NO-SUCH-NIGHT"
Send $x

Show "9. Validation: broken JSON -> 400 MALFORMED_JSON" Cyan
Send '{"session_id": "oops"' -Raw

Show "10. Out-of-order: seq 5 arrives before seq 4, both answered in seq order" Cyan
$j5 = Start-Job -ScriptBlock { param($u, $b) try { (Invoke-WebRequest -Uri "$u/decide" -Method Post -Body $b -ContentType "application/json" -UseBasicParsing).Content } catch { $_.Exception.Message } } `
      -ArgumentList $Url, ((Transfer 5 16 300) | ConvertTo-Json -Depth 12 -Compress)
Start-Sleep -Milliseconds 300
Write-Host "   (seq 5 sent first and is waiting for seq 4...)" -ForegroundColor DarkGray
Send (Transfer 4 15 200)
Write-Host ("   seq 5 answer: " + (Receive-Job -Job $j5 -Wait)) -ForegroundColor Green

Write-Host ""
Write-Host "Done." -ForegroundColor Magenta
