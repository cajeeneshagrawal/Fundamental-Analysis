param(
    [int]$Port = 8765,
    [string]$ProjectRoot = (Split-Path -Parent $PSScriptRoot),
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Add-Type -AssemblyName System.Web
Add-Type -AssemblyName System.Web.Extensions

$DataDir = Join-Path $ProjectRoot "data"
$WebDir = Join-Path $ProjectRoot "web"
$FetchScript = Join-Path $PSScriptRoot "fetch_all_data.ps1"

$script:UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
$script:Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$script:JS = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$script:JS.MaxJsonLength = [int]::MaxValue
$script:JS.RecursionLimit = 100
$script:DetailCache = @{}
$script:NewsCache = $null
$script:EventsCache = $null

function Invoke-WebText {
    param([string]$Url, [int]$TimeoutMs = 15000)
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Method = "GET"
    $req.UserAgent = $script:UA
    $req.Timeout = $TimeoutMs
    $req.ReadWriteTimeout = $TimeoutMs
    $req.AutomaticDecompression = [System.Net.DecompressionMethods]::GZip -bor [System.Net.DecompressionMethods]::Deflate
    $resp = $req.GetResponse()
    try {
        $sr = New-Object System.IO.StreamReader($resp.GetResponseStream(), [System.Text.Encoding]::UTF8)
        return $sr.ReadToEnd()
    } finally {
        $resp.Close()
    }
}

function Invoke-HttpPostJson {
    param([string]$Url, [string]$JsonBody, [int]$TimeoutMs = 25000)
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Method = "POST"
    $req.UserAgent = $script:UA
    $req.ContentType = "application/json"
    $req.Timeout = $TimeoutMs
    $req.ReadWriteTimeout = $TimeoutMs
    $req.AutomaticDecompression = [System.Net.DecompressionMethods]::GZip -bor [System.Net.DecompressionMethods]::Deflate
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($JsonBody)
    $req.ContentLength = $bytes.Length
    $reqSt = $req.GetRequestStream()
    $reqSt.Write($bytes, 0, $bytes.Length)
    $reqSt.Close()
    $resp = $req.GetResponse()
    try {
        $sr = New-Object System.IO.StreamReader($resp.GetResponseStream(), [System.Text.Encoding]::UTF8)
        return $sr.ReadToEnd()
    } finally {
        $resp.Close()
    }
}

function ConvertTo-NumSafe {
    param($Val, [int]$Decimals = -1)
    if ($null -eq $Val) { return $null }
    $d = 0.0
    if ($Val -is [double] -or $Val -is [float] -or $Val -is [decimal] -or $Val -is [int] -or $Val -is [long]) {
        $d = [double]$Val
    } elseif (-not [double]::TryParse($Val.ToString().Trim(), [System.Globalization.NumberStyles]::Any, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$d)) {
        return $null
    }
    if ([double]::IsNaN($d) -or [double]::IsInfinity($d)) { return $null }
    if ($Decimals -ge 0) { return [Math]::Round($d, $Decimals) }
    return $d
}

function Clean-HtmlText {
    param([string]$Html)
    if ([string]::IsNullOrEmpty($Html)) { return "" }
    $t = [regex]::Replace($Html, "<[^>]+>", " ")
    $t = [System.Web.HttpUtility]::HtmlDecode($t)
    return ([regex]::Replace($t, "\s+", " ")).Trim()
}

function Parse-ScreenerSectionTable {
    param([string]$Html, [string]$SectionId, [int]$LastCols = 6)
    $secMatch = [regex]::Match($Html, "(?s)<section id=`"$SectionId`".*?</section>")
    if (-not $secMatch.Success) { return $null }
    $sec = $secMatch.Value
    $tblMatch = [regex]::Match($sec, "(?s)<table class=`"data-table[^>]*>(.*?)</table>")
    if (-not $tblMatch.Success) { return $null }
    $tbl = $tblMatch.Value

    $headers = New-Object 'System.Collections.Generic.List[string]'
    $theadMatch = [regex]::Match($tbl, "(?s)<thead>(.*?)</thead>")
    if ($theadMatch.Success) {
        foreach ($th in [regex]::Matches($theadMatch.Value, "(?s)<th[^>]*>(.*?)</th>")) {
            $headers.Add((Clean-HtmlText $th.Groups[1].Value))
        }
    }

    $rows = New-Object 'System.Collections.Generic.List[object]'
    $tbodyMatch = [regex]::Match($tbl, "(?s)<tbody>(.*?)</tbody>")
    if ($tbodyMatch.Success) {
        foreach ($tr in [regex]::Matches($tbodyMatch.Value, "(?s)<tr[^>]*>(.*?)</tr>")) {
            $cells = New-Object 'System.Collections.Generic.List[string]'
            foreach ($td in [regex]::Matches($tr.Groups[1].Value, "(?s)<td[^>]*>(.*?)</td>")) {
                $cells.Add((Clean-HtmlText $td.Groups[1].Value).TrimEnd("+").Trim())
            }
            if ($cells.Count -gt 1) {
                $label = $cells[0]
                if ($label) {
                    $startIdx = [Math]::Max(1, $cells.Count - $LastCols)
                    $vals = New-Object 'System.Collections.Generic.List[string]'
                    for ($i = $startIdx; $i -lt $cells.Count; $i++) { $vals.Add($cells[$i]) }
                    $rows.Add(@{ label = $label; values = $vals.ToArray() })
                }
            }
        }
    }

    $colHeaders = New-Object 'System.Collections.Generic.List[string]'
    if ($headers.Count -gt 1) {
        $startH = [Math]::Max(1, $headers.Count - $LastCols)
        for ($i = $startH; $i -lt $headers.Count; $i++) { $colHeaders.Add($headers[$i]) }
    }
    return @{ headers = $colHeaders.ToArray(); rows = $rows.ToArray() }
}

function Parse-ScreenerRanges {
    param([string]$Html)
    $out = @{}
    foreach ($tbl in [regex]::Matches($Html, "(?s)<table class=`"ranges-table`">(.*?)</table>")) {
        $th = [regex]::Match($tbl.Value, "(?s)<th[^>]*>(.*?)</th>")
        $title = if ($th.Success) { Clean-HtmlText $th.Groups[1].Value } else { "" }
        if (-not $title) { continue }
        $items = New-Object 'System.Collections.Generic.List[object]'
        foreach ($tr in [regex]::Matches($tbl.Value, "(?s)<tr>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*</tr>")) {
            $items.Add(@{
                period = (Clean-HtmlText $tr.Groups[1].Value).TrimEnd(":")
                value = Clean-HtmlText $tr.Groups[2].Value
            })
        }
        $out[$title] = $items.ToArray()
    }
    return $out
}

function Get-CompanyDetail {
    param([string]$Symbol, [string]$BseCode, [string]$Sid)
    $cacheKey = "$Symbol|$BseCode|$Sid"
    if ($script:DetailCache.ContainsKey($cacheKey)) {
        $entry = $script:DetailCache[$cacheKey]
        if (((Get-Date) - $entry.ts).TotalMinutes -lt 15) {
            return $entry.data
        }
    }

    $result = @{
        symbol = $Symbol
        bseCode = $BseCode
        sid = $Sid
        screenerUrl = $null
        screenerRatios = @{}
        screenerGrowth = @{}
        profitLoss = $null
        quarters = $null
        cashFlows = $null
        holdingsHistory = @()
        description = $null
        priceHistory = @()
        priceSymbol = $null
        fetchedAt = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
    }

    # 1. Screener.in HTML extraction
    $candidates = New-Object 'System.Collections.Generic.List[string]'
    if ($Symbol) {
        $encSym = [System.Uri]::EscapeDataString($Symbol)
        $candidates.Add("https://www.screener.in/company/$encSym/consolidated/")
        $candidates.Add("https://www.screener.in/company/$encSym/")
    }
    if ($BseCode) {
        $candidates.Add("https://www.screener.in/company/$BseCode/consolidated/")
        $candidates.Add("https://www.screener.in/company/$BseCode/")
    }

    foreach ($url in $candidates) {
        try {
            $html = Invoke-WebText -Url $url -TimeoutMs 12000
            if ($html -and $html.Contains("top-ratios")) {
                # Check if consolidated table is empty -> fallback to standalone
                $pl = Parse-ScreenerSectionTable -Html $html -SectionId "profit-loss" -LastCols 6
                if ($url.EndsWith("/consolidated/") -and ($null -eq $pl -or $pl.rows.Count -eq 0)) {
                    continue
                }
                $result["screenerUrl"] = $url
                $ulMatch = [regex]::Match($html, "(?s)<ul id=`"top-ratios`">(.*?)</ul>")
                if ($ulMatch.Success) {
                    foreach ($li in [regex]::Matches($ulMatch.Value, "(?s)<li[^>]*>(.*?)</li>")) {
                        $nameM = [regex]::Match($li.Value, "(?s)<span class=`"name`">(.*?)</span>")
                        $valM = [regex]::Match($li.Value, "(?s)<span class=`"nowrap value`">(.*?)</span>")
                        if ($nameM.Success -and $valM.Success) {
                            $k = Clean-HtmlText $nameM.Groups[1].Value
                            $v = Clean-HtmlText $valM.Groups[1].Value
                            $result["screenerRatios"][$k] = $v
                        }
                    }
                }
                $result["screenerGrowth"] = Parse-ScreenerRanges -Html $html
                $result["profitLoss"] = $pl
                $result["quarters"] = Parse-ScreenerSectionTable -Html $html -SectionId "quarters" -LastCols 6
                $result["cashFlows"] = Parse-ScreenerSectionTable -Html $html -SectionId "cash-flow" -LastCols 6
                break
            }
        } catch { }
    }

    # 2. Tickertape Info & Multi-Quarter Holdings/Pledging History
    if ($Sid) {
        try {
            $infoJson = Invoke-WebText -Url "https://api.tickertape.in/stocks/info/$Sid" -TimeoutMs 10000
            $infoObj = $script:JS.DeserializeObject($infoJson)
            if ($infoObj["success"] -and $infoObj["data"]["info"]["description"]) {
                $result["description"] = $infoObj["data"]["info"]["description"].ToString()
            }
        } catch { }

        try {
            $holdJson = Invoke-WebText -Url "https://api.tickertape.in/stocks/holdings/$Sid" -TimeoutMs 10000
            $holdObj = $script:JS.DeserializeObject($holdJson)
            if ($holdObj["success"] -and $holdObj["data"]) {
                $hist = New-Object 'System.Collections.Generic.List[object]'
                foreach ($pt in $holdObj["data"]) {
                    $d = $pt["data"]
                    $hist.Add(@{
                        date = ($pt["date"] + "").Substring(0, [Math]::Min(10, ($pt["date"] + "").Length))
                        promoterPct = $d["pmPctT"]
                        pledgedOfPromoterPct = $d["pmPctP"]
                        pledgedOfTotalPct = $d["plPctT"]
                        fiiPct = $d["fiPctT"]
                        diiPct = $d["diPctT"]
                        retailPct = $d["rOthPctT"]
                    })
                }
                $result["holdingsHistory"] = $hist.ToArray()
            }
        } catch { }
    }

    # 3. Yahoo Finance 1Y Weekly Price Chart
    $yfTickers = New-Object 'System.Collections.Generic.List[string]'
    if ($Symbol) { $yfTickers.Add("$Symbol.NS") }
    if ($BseCode) { $yfTickers.Add("$BseCode.BO") }
    if ($Symbol) { $yfTickers.Add("$Symbol.BO") }

    foreach ($yfSym in $yfTickers) {
        try {
            $yfUrl = "https://query1.finance.yahoo.com/v8/finance/chart/$([System.Uri]::EscapeDataString($yfSym))?range=1y&interval=1wk"
            $yfJson = Invoke-WebText -Url $yfUrl -TimeoutMs 10000
            $yfObj = $script:JS.DeserializeObject($yfJson)
            $resArr = $yfObj["chart"]["result"]
            if ($resArr -and $resArr.Count -gt 0) {
                $ts = $resArr[0]["timestamp"]
                $closes = $resArr[0]["indicators"]["quote"][0]["close"]
                if ($ts -and $closes) {
                    $pts = New-Object 'System.Collections.Generic.List[object]'
                    $epoch = New-Object DateTime(1970, 1, 1, 0, 0, 0, [DateTimeKind]::Utc)
                    for ($i = 0; $i -lt $ts.Count; $i++) {
                        if ($null -ne $closes[$i]) {
                            $dtStr = $epoch.AddSeconds([double]$ts[$i]).ToString("yyyy-MM-dd")
                            $pts.Add(@{ date = $dtStr; close = [Math]::Round([double]$closes[$i], 2) })
                        }
                    }
                    if ($pts.Count -gt 2) {
                        $result["priceHistory"] = $pts.ToArray()
                        $result["priceSymbol"] = $yfSym
                        break
                    }
                }
            }
        } catch { }
    }

    $script:DetailCache[$cacheKey] = @{ ts = (Get-Date); data = $result }
    return $result
}

function Sync-LivePrices {
    $masterPath = Join-Path $DataDir "companies_master.json"
    $csvPath = Join-Path $DataDir "companies_master.csv"
    $metaPath = Join-Path $DataDir "metadata.json"
    if (!(Test-Path $masterPath)) {
        return @{ ok = $false; error = "Master dataset not extracted yet." }
    }

    $nseQuotes = @{}
    $bseQuotes = @{}
    $errors = New-Object 'System.Collections.Generic.List[string]'

    foreach ($ex in @("NSE", "BSE")) {
        try {
            $rangeEnd = if ($ex -eq "NSE") { 5000 } else { 6500 }
            $payload = "{`"filter`":[{`"left`":`"exchange`",`"operation`":`"equal`",`"right`":`"$ex`"},{`"left`":`"type`",`"operation`":`"in_range`",`"right`":[`"stock`",`"dr`"]}],`"options`":{`"lang`":`"en`"},`"markets`":[`"india`"],`"columns`":[`"name`",`"close`",`"change`",`"volume`"],`"sort`":{`"sortBy`":`"market_cap_basic`",`"sortOrder`":`"desc`"},`"range`":[0,$rangeEnd]}"
            $respJson = Invoke-HttpPostJson -Url "https://scanner.tradingview.com/india/scan" -JsonBody $payload -TimeoutMs 25000
            $parsed = $script:JS.DeserializeObject($respJson)
            foreach ($item in $parsed["data"]) {
                $d = $item["d"]
                if ($null -eq $d -or $d.Length -lt 4 -or $null -eq $d[0]) { continue }
                $sym = $d[0].ToString().Trim().ToUpperInvariant()
                if ([string]::IsNullOrEmpty($sym)) { continue }
                $q = @{
                    price     = (ConvertTo-NumSafe $d[1] 2)
                    changePct = (ConvertTo-NumSafe $d[2] 2)
                    volume    = (ConvertTo-NumSafe $d[3] 0)
                }
                if ($ex -eq "NSE") { $nseQuotes[$sym] = $q } else { $bseQuotes[$sym] = $q }
            }
        } catch {
            $errors.Add("TradingView $ex : $($_.Exception.Message)")
        }
    }

    if ($nseQuotes.Count -eq 0 -and $bseQuotes.Count -eq 0) {
        return @{ ok = $false; error = ("Failed to fetch live prices. " + ($errors -join "; ")) }
    }

    $masterRaw = [System.IO.File]::ReadAllText($masterPath, [System.Text.Encoding]::UTF8)
    $records = $script:JS.DeserializeObject($masterRaw)
    $updated = 0
    foreach ($rec in $records) {
        if ($null -eq $rec) { continue }
        $nseSym = if ($null -ne $rec["nseSymbol"]) { $rec["nseSymbol"].ToString().Trim().ToUpperInvariant() } else { "" }
        $bseSym = if ($null -ne $rec["bseSymbol"]) { $rec["bseSymbol"].ToString().Trim().ToUpperInvariant() } else { "" }
        $bseCode = if ($null -ne $rec["bseCode"]) { $rec["bseCode"].ToString().Trim().ToUpperInvariant() } else { "" }

        $q = $null
        if ($nseSym -and $nseQuotes.ContainsKey($nseSym)) { $q = $nseQuotes[$nseSym] }
        elseif ($bseSym -and $bseQuotes.ContainsKey($bseSym)) { $q = $bseQuotes[$bseSym] }
        elseif ($bseCode -and $bseQuotes.ContainsKey($bseCode)) { $q = $bseQuotes[$bseCode] }

        if ($null -ne $q) {
            $updated++
            if ($null -ne $q["price"]) { $rec["price"] = $q["price"] }
            if ($null -ne $q["changePct"]) { $rec["changePct"] = $q["changePct"] }
            if ($null -ne $q["volume"]) { $rec["volume"] = $q["volume"] }
        }
    }

    $outJson = $script:JS.Serialize($records)
    if ($records.Length -gt 0 -and -not $outJson.StartsWith("[{")) {
        throw "Live price JSON serialization failed unexpectedly."
    }
    [System.IO.File]::WriteAllText($masterPath, $outJson, $script:Utf8NoBom)

    if (Test-Path $csvPath) {
        $csvCols = @(
            "primarySymbol","name","isin","exchange","nseSymbol","bseCode","bseSymbol","bseGroup","sector","industry",
            "price","changePct","marketCapCr","eps","revenueGrowth1Y","revenueGrowth5Y","netProfitGrowth1Y","epsGrowth1Y",
            "roe","roce","roic","debtToEquity","opmEbitdaPct","opmEbitPct","netProfitMarginPct","peRatio","pbRatio",
            "bookValuePerShare","freeCashFlowCr","operatingCashFlowCr","capexCr","promoterHoldingPct","promoterChange3MPct","promoterChange6MPct",
            "promoterPledgedOfHoldingPct","promoterPledgedTotalPct","fiiHoldingPct","fiiChange3MPct","fiiChange6MPct",
            "diiHoldingPct","diiChange3MPct","diiChange6MPct","instChange3MPct","instChange6MPct",
            "mfHoldingPct","mfChange3MPct","mfChange6MPct","insuranceHoldingPct","retailHoldingPct","dividendYieldPct","volume","turnoverCr"
        )
        $sb = New-Object System.Text.StringBuilder
        [void]$sb.AppendLine(($csvCols -join ","))
        foreach ($rec in $records) {
            $vals = New-Object string[] $csvCols.Length
            for ($i = 0; $i -lt $csvCols.Length; $i++) {
                $v = $rec[$csvCols[$i]]
                $s = if ($null -eq $v) { "" } else { $v.ToString() }
                if ($s.Contains(",") -or $s.Contains('"') -or $s.Contains("`n")) {
                    $s = '"' + $s.Replace('"', '""') + '"'
                }
                $vals[$i] = $s
            }
            [void]$sb.AppendLine(($vals -join ","))
        }
        [System.IO.File]::WriteAllText($csvPath, $sb.ToString(), $script:Utf8NoBom)
    }

    $nowStr = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
    if (Test-Path $metaPath) {
        $metaRaw = [System.IO.File]::ReadAllText($metaPath, [System.Text.Encoding]::UTF8)
        $metaObj = $script:JS.DeserializeObject($metaRaw)
        $metaObj["livePricesAt"] = $nowStr
        $metaObj["livePricesUpdated"] = $updated
        [System.IO.File]::WriteAllText($metaPath, $script:JS.Serialize($metaObj), $script:Utf8NoBom)
    }

    return @{
        ok = $true
        updatedCount = $updated
        nseQuotes = $nseQuotes.Count
        bseQuotes = $bseQuotes.Count
        livePricesAt = $nowStr
        errors = $errors.ToArray()
    }
}

function Get-XmlNodeText {
    param($Node)
    if ($null -eq $Node) { return "" }
    if ($Node -is [System.Xml.XmlNode]) { return [string]$Node.InnerText }
    return [string]$Node
}

function Summarize-NewsText {
    param([string]$Title, [string]$Desc)
    $clean = [regex]::Replace(([string]$Desc), "<[^>]+>", " ")
    $clean = [System.Web.HttpUtility]::HtmlDecode($clean)
    $clean = ([regex]::Replace($clean, "\s+", " ")).Trim()
    $clean = $clean -replace "(Read more\.?|Click here\.?|Continue reading\.?)$", ""
    $clean = $clean.Trim()
    if ([string]::IsNullOrWhiteSpace($clean) -or $clean -eq $Title -or $clean.Length -lt 25) {
        return "Market update: $Title."
    }
    if ($clean.Length -gt 240) {
        $cut = $clean.Substring(0, 237)
        $sp = $cut.LastIndexOf(" ")
        if ($sp -gt 140) { $cut = $cut.Substring(0, $sp) }
        return "$cut..."
    }
    return $clean
}

function Classify-NewsTopic {
    param([string]$Text, [string]$Region)
    $u = $Text.ToUpperInvariant()
    if ($u -match "RBI|FED|FOMC|INTEREST RATE|INFLATION|CPI|GDP|SEBI|POLICY|TARIFF|BUDGET|CENTRAL BANK|TREASURY|YIELD") {
        return "Policy & Macro"
    }
    if ($u -match "CRUDE|BRENT|OIL|GOLD|SILVER|COPPER|COMMODIT|RUPEE|DOLLAR|USD|INR|FOREX") {
        return "Commodities & FX"
    }
    if ($u -match "NIFTY|SENSEX|DOW|NASDAQ|S&P 500|WALL STREET|FTSE|DAX|NIKKEI|CLOSING BELL|MARKET|RALLY|STOCKS TO WATCH") {
        return "Indices & Pulse"
    }
    if ($u -match "Q1|Q2|Q3|Q4|PROFIT|REVENUE|EARNINGS|DIVIDEND|BUYBACK|IPO|MERGER|ACQUIS|FII|DII|MUTUAL FUND|ORDER|CONTRACT") {
        return "Earnings & Flows"
    }
    if ($Region -eq "international") { return "Global Business" }
    return "Corporate & Sectors"
}

function Classify-NewsSentiment {
    param([string]$Text)
    $u = $Text.ToUpperInvariant()
    $pos = ([regex]::Matches($u, "\b(RALLY|SURGE|GAIN|JUMP|BEAT|PROFIT|RISE|UPGRADE|BUY|STRONG|BOOM|RECORD|SOAR|HIGHER|REBOUND)\b")).Count
    $neg = ([regex]::Matches($u, "\b(FALL|DROP|PLUNGE|TANK|LOSS|CUT|TARIFF|CONFLICT|FEAR|SELL|SLUMP|WAR|CRISIS|DECLINE|LOWER|STRESS)\b")).Count
    if ($pos -gt $neg) { return "Bullish" }
    if ($neg -gt $pos) { return "Cautious" }
    return "Neutral"
}

function Fetch-MarketNewsRegion {
    param([array]$Feeds, [string]$Region)
    $seen = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    $rawItems = New-Object 'System.Collections.Generic.List[object]'

    foreach ($f in $Feeds) {
        try {
            $xmlRaw = Invoke-WebText -Url $f.url -TimeoutMs 10000
            [xml]$doc = $xmlRaw
            $nodes = $doc.rss.channel.item
            if ($null -eq $nodes) { continue }
            $take = 0
            foreach ($it in $nodes) {
                if ($take -ge 18) { break }
                $title = (Clean-HtmlText (Get-XmlNodeText $it.title))
                if ([string]::IsNullOrWhiteSpace($title)) { continue }
                $normTitle = [regex]::Replace($title.ToUpperInvariant(), "[^A-Z0-9]", "")
                if ($normTitle.Length -gt 75) { $normTitle = $normTitle.Substring(0, 75) }
                if (-not $seen.Add($normTitle)) { continue }

                $descRaw = Get-XmlNodeText $it.description
                $summary = Summarize-NewsText -Title $title -Desc $descRaw
                $link = (Get-XmlNodeText $it.link).Trim()
                $pubRaw = (Get-XmlNodeText $it.pubDate).Trim()
                $tsUnix = [long]0
                $pubDisplay = $pubRaw
                $dto = [DateTimeOffset]::MinValue
                if ([DateTimeOffset]::TryParse($pubRaw, [ref]$dto)) {
                    $istDto = $dto.ToOffset([TimeSpan]::FromHours(5.5))
                    $pubDisplay = $istDto.ToString("dd MMM, HH:mm") + " IST"
                    $tsUnix = $dto.ToUnixTimeSeconds()
                }
                $combined = "$title $summary"
                $topic = Classify-NewsTopic -Text $combined -Region $Region
                $sentiment = Classify-NewsSentiment -Text $combined

                $rawItems.Add(@{
                    title     = $title
                    summary   = $summary
                    source    = $f.name
                    region    = $Region
                    topic     = $topic
                    sentiment = $sentiment
                    link      = $link
                    publishedAt = $pubDisplay
                    tsUnix    = $tsUnix
                })
                $take++
            }
        } catch { }
    }

    $sorted = $rawItems | Sort-Object -Property @{ Expression = { [long]$_["tsUnix"] }; Descending = $true }
    $itemsOut = New-Object 'System.Collections.Generic.List[object]'
    $bull = 0; $bear = 0; $neut = 0
    $topicCounts = @{}
    $bullets = New-Object 'System.Collections.Generic.List[string]'

    foreach ($obj in $sorted) {
        $base = $obj.psobject.BaseObject
        if ($null -eq $base) { continue }
        $itemsOut.Add($base)
        if ($base["sentiment"] -eq "Bullish") { $bull++ }
        elseif ($base["sentiment"] -eq "Cautious") { $bear++ }
        else { $neut++ }
        $tp = $base["topic"]
        if ($topicCounts.ContainsKey($tp)) { $topicCounts[$tp]++ } else { $topicCounts[$tp] = 1 }
        if ($bullets.Count -lt 4) {
            $bullets.Add("[$($base['topic'])] $($base['title']) ($($base['source']))")
        }
    }

    $themesOut = New-Object 'System.Collections.Generic.List[object]'
    foreach ($tk in ($topicCounts.GetEnumerator() | Sort-Object -Property Value -Descending | Select-Object -First 5)) {
        $themesOut.Add(@{ topic = $tk.Key; count = $tk.Value })
    }

    return @{
        items = $itemsOut.ToArray()
        digest = @{
            totalCount   = $itemsOut.Count
            bullishCount = $bull
            bearishCount = $bear
            neutralCount = $neut
            themes       = $themesOut.ToArray()
            briefBullets = $bullets.ToArray()
        }
    }
}

function Get-MarketNews {
    param([bool]$ForceRefresh = $false)
    if (-not $ForceRefresh -and $null -ne $script:NewsCache) {
        if (((Get-Date) - $script:NewsCache.ts).TotalMinutes -lt 3) {
            return $script:NewsCache.data
        }
    }

    $domFeeds = @(
        @{ name = "ET Markets"; url = "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms" },
        @{ name = "ET Stocks"; url = "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms" },
        @{ name = "LiveMint Markets"; url = "https://www.livemint.com/rss/markets" }
    )
    $intlFeeds = @(
        @{ name = "CNBC Markets"; url = "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839069" },
        @{ name = "CNBC World"; url = "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362" },
        @{ name = "MarketWatch"; url = "https://feeds.content.dowjones.io/public/rss/mw_topstories" },
        @{ name = "BBC Business"; url = "https://feeds.bbci.co.uk/news/business/rss.xml" }
    )

    $dom = Fetch-MarketNewsRegion -Feeds $domFeeds -Region "domestic"
    $intl = Fetch-MarketNewsRegion -Feeds $intlFeeds -Region "international"

    $res = @{
        ok                  = $true
        fetchedAt           = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ss")
        domestic            = $dom.items
        international       = $intl.items
        domesticDigest      = $dom.digest
        internationalDigest = $intl.digest
    }
    $script:NewsCache = @{ ts = (Get-Date); data = $res }
    return $res
}

function Stream-ExchangeRss {
    param([string]$Url, [int]$MaxItems = 600, [int]$TimeoutMs = 14000)
    $out = New-Object 'System.Collections.Generic.List[object]'
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Method = "GET"
    $req.UserAgent = $script:UA
    $req.Timeout = $TimeoutMs
    $req.ReadWriteTimeout = $TimeoutMs
    $req.AutomaticDecompression = [System.Net.DecompressionMethods]::GZip -bor [System.Net.DecompressionMethods]::Deflate
    $resp = $req.GetResponse()
    try {
        $stream = $resp.GetResponseStream()
        $settings = New-Object System.Xml.XmlReaderSettings
        $settings.IgnoreWhitespace = $true
        $settings.DtdProcessing = [System.Xml.DtdProcessing]::Ignore
        $reader = [System.Xml.XmlReader]::Create($stream, $settings)
        $cur = $null
        $field = ""
        while ($reader.Read()) {
            $nt = $reader.NodeType
            if ($nt -eq [System.Xml.XmlNodeType]::Element) {
                $ln = $reader.LocalName
                if ($ln -eq "item") {
                    $cur = @{ title = ""; link = ""; desc = ""; pubDate = "" }
                    $field = ""
                } elseif ($null -ne $cur) {
                    if ($ln -eq "title" -or $ln -eq "link" -or $ln -eq "description" -or $ln -eq "pubDate") {
                        $field = $ln
                    } else {
                        $field = ""
                    }
                }
            } elseif ($nt -eq [System.Xml.XmlNodeType]::Text -or $nt -eq [System.Xml.XmlNodeType]::CDATA) {
                if ($null -ne $cur -and $field) {
                    if ($field -eq "description") { $cur["desc"] += $reader.Value }
                    else { $cur[$field] += $reader.Value }
                }
            } elseif ($nt -eq [System.Xml.XmlNodeType]::EndElement) {
                $ln = $reader.LocalName
                if ($ln -eq "item" -and $null -ne $cur) {
                    $out.Add($cur)
                    $cur = $null
                    $field = ""
                    if ($out.Count -ge $MaxItems) { break }
                } elseif ($ln -eq $field) {
                    $field = ""
                }
            }
        }
        $reader.Close()
        $stream.Close()
    } finally {
        $resp.Close()
    }
    return $out
}

function Classify-CorporateEvent {
    param([string]$Text)
    $t = if ($Text) { $Text.ToLowerInvariant() } else { "" }
    if ($t -match "sub-?division|stock split|face value split|split.*from rs") { return "Stock Split" }
    if ($t -match "buyback|buy-back|buy back|tender offer") { return "Buyback" }
    if ($t -match "financial result|unaudited financial|audited financial|quarterly result|quarter ended|half year ended|limited review|relating to:(first|second|third|fourth|annual)") { return "Financial Release" }
    if ($t -match "\bbonus\b|rights issue|\brights\s+[0-9]") { return "Bonus / Rights" }
    if ($t -match "dividend") { return "Dividend" }
    if ($t -match "fund ?raising|\bqip\b|preferential|allotment|debenture|\bncd\b|warrant|\bfpo\b|\bipo\b") { return "Fund Raising / Issue" }
    if ($t -match "acquir|acquisition|merger|amalgamation|demerger|joint venture|incorporat.*subsidiary|order win|letter of award") { return "Acquisition / M&A" }
    if ($t -match "board meeting|\bagm\b|\begm\b|postal ballot|general meeting|book closure|trading window|outcome of board") { return "Board Meeting / AGM" }
    return "Other Corporate Event"
}

function Try-ParseIstEventDate {
    param([string]$Raw)
    if ([string]::IsNullOrWhiteSpace($Raw)) { return $null }
    $s = $Raw.Trim() -replace "\s+", " "
    $dto = [DateTimeOffset]::MinValue
    if ([DateTimeOffset]::TryParse($s, [System.Globalization.CultureInfo]::InvariantCulture, [System.Globalization.DateTimeStyles]::AllowWhiteSpaces, [ref]$dto)) {
        if ($s -notmatch "(\+|-)[0-9]{2}:?[0-9]{2}|GMT|UTC") {
            # NSE & BSE XML pubDate strings are already IST local clock without offset
            $dto = New-Object DateTimeOffset($dto.DateTime, [TimeSpan]::FromHours(5.5))
        } else {
            $dto = $dto.ToOffset([TimeSpan]::FromHours(5.5))
        }
        return $dto
    }
    return $null
}

function Get-CorporateEvents {
    param([bool]$ForceRefresh = $false)
    if (-not $ForceRefresh -and $null -ne $script:EventsCache) {
        if (((Get-Date) - $script:EventsCache.ts).TotalMinutes -lt 3) {
            return $script:EventsCache.data
        }
    }

    $feeds = @(
        @{ name = "NSE Corporate Actions"; ex = "NSE"; url = "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml"; max = 100 },
        @{ name = "NSE Board Meetings"; ex = "NSE"; url = "https://nsearchives.nseindia.com/content/RSS/Board_Meetings.xml"; max = 100 },
        @{ name = "NSE Financial Results"; ex = "NSE"; url = "https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml"; max = 100 },
        @{ name = "NSE Announcements"; ex = "NSE"; url = "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"; max = 700 },
        @{ name = "BSE Announcements"; ex = "BSE"; url = "https://www.bseindia.com/data/xml/announcements.xml"; max = 1800 }
    )

    $allRows = New-Object 'System.Collections.Generic.List[object]'
    $seen = New-Object 'System.Collections.Generic.HashSet[string]'
    $feedStats = New-Object 'System.Collections.Generic.List[object]'

    foreach ($f in $feeds) {
        $added = 0
        try {
            $rawList = Stream-ExchangeRss -Url $f.url -MaxItems $f.max
            foreach ($r in $rawList) {
                $rawTitle = Clean-HtmlText $r.title
                if ([string]::IsNullOrWhiteSpace($rawTitle)) { continue }

                # Extract BSE 6-digit scrip code (skip 7-digit Mutual Fund schemes)
                $bseCode = ""
                $companyName = $rawTitle
                if ($f.ex -eq "BSE") {
                    if ($rawTitle -match "\((\d{6})\)\s*$") {
                        $bseCode = $Matches[1]
                        $companyName = ($rawTitle -replace "\s*\(\d{6}\)\s*$", "").Trim()
                    } elseif ($rawTitle -match "\(\d{7,}\)\s*$") {
                        continue
                    }
                } else {
                    if ($companyName -match "^(.*?)\s*-\s*Ex-Date:") {
                        $companyName = $Matches[1].Trim()
                    }
                }

                $descClean = Clean-HtmlText $r.desc
                $link = ($r.link).Trim()
                if ($descClean -and $descClean.Length -gt 240) {
                    $cut = $descClean.Substring(0, 240)
                    $sp = $cut.LastIndexOf(" ")
                    if ($sp -gt 190) { $cut = $cut.Substring(0, $sp) }
                    $descClean = $cut.TrimEnd(" ", ",", ";", ":") + "..."
                }

                # Skip empty/trivial NSE subject wrappers
                $summaryText = $descClean
                if ([string]::IsNullOrWhiteSpace($summaryText)) { $summaryText = $rawTitle }

                $dto = Try-ParseIstEventDate $r.pubDate
                $tsUnix = if ($null -ne $dto) { $dto.ToUnixTimeSeconds() } else { [long]0 }
                $filedDisplay = if ($null -ne $dto) { $dto.ToString("dd MMM, HH:mm") + " IST" } else { "Latest" }
                $filedDateIst = if ($null -ne $dto) { $dto.ToString("yyyy-MM-dd") } else { "" }

                # Extract explicit future/scheduled Ex-Date, Record Date, or Board Meeting Date
                $actionDate = $filedDateIst
                $isScheduled = $false
                $combinedRaw = "$rawTitle $descClean"
                if ($combinedRaw -match "(?:Ex-Date|Meeting Date|RECORD DATE)\s*:\s*([0-9]{2}-[A-Za-z]{3}-[0-9]{4})") {
                    $actDto = Try-ParseIstEventDate $Matches[1]
                    if ($null -ne $actDto) {
                        $actionDate = $actDto.ToString("yyyy-MM-dd")
                        $isScheduled = $true
                    }
                }

                $evType = Classify-CorporateEvent $combinedRaw
                $dedupKey = "$($f.ex)|$([regex]::Replace($companyName.ToUpperInvariant(), '[^A-Z0-9]', ''))|$evType|$actionDate|$($summaryText.Substring(0, [Math]::Min(45, $summaryText.Length)))"
                if (-not $seen.Add($dedupKey)) { continue }

                $allRows.Add(@{
                    company      = $companyName
                    rawTitle     = $rawTitle
                    bseCode      = $bseCode
                    exchange     = $f.ex
                    source       = $f.name
                    eventType    = $evType
                    summary      = $summaryText
                    link         = $link
                    filedAt      = $filedDisplay
                    filedDateIst = $filedDateIst
                    eventDate    = $actionDate
                    isScheduled  = $isScheduled
                    tsUnix       = $tsUnix
                })
                $added++
            }
        } catch { }
        $feedStats.Add(@{ source = $f.name; exchange = $f.ex; count = $added })
    }

    # Prioritize key corporate action/financial release events first, then recent meetings/disclosures (cap at 500)
    $sorted = $allRows | Sort-Object -Property @(
        @{ Expression = { if ($_["eventType"] -in @("Stock Split","Buyback","Financial Release","Dividend","Bonus / Rights")) { 0 } elseif ($_["eventType"] -in @("Fund Raising / Issue","Acquisition / M&A","Board Meeting / AGM")) { 1 } else { 2 } }; Ascending = $true },
        @{ Expression = { [long]$_["tsUnix"] }; Descending = $true }
    ) | Select-Object -First 500

    # Re-sort final curated 500 items strictly newest-first (with scheduled actions prominent)
    $chronological = $sorted | Sort-Object -Property @{ Expression = { [long]$_["tsUnix"] }; Descending = $true }

    $outList = New-Object 'System.Collections.Generic.List[object]'
    $catCounts = @{}
    $upcomingCnt = 0
    $todayIso = ([DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(5.5))).ToString("yyyy-MM-dd")
    foreach ($obj in $chronological) {
        $base = $obj.psobject.BaseObject
        if ($null -eq $base) { continue }
        $outList.Add($base)
        $et = $base["eventType"]
        if ($catCounts.ContainsKey($et)) { $catCounts[$et]++ } else { $catCounts[$et] = 1 }
        if ($base["isScheduled"] -and $base["eventDate"] -ge $todayIso) { $upcomingCnt++ }
    }

    $finCount = if ($catCounts.ContainsKey("Financial Release")) { $catCounts["Financial Release"] } else { 0 }
    $splitCount = if ($catCounts.ContainsKey("Stock Split")) { $catCounts["Stock Split"] } else { 0 }
    $bonusCount = if ($catCounts.ContainsKey("Bonus / Rights")) { $catCounts["Bonus / Rights"] } else { 0 }
    $buybackCount = if ($catCounts.ContainsKey("Buyback")) { $catCounts["Buyback"] } else { 0 }
    $divCount = if ($catCounts.ContainsKey("Dividend")) { $catCounts["Dividend"] } else { 0 }

    $res = @{
        ok        = $true
        fetchedAt = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ss")
        events    = $outList.ToArray()
        digest    = @{
            totalCount       = $outList.Count
            financialCount   = $finCount
            splitBonusCount  = ($splitCount + $bonusCount)
            buybackDivCount  = ($buybackCount + $divCount)
            upcomingCount    = $upcomingCnt
            categories       = $catCounts
            feeds            = $feedStats.ToArray()
        }
    }
    $script:EventsCache = @{ ts = (Get-Date); data = $res }
    return $res
}

function Send-Response {
    param(
        $Context,
        [int]$StatusCode,
        [string]$ContentType,
        [byte[]]$Bytes,
        [string]$ExtraHeaderName = $null,
        [string]$ExtraHeaderValue = $null
    )
    $resp = $Context.Response
    $resp.StatusCode = $StatusCode
    $resp.ContentType = $ContentType
    $resp.Headers.Add("Access-Control-Allow-Origin", "*")
    $resp.Headers.Add("Cache-Control", "no-store, no-cache, must-revalidate")
    if ($ExtraHeaderName) { $resp.Headers.Add($ExtraHeaderName, $ExtraHeaderValue) }
    $resp.ContentLength64 = $Bytes.Length
    $resp.OutputStream.Write($Bytes, 0, $Bytes.Length)
    $resp.OutputStream.Close()
}

function Send-Json {
    param($Context, [int]$StatusCode, $Obj)
    $json = $script:JS.Serialize($Obj)
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    Send-Response -Context $Context -StatusCode $StatusCode -ContentType "application/json; charset=utf-8" -Bytes $bytes
}

$listener = $null
$prefix = $null
for ($p = $Port; $p -lt ($Port + 10); $p++) {
    $tryListener = New-Object System.Net.HttpListener
    $tryPrefix = "http://localhost:$p/"
    $tryListener.Prefixes.Add($tryPrefix)
    try {
        $tryListener.Start()
        $listener = $tryListener
        $prefix = $tryPrefix
        break
    } catch {
        try { $tryListener.Close() } catch { }
    }
}

if ($null -eq $listener) {
    throw "Could not bind HttpListener to any port in range $Port..$($Port + 9)."
}

$script:BgJob = $null
$script:AutoRefreshState = "idle"
$script:LastAutoRefreshDate = ""
$script:WinTaskCached = $null
$script:WinTaskCheckedAt = [DateTime]::MinValue

function Get-MetadataTimestamp {
    $metaPath = Join-Path $DataDir "metadata.json"
    if (!(Test-Path $metaPath)) { return $null }
    try {
        $raw = [System.IO.File]::ReadAllText($metaPath, [System.Text.Encoding]::UTF8)
        $obj = $script:JS.DeserializeObject($raw)
        if ($obj -and $obj["generatedAt"]) {
            $dto = [DateTimeOffset]::MinValue
            if ([DateTimeOffset]::TryParse($obj["generatedAt"].ToString(), [ref]$dto)) {
                return $dto.LocalDateTime
            }
        }
    } catch { }
    return $null
}

function Get-NextPreMarketRun {
    $now = Get-Date
    $candidate = $now.Date.AddHours(8).AddMinutes(30)
    if ($now -ge $candidate) { $candidate = $candidate.AddDays(1) }
    while ($candidate.DayOfWeek -eq [DayOfWeek]::Saturday -or $candidate.DayOfWeek -eq [DayOfWeek]::Sunday) {
        $candidate = $candidate.AddDays(1)
    }
    return $candidate.ToString("yyyy-MM-ddTHH:mm:ss")
}

function Test-WindowsPreMarketTask {
    if (((Get-Date) - $script:WinTaskCheckedAt).TotalMinutes -lt 5 -and $null -ne $script:WinTaskCached) {
        return $script:WinTaskCached
    }
    $exists = $false
    try {
        $t = Get-ScheduledTask -TaskName "IndianMarketScreenerPreMarket" -ErrorAction SilentlyContinue
        if ($null -ne $t) { $exists = $true }
    } catch { }
    $script:WinTaskCached = $exists
    $script:WinTaskCheckedAt = Get-Date
    return $exists
}

function Invoke-PreMarketTick {
    if ($null -ne $script:BgJob) {
        if ($script:BgJob.State -eq "Completed" -or $script:BgJob.State -eq "Failed" -or $script:BgJob.State -eq "Stopped") {
            try { Receive-Job -Job $script:BgJob -ErrorAction SilentlyContinue | Out-Null } catch { }
            try { Remove-Job -Job $script:BgJob -Force -ErrorAction SilentlyContinue } catch { }
            $script:BgJob = $null
            $script:DetailCache.Clear()
            $script:AutoRefreshState = "idle"
            Write-Host "[$(Get-Date -Format 'HH:mm:ss')] Pre-market background refresh finished." -ForegroundColor Green
        }
        return
    }

    $now = Get-Date
    if ($now.DayOfWeek -eq [DayOfWeek]::Saturday -or $now.DayOfWeek -eq [DayOfWeek]::Sunday) { return }
    $todayStr = $now.ToString("yyyy-MM-dd")
    $cutoffToday = $now.Date.AddHours(8).AddMinutes(30)
    if ($now -lt $cutoffToday) { return }
    if ($script:LastAutoRefreshDate -eq $todayStr) { return }

    $metaTs = Get-MetadataTimestamp
    if ($null -ne $metaTs -and $metaTs -ge $cutoffToday) {
        $script:LastAutoRefreshDate = $todayStr
        return
    }

    Write-Host "[$(Get-Date -Format 'HH:mm:ss')] Triggering pre-market data update before/for today's market session..." -ForegroundColor Cyan
    $script:LastAutoRefreshDate = $todayStr
    $script:AutoRefreshState = "running"
    $script:BgJob = Start-Job -ScriptBlock {
        param($scriptPath, $outDir)
        powershell -NoProfile -ExecutionPolicy Bypass -File $scriptPath -OutDir $outDir
    } -ArgumentList $FetchScript, $DataDir
}

Write-Host "Indian Equity Market Dashboard running at $prefix" -ForegroundColor Green
Write-Host "Pre-Market Auto-Sync scheduled for 08:30 AM IST (Mon-Fri)" -ForegroundColor Cyan
Write-Host "Press Ctrl+C to stop the server." -ForegroundColor Gray
if ($OpenBrowser) {
    Start-Process $prefix
}

Invoke-PreMarketTick

try {
    $ar = $listener.BeginGetContext($null, $null)
    while ($listener.IsListening) {
        if (-not $ar.AsyncWaitHandle.WaitOne(15000)) {
            Invoke-PreMarketTick
            continue
        }
        $ctx = $listener.EndGetContext($ar)
        $ar = $listener.BeginGetContext($null, $null)
        $req = $ctx.Request
        $path = $req.Url.AbsolutePath

        try {
            if ($path -eq "/api/companies") {
                $masterPath = Join-Path $DataDir "companies_master.json"
                $metaPath = Join-Path $DataDir "metadata.json"
                if (!(Test-Path $masterPath)) {
                    Send-Json -Context $ctx -StatusCode 200 -Obj @{ ready = $false; metadata = $null; companies = @() }
                } else {
                    $masterRaw = [System.IO.File]::ReadAllText($masterPath, [System.Text.Encoding]::UTF8)
                    $metaRaw = if (Test-Path $metaPath) { [System.IO.File]::ReadAllText($metaPath, [System.Text.Encoding]::UTF8) } else { "null" }
                    $payload = "{`"ready`":true,`"metadata`":$metaRaw,`"companies`":$masterRaw}"
                    $bytes = [System.Text.Encoding]::UTF8.GetBytes($payload)
                    Send-Response -Context $ctx -StatusCode 200 -ContentType "application/json; charset=utf-8" -Bytes $bytes
                }
            }
            elseif ($path -eq "/api/schedule-status") {
                $metaTs = Get-MetadataTimestamp
                Send-Json -Context $ctx -StatusCode 200 -Obj @{
                    preMarketTime = "08:30 IST (Mon-Fri)"
                    marketOpenTime = "09:15 IST"
                    autoRefreshState = $script:AutoRefreshState
                    nextPreMarketRun = (Get-NextPreMarketRun)
                    lastGeneratedAt = if ($metaTs) { $metaTs.ToString("yyyy-MM-ddTHH:mm:ss") } else { $null }
                    windowsTaskInstalled = (Test-WindowsPreMarketTask)
                }
            }
            elseif ($path -eq "/api/metadata") {
                $metaPath = Join-Path $DataDir "metadata.json"
                if (Test-Path $metaPath) {
                    $bytes = [System.IO.File]::ReadAllBytes($metaPath)
                    Send-Response -Context $ctx -StatusCode 200 -ContentType "application/json; charset=utf-8" -Bytes $bytes
                } else {
                    Send-Json -Context $ctx -StatusCode 404 -Obj @{ error = "No metadata found" }
                }
            }
            elseif ($path -eq "/api/export.csv") {
                $csvPath = Join-Path $DataDir "companies_master.csv"
                if (Test-Path $csvPath) {
                    $bytes = [System.IO.File]::ReadAllBytes($csvPath)
                    Send-Response -Context $ctx -StatusCode 200 -ContentType "text/csv; charset=utf-8" -Bytes $bytes -ExtraHeaderName "Content-Disposition" -ExtraHeaderValue "attachment; filename=`"nse_bse_companies_fundamentals.csv`""
                } else {
                    Send-Json -Context $ctx -StatusCode 404 -Obj @{ error = "CSV not generated yet" }
                }
            }
            elseif ($path -eq "/api/refresh" -and $req.HttpMethod -eq "POST") {
                $out = & $FetchScript -OutDir $DataDir | Out-String
                $script:DetailCache.Clear()
                $metaPath = Join-Path $DataDir "metadata.json"
                if (Test-Path $metaPath) {
                    $bytes = [System.IO.File]::ReadAllBytes($metaPath)
                    Send-Response -Context $ctx -StatusCode 200 -ContentType "application/json; charset=utf-8" -Bytes $bytes
                } else {
                    Send-Json -Context $ctx -StatusCode 200 -Obj @{ ok = $true; output = $out }
                }
            }
            elseif ($path -eq "/api/live-prices" -and $req.HttpMethod -eq "POST") {
                $res = Sync-LivePrices
                Send-Json -Context $ctx -StatusCode 200 -Obj $res
            }
            elseif ($path -eq "/api/alerts") {
                $alertsPath = Join-Path $DataDir "alerts.json"
                if ($req.HttpMethod -eq "GET") {
                    $rawArr = if (Test-Path $alertsPath) { ([System.IO.File]::ReadAllText($alertsPath, [System.Text.Encoding]::UTF8)).Trim() } else { "[]" }
                    if ([string]::IsNullOrWhiteSpace($rawArr) -or -not $rawArr.StartsWith("[")) { $rawArr = "[]" }
                    $bytes = [System.Text.Encoding]::UTF8.GetBytes("{`"ok`":true,`"alerts`":$rawArr}")
                    Send-Response -Context $ctx -StatusCode 200 -ContentType "application/json; charset=utf-8" -Bytes $bytes
                } elseif ($req.HttpMethod -eq "POST") {
                    $sr = New-Object System.IO.StreamReader($req.InputStream, [System.Text.Encoding]::UTF8)
                    $body = $sr.ReadToEnd()
                    $parsed = $script:JS.DeserializeObject($body)
                    $arr = if ($parsed -and $parsed.ContainsKey("alerts")) { $parsed["alerts"] } else { @() }
                    $jsonOut = if ($null -eq $arr -or $arr.Count -eq 0) { "[]" } else { $script:JS.Serialize($arr) }
                    if (-not $jsonOut.StartsWith("[")) { throw "Invalid alerts payload" }
                    [System.IO.File]::WriteAllText($alertsPath, $jsonOut, $script:Utf8NoBom)
                    Send-Json -Context $ctx -StatusCode 200 -Obj @{ ok = $true; count = $arr.Count }
                } else {
                    Send-Json -Context $ctx -StatusCode 405 -Obj @{ error = "Method not allowed" }
                }
            }
            elseif ($path -eq "/api/company-detail") {
                $qs = [System.Web.HttpUtility]::ParseQueryString($req.Url.Query)
                $sym = $qs["symbol"]
                $bse = $qs["bseCode"]
                $sid = $qs["sid"]
                $detail = Get-CompanyDetail -Symbol $sym -BseCode $bse -Sid $sid
                Send-Json -Context $ctx -StatusCode 200 -Obj $detail
            }
            elseif ($path -eq "/api/news") {
                $qs = [System.Web.HttpUtility]::ParseQueryString($req.Url.Query)
                $force = ($qs["refresh"] -eq "1")
                $newsRes = Get-MarketNews -ForceRefresh $force
                Send-Json -Context $ctx -StatusCode 200 -Obj $newsRes
            }
            elseif ($path -eq "/api/events") {
                $qs = [System.Web.HttpUtility]::ParseQueryString($req.Url.Query)
                $force = ($qs["refresh"] -eq "1")
                $evRes = Get-CorporateEvents -ForceRefresh $force
                Send-Json -Context $ctx -StatusCode 200 -Obj $evRes
            }
            else {
                $relPath = if ($path -eq "/" -or [string]::IsNullOrEmpty($path)) { "index.html" } else { $path.TrimStart("/") }
                $relPath = $relPath -replace "/", "\"
                $fullPath = [System.IO.Path]::GetFullPath((Join-Path $WebDir $relPath))
                $webRootFull = [System.IO.Path]::GetFullPath($WebDir)
                if (-not $fullPath.StartsWith($webRootFull) -or !(Test-Path $fullPath -PathType Leaf)) {
                    $notFound = [System.Text.Encoding]::UTF8.GetBytes("Not Found")
                    Send-Response -Context $ctx -StatusCode 404 -ContentType "text/plain" -Bytes $notFound
                } else {
                    $ext = [System.IO.Path]::GetExtension($fullPath).ToLowerInvariant()
                    $mime = switch ($ext) {
                        ".html" { "text/html; charset=utf-8" }
                        ".css"  { "text/css; charset=utf-8" }
                        ".js"   { "application/javascript; charset=utf-8" }
                        ".json" { "application/json; charset=utf-8" }
                        ".svg"  { "image/svg+xml" }
                        ".png"  { "image/png" }
                        default { "application/octet-stream" }
                    }
                    $bytes = [System.IO.File]::ReadAllBytes($fullPath)
                    Send-Response -Context $ctx -StatusCode 200 -ContentType $mime -Bytes $bytes
                }
            }
        } catch {
            Send-Json -Context $ctx -StatusCode 500 -Obj @{ error = $_.Exception.Message }
        }
        Invoke-PreMarketTick
    }
} finally {
    if ($null -ne $script:BgJob) {
        try { Stop-Job -Job $script:BgJob -ErrorAction SilentlyContinue } catch { }
        try { Remove-Job -Job $script:BgJob -Force -ErrorAction SilentlyContinue } catch { }
    }
    $listener.Stop()
    $listener.Close()
}
