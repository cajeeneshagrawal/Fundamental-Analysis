param(
    [string]$OutDir = ""
)

$ErrorActionPreference = "Stop"
if ([string]::IsNullOrWhiteSpace($OutDir)) {
    $baseDir = if ($PSScriptRoot) { Split-Path -Parent $PSScriptRoot } else { (Get-Location).Path }
    $OutDir = Join-Path $baseDir "data"
}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
[Net.ServicePointManager]::DefaultConnectionLimit = 16

Add-Type -AssemblyName System.Web.Extensions
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

if (!(Test-Path $OutDir)) {
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}

$script:UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
$script:Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$script:JS = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$script:JS.MaxJsonLength = [int]::MaxValue
$script:JS.RecursionLimit = 100

function Invoke-HttpBytes {
    param([string]$Url, [string]$Referer = $null, [int]$TimeoutMs = 25000)
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Method = "GET"
    $req.UserAgent = $script:UA
    $req.Timeout = $TimeoutMs
    $req.ReadWriteTimeout = $TimeoutMs
    $req.AutomaticDecompression = [System.Net.DecompressionMethods]::GZip -bor [System.Net.DecompressionMethods]::Deflate
    if ($Referer) { $req.Referer = $Referer }
    $resp = $req.GetResponse()
    try {
        $st = $resp.GetResponseStream()
        $ms = New-Object System.IO.MemoryStream
        $st.CopyTo($ms)
        return $ms.ToArray()
    } finally {
        $resp.Close()
    }
}

function Invoke-HttpPostJson {
    param([string]$Url, [string]$JsonBody, [int]$TimeoutMs = 30000)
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

function ConvertTo-Num {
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

function Get-NormName {
    param([string]$Name)
    if ([string]::IsNullOrWhiteSpace($Name)) { return "" }
    $s = $Name.ToUpperInvariant().Replace("&", " AND ")
    $s = [regex]::Replace($s, "\b(LIMITED|LTD|PVT|PRIVATE|INDIA|THE|CORP|CORPORATION|CO|INC|PLC)\b", " ")
    return [regex]::Replace($s, "[^A-Z0-9]", "")
}

function Test-NonEquity {
    param([string]$Name, [string]$Series = "")
    if (-not [string]::IsNullOrWhiteSpace($Series)) {
        $s = $Series.Trim().ToUpperInvariant()
        if ($s -in @("GB", "GS", "SG", "DR")) { return $true }
        if ($s.Length -eq 2 -and $s.StartsWith("N")) { return $true }
    }
    if (-not [string]::IsNullOrWhiteSpace($Name)) {
        $u = $Name.ToUpperInvariant()
        if ($u -match "(\bETF\b|GOLD BOND|GOLDBONDS|MUTUAL FUND|NIFTY 50|NIFTY50|SENSEX|BEES\b|SOVEREIGN GOLD|\bREIT\b|\bINVIT\b)") {
            if ($u -notmatch "BEESTON") { return $true }
        }
    }
    return $false
}

$byKey = New-Object 'System.Collections.Generic.Dictionary[string, System.Collections.Hashtable]' ([System.StringComparer]::OrdinalIgnoreCase)
$nseSymToKey = New-Object 'System.Collections.Generic.Dictionary[string, string]' ([System.StringComparer]::OrdinalIgnoreCase)
$bseSymToKey = New-Object 'System.Collections.Generic.Dictionary[string, string]' ([System.StringComparer]::OrdinalIgnoreCase)
$bseCodeToKey = New-Object 'System.Collections.Generic.Dictionary[string, string]' ([System.StringComparer]::OrdinalIgnoreCase)
$normNameToKey = New-Object 'System.Collections.Generic.Dictionary[string, string]' ([System.StringComparer]::OrdinalIgnoreCase)

function Get-OrCreateRec {
    param([string]$Key)
    $rec = $null
    if ($byKey.TryGetValue($Key, [ref]$rec)) { return $rec }
    $rec = @{
        id = $Key
        isin = $null
        nseSymbol = $null
        nseSeries = $null
        bseCode = $null
        bseSymbol = $null
        bseGroup = $null
        tickertapeSid = $null
        tickertapeSlug = $null
        primarySymbol = $null
        name = $null
        exchange = $null
        sector = $null
        industry = $null
        listingDate = $null
        faceValue = $null
        price = $null
        prevClose = $null
        changePct = $null
        volume = $null
        turnoverCr = $null
        marketCapCr = $null
        eps = $null
        revenueGrowth1Y = $null
        revenueGrowth5Y = $null
        netProfitGrowth1Y = $null
        epsGrowth1Y = $null
        ebitdaGrowth1Y = $null
        roe = $null
        roce = $null
        roic = $null
        debtToEquity = $null
        opmEbitdaPct = $null
        opmEbitPct = $null
        netProfitMarginPct = $null
        peRatio = $null
        pbRatio = $null
        bookValuePerShare = $null
        freeCashFlowCr = $null
        operatingCashFlowCr = $null
        capexCr = $null
        promoterHoldingPct = $null
        promoterPledgedTotalPct = $null
        promoterPledgedOfHoldingPct = $null
        fiiHoldingPct = $null
        fiiChange3MPct = $null
        fiiChange6MPct = $null
        diiHoldingPct = $null
        diiChange3MPct = $null
        diiChange6MPct = $null
        instChange3MPct = $null
        instChange6MPct = $null
        mfHoldingPct = $null
        mfChange3MPct = $null
        mfChange6MPct = $null
        promoterChange3MPct = $null
        promoterChange6MPct = $null
        insuranceHoldingPct = $null
        retailHoldingPct = $null
        dividendYieldPct = $null
        sources = (New-Object 'System.Collections.Generic.List[string]')
    }
    $byKey[$Key] = $rec
    return $rec
}

function Add-RecSource {
    param($Rec, [string]$Src)
    if (-not $Rec["sources"].Contains($Src)) { $Rec["sources"].Add($Src) }
}

function Set-IfNull {
    param($Rec, [string]$Field, $Val)
    if ($null -eq $Val) { return }
    if ($Val -is [string] -and [string]::IsNullOrWhiteSpace($Val)) { return }
    $cur = $Rec[$Field]
    if ($null -eq $cur -or ($cur -is [string] -and [string]::IsNullOrWhiteSpace($cur))) {
        $Rec[$Field] = $Val
    }
}

$logLines = New-Object 'System.Collections.Generic.List[string]'
$nseBhavDate = $null
$bseBhavDate = $null

# 1. NSE EQUITY_L.csv
Write-Host "[1/5] Fetching NSE EQUITY_L.csv..." -ForegroundColor Cyan
try {
    $eqBytes = Invoke-HttpBytes -Url "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
    $eqText = [System.Text.Encoding]::UTF8.GetString($eqBytes)
    [System.IO.File]::WriteAllText((Join-Path $OutDir "nse_equity_list.csv"), $eqText, $script:Utf8NoBom)
    $eqLines = ($eqText -split "`r?`n") | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    if ($eqLines.Count -gt 1) {
        $eqLines[0] = (($eqLines[0] -split ",") | ForEach-Object { $_.Trim() }) -join ","
        $eqRows = ($eqLines -join "`n") | ConvertFrom-Csv
        $cnt = 0
        foreach ($row in $eqRows) {
            $isin = ($row.'ISIN NUMBER' + "").Trim()
            if ([string]::IsNullOrEmpty($isin) -or -not $isin.StartsWith("INE")) { continue }
            $sym = ($row.SYMBOL + "").Trim()
            $name = ($row.'NAME OF COMPANY' + "").Trim()
            $series = ($row.SERIES + "").Trim()
            if (Test-NonEquity $name $series) { continue }

            $rec = Get-OrCreateRec $isin
            $rec["isin"] = $isin
            $rec["nseSymbol"] = $sym
            $rec["nseSeries"] = $series
            $rec["primarySymbol"] = $sym
            $rec["name"] = $name
            $rec["listingDate"] = ($row.'DATE OF LISTING' + "").Trim()
            $rec["faceValue"] = ConvertTo-Num $row.'FACE VALUE' 2
            Add-RecSource $rec "NSE"

            if ($sym) { $nseSymToKey[$sym] = $isin }
            $nn = Get-NormName $name
            if ($nn -and -not $normNameToKey.ContainsKey($nn)) { $normNameToKey[$nn] = $isin }
            $cnt++
        }
        $logLines.Add("NSE EQUITY_L loaded: $cnt")
    }
} catch {
    $logLines.Add("NSE EQUITY_L error: $($_.Exception.Message)")
}

# 2. NSE Latest UDiFF BhavCopy
Write-Host "[2/5] Fetching latest NSE UDiFF BhavCopy..." -ForegroundColor Cyan
for ($d = 0; $d -lt 10; $d++) {
    $dt = (Get-Date).Date.AddDays(-$d)
    if ($dt.DayOfWeek -eq [DayOfWeek]::Saturday -or $dt.DayOfWeek -eq [DayOfWeek]::Sunday) { continue }
    $dateStr = $dt.ToString("yyyyMMdd")
    $url = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_${dateStr}_F_0000.csv.zip"
    try {
        $zipBytes = Invoke-HttpBytes -Url $url
        $ms = New-Object System.IO.MemoryStream(, $zipBytes)
        $zip = New-Object System.IO.Compression.ZipArchive($ms, [System.IO.Compression.ZipArchiveMode]::Read)
        if ($zip.Entries.Count -gt 0) {
            $sr = New-Object System.IO.StreamReader($zip.Entries[0].Open(), [System.Text.Encoding]::UTF8)
            $csvText = $sr.ReadToEnd()
            $sr.Close()
            $zip.Dispose()
            [System.IO.File]::WriteAllText((Join-Path $OutDir "nse_bhavcopy.csv"), $csvText, $script:Utf8NoBom)
            $rows = $csvText | ConvertFrom-Csv
            $cnt = 0
            foreach ($row in $rows) {
                $isin = ($row.ISIN + "").Trim()
                if ([string]::IsNullOrEmpty($isin) -or -not $isin.StartsWith("INE")) { continue }
                $sym = ($row.TckrSymb + "").Trim()
                $series = ($row.SctySrs + "").Trim()
                $name = ($row.FinInstrmNm + "").Trim()
                if (Test-NonEquity $name $series) { continue }

                $rec = Get-OrCreateRec $isin
                $rec["isin"] = $isin
                Set-IfNull $rec "nseSymbol" $sym
                Set-IfNull $rec "nseSeries" $series
                Set-IfNull $rec "primarySymbol" $sym
                Set-IfNull $rec "name" $name

                $cls = ConvertTo-Num $row.ClsPric 2
                $prev = ConvertTo-Num $row.PrvsClsgPric 2
                $vol = ConvertTo-Num $row.TtlTradgVol 0
                $val = ConvertTo-Num $row.TtlTrfVal
                if ($null -ne $cls) { $rec["price"] = $cls }
                if ($null -ne $prev) { $rec["prevClose"] = $prev }
                if ($null -ne $cls -and $null -ne $prev -and $prev -gt 0) {
                    $rec["changePct"] = [Math]::Round(($cls - $prev) / $prev * 100.0, 2)
                }
                if ($null -ne $vol) { $rec["volume"] = $vol }
                if ($null -ne $val) { $rec["turnoverCr"] = [Math]::Round($val / 10000000.0, 2) }
                Add-RecSource $rec "NSE"

                if ($sym) { $nseSymToKey[$sym] = $isin }
                $nn = Get-NormName $name
                if ($nn -and -not $normNameToKey.ContainsKey($nn)) { $normNameToKey[$nn] = $isin }
                $cnt++
            }
            $nseBhavDate = $dt.ToString("yyyy-MM-dd")
            $logLines.Add("NSE BhavCopy ($nseBhavDate) loaded: $cnt")
            break
        }
        $zip.Dispose()
    } catch { }
}

# 3. BSE Latest UDiFF BhavCopy
Write-Host "[3/5] Fetching latest BSE UDiFF BhavCopy..." -ForegroundColor Cyan
for ($d = 0; $d -lt 10; $d++) {
    $dt = (Get-Date).Date.AddDays(-$d)
    if ($dt.DayOfWeek -eq [DayOfWeek]::Saturday -or $dt.DayOfWeek -eq [DayOfWeek]::Sunday) { continue }
    $dateStr = $dt.ToString("yyyyMMdd")
    $url = "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_${dateStr}_F_0000.CSV"
    try {
        $bseBytes = Invoke-HttpBytes -Url $url -Referer "https://www.bseindia.com/"
        $csvText = [System.Text.Encoding]::UTF8.GetString($bseBytes)
        if (-not $csvText.Contains("FinInstrmId")) { continue }
        [System.IO.File]::WriteAllText((Join-Path $OutDir "bse_bhavcopy.csv"), $csvText, $script:Utf8NoBom)
        $rows = $csvText | ConvertFrom-Csv
        $cnt = 0
        foreach ($row in $rows) {
            $isin = ($row.ISIN + "").Trim()
            $instTp = ($row.FinInstrmTp + "").Trim()
            if ([string]::IsNullOrEmpty($isin) -or -not $isin.StartsWith("INE")) { continue }
            $bseCode = ($row.FinInstrmId + "").Trim()
            $bseSym = ($row.TckrSymb + "").Trim()
            $bseGrp = ($row.SctySrs + "").Trim()
            $name = ($row.FinInstrmNm + "").Trim()
            if ($instTp -ne "STK" -or (Test-NonEquity $name $bseGrp)) { continue }

            $rec = Get-OrCreateRec $isin
            $rec["isin"] = $isin
            $rec["bseCode"] = $bseCode
            $rec["bseSymbol"] = $bseSym
            $rec["bseGroup"] = $bseGrp
            $fallbackSym = if ($bseSym) { $bseSym } else { $bseCode }
            Set-IfNull $rec "primarySymbol" $fallbackSym
            Set-IfNull $rec "name" $name

            $cls = ConvertTo-Num $row.ClsPric 2
            $prev = ConvertTo-Num $row.PrvsClsgPric 2
            $vol = ConvertTo-Num $row.TtlTradgVol 0
            $val = ConvertTo-Num $row.TtlTrfVal
            if ($null -eq $rec["price"] -and $null -ne $cls) { $rec["price"] = $cls }
            if ($null -eq $rec["prevClose"] -and $null -ne $prev) { $rec["prevClose"] = $prev }
            if ($null -eq $rec["changePct"] -and $null -ne $cls -and $null -ne $prev -and $prev -gt 0) {
                $rec["changePct"] = [Math]::Round(($cls - $prev) / $prev * 100.0, 2)
            }
            if ($null -eq $rec["volume"] -and $null -ne $vol) { $rec["volume"] = $vol }
            if ($null -eq $rec["turnoverCr"] -and $null -ne $val) { $rec["turnoverCr"] = [Math]::Round($val / 10000000.0, 2) }
            Add-RecSource $rec "BSE"

            if ($bseSym) { $bseSymToKey[$bseSym] = $isin }
            if ($bseCode) { $bseCodeToKey[$bseCode] = $isin }
            $nn = Get-NormName $name
            if ($nn -and -not $normNameToKey.ContainsKey($nn)) { $normNameToKey[$nn] = $isin }
            $cnt++
        }
        $bseBhavDate = $dt.ToString("yyyy-MM-dd")
        $logLines.Add("BSE BhavCopy ($bseBhavDate) loaded: $cnt")
        break
    } catch { }
}

# 4. TradingView India Market Scanner (NSE + BSE)
Write-Host "[4/5] Fetching TradingView India NSE & BSE fundamentals..." -ForegroundColor Cyan
foreach ($ex in @("NSE", "BSE")) {
    try {
        $rangeEnd = if ($ex -eq "NSE") { 5000 } else { 6500 }
        $payload = "{`"filter`":[{`"left`":`"exchange`",`"operation`":`"equal`",`"right`":`"$ex`"},{`"left`":`"type`",`"operation`":`"in_range`",`"right`":[`"stock`",`"dr`"]}],`"options`":{`"lang`":`"en`"},`"markets`":[`"india`"],`"columns`":[`"name`",`"description`",`"exchange`",`"sector`",`"industry`",`"close`",`"change`",`"volume`",`"market_cap_basic`",`"earnings_per_share_basic_ttm`",`"total_revenue_yoy_growth_ttm`",`"total_revenue_yoy_growth_fy`",`"net_income_yoy_growth_ttm`",`"net_income_yoy_growth_fy`",`"return_on_equity`",`"return_on_invested_capital`",`"debt_to_equity`",`"operating_margin`",`"price_earnings_ttm`",`"price_book_ratio`",`"free_cash_flow_ttm`",`"free_cash_flow_fy`"],`"sort`":{`"sortBy`":`"market_cap_basic`",`"sortOrder`":`"desc`"},`"range`":[0,$rangeEnd]}"
        $respJson = Invoke-HttpPostJson -Url "https://scanner.tradingview.com/india/scan" -JsonBody $payload
        $parsed = $script:JS.DeserializeObject($respJson)
        $data = $parsed["data"]
        $cnt = 0
        $matched = 0
        foreach ($item in $data) {
            $d = $item["d"]
            $sym = if ($null -ne $d[0]) { $d[0].ToString().Trim() } else { "" }
            $desc = if ($null -ne $d[1]) { $d[1].ToString().Trim() } else { "" }
            if ([string]::IsNullOrEmpty($sym) -or (Test-NonEquity $desc)) { continue }
            $cnt++

            $key = $null
            if ($ex -eq "NSE" -and $nseSymToKey.ContainsKey($sym)) { $key = $nseSymToKey[$sym] }
            elseif ($ex -eq "BSE" -and $bseSymToKey.ContainsKey($sym)) { $key = $bseSymToKey[$sym] }
            elseif ($ex -eq "BSE" -and $bseCodeToKey.ContainsKey($sym)) { $key = $bseCodeToKey[$sym] }
            else {
                $nn = Get-NormName $desc
                if ($nn -and $normNameToKey.ContainsKey($nn)) { $key = $normNameToKey[$nn] }
            }

            if ($null -eq $key) { $key = "TV:${ex}:${sym}" } else { $matched++ }

            $rec = Get-OrCreateRec $key
            if ($ex -eq "NSE") {
                Set-IfNull $rec "nseSymbol" $sym
                $nseSymToKey[$sym] = $key
            } else {
                Set-IfNull $rec "bseSymbol" $sym
                $bseSymToKey[$sym] = $key
            }
            Set-IfNull $rec "primarySymbol" $sym
            if ($null -eq $rec["name"] -or ($rec["name"].Length -le 30 -and $desc.Length -gt $rec["name"].Length)) {
                if ($desc) { $rec["name"] = $desc }
            }
            Set-IfNull $rec "sector" $d[3]
            Set-IfNull $rec "industry" $d[4]
            Set-IfNull $rec "price" (ConvertTo-Num $d[5] 2)
            Set-IfNull $rec "changePct" (ConvertTo-Num $d[6] 2)
            Set-IfNull $rec "volume" (ConvertTo-Num $d[7] 0)

            $mcapInr = ConvertTo-Num $d[8]
            if ($null -ne $mcapInr) { Set-IfNull $rec "marketCapCr" ([Math]::Round($mcapInr / 10000000.0, 2)) }
            Set-IfNull $rec "eps" (ConvertTo-Num $d[9] 2)

            $revGr = ConvertTo-Num $d[10] 2
            if ($null -eq $revGr) { $revGr = ConvertTo-Num $d[11] 2 }
            Set-IfNull $rec "revenueGrowth1Y" $revGr

            $netIncGr = ConvertTo-Num $d[12] 2
            if ($null -eq $netIncGr) { $netIncGr = ConvertTo-Num $d[13] 2 }
            if ($null -ne $netIncGr) { $rec["netProfitGrowth1Y"] = $netIncGr }

            Set-IfNull $rec "roe" (ConvertTo-Num $d[14] 2)
            $roic = ConvertTo-Num $d[15] 2
            if ($null -ne $roic) { $rec["roic"] = $roic }
            Set-IfNull $rec "debtToEquity" (ConvertTo-Num $d[16] 2)
            $opmEbit = ConvertTo-Num $d[17] 2
            if ($null -ne $opmEbit) { $rec["opmEbitPct"] = $opmEbit }
            Set-IfNull $rec "peRatio" (ConvertTo-Num $d[18] 2)
            Set-IfNull $rec "pbRatio" (ConvertTo-Num $d[19] 2)

            $fcfInr = ConvertTo-Num $d[20]
            if ($null -eq $fcfInr) { $fcfInr = ConvertTo-Num $d[21] }
            if ($null -ne $fcfInr) { Set-IfNull $rec "freeCashFlowCr" ([Math]::Round($fcfInr / 10000000.0, 2)) }

            Add-RecSource $rec $ex
            Add-RecSource $rec "TradingView"
            $nn2 = Get-NormName $desc
            if ($nn2 -and -not $normNameToKey.ContainsKey($nn2)) { $normNameToKey[$nn2] = $key }
        }
        $logLines.Add("TradingView $ex loaded: $cnt (matched existing: $matched)")
    } catch {
        $logLines.Add("TradingView $ex error: $($_.Exception.Message)")
    }
}

# 5. Tickertape Screener API
Write-Host "[5/5] Fetching Tickertape fundamentals, ROCE, FCF & Promoter Pledging..." -ForegroundColor Cyan
try {
    $offset = 0
    $pageSize = 1000
    $totalExpected = 10000
    $ttCount = 0
    $ttMatched = 0

    while ($offset -lt $totalExpected) {
        $ttPayload = "{`"match`":{},`"sortBy`":`"mrktCapf`",`"sortOrder`":-1,`"project`":[`"subindustry`",`"mrktCapf`",`"lastPrice`",`"incEps`",`"rvng`",`"5YrevChg`",`"epsg`",`"ebitg`",`"roe`",`"roce`",`"dbtEqt`",`"aopm`",`"pftMrg`",`"apef`",`"ttmPe`",`"pbr`",`"bookValue`",`"cafFcf`",`"cafCfoa`",`"cafCexp`",`"strown`",`"strown3`",`"chPromHldng6M`",`"promShrPled`",`"forInstHldng`",`"forInstHldng3M`",`"forInstHldng6M`",`"domInstHldng`",`"domInstHldng3M`",`"domInstHldng6M`",`"instown`",`"instown3`",`"chMutHldng6M`",`"insHolding`",`"retailHolding`",`"divDps`",`"expenseRatio`"],`"offset`":$offset,`"count`":$pageSize}"
        $ttJson = Invoke-HttpPostJson -Url "https://api.tickertape.in/screener/query" -JsonBody $ttPayload
        $parsed = $script:JS.DeserializeObject($ttJson)
        $dataObj = $parsed["data"]
        $totalExpected = [int]$dataObj["stats"]["count"]
        $results = $dataObj["results"]
        if ($null -eq $results -or $results.Count -eq 0) { break }

        foreach ($item in $results) {
            $sid = if ($null -ne $item["sid"]) { $item["sid"].ToString() } else { "" }
            $stock = $item["stock"]
            $info = $stock["info"]
            $ar = $stock["advancedRatios"]
            $slug = if ($stock.ContainsKey("slug") -and $null -ne $stock["slug"]) { $stock["slug"].ToString() } else { "" }

            if ($ar.ContainsKey("expenseRatio") -and $null -ne $ar["expenseRatio"]) { continue }
            $ticker = if ($info.ContainsKey("ticker") -and $null -ne $info["ticker"]) { $info["ticker"].ToString().Trim() } else { "" }
            $name = if ($info.ContainsKey("name") -and $null -ne $info["name"]) { $info["name"].ToString().Trim() } else { "" }
            $sector = if ($info.ContainsKey("sector") -and $null -ne $info["sector"]) { $info["sector"].ToString().Trim() } else { "" }
            if (Test-NonEquity $name) { continue }

            $ttCount++
            $key = $null
            if ($ticker -and $nseSymToKey.ContainsKey($ticker)) { $key = $nseSymToKey[$ticker] }
            elseif ($ticker -and $bseSymToKey.ContainsKey($ticker)) { $key = $bseSymToKey[$ticker] }
            elseif ($ticker -and $bseCodeToKey.ContainsKey($ticker)) { $key = $bseCodeToKey[$ticker] }
            else {
                $nn = Get-NormName $name
                if ($nn -and $normNameToKey.ContainsKey($nn)) { $key = $normNameToKey[$nn] }
            }

            if ($null -eq $key) { continue }
            $ttMatched++

            $rec = $byKey[$key]
            $rec["tickertapeSid"] = $sid
            $rec["tickertapeSlug"] = $slug
            if ($name -and ($null -eq $rec["name"] -or ($rec["name"].Length -eq 30 -and $name.Length -gt 30))) { $rec["name"] = $name }
            if ($sector) { $rec["sector"] = $sector }
            if ($ar.ContainsKey("subindustry") -and $null -ne $ar["subindustry"]) { $rec["industry"] = $ar["subindustry"].ToString() }

            if ($ar.ContainsKey("lastPrice")) { Set-IfNull $rec "price" (ConvertTo-Num $ar["lastPrice"] 2) }
            $mc = if ($ar.ContainsKey("mrktCapf")) { ConvertTo-Num $ar["mrktCapf"] 2 } else { $null }
            if ($null -ne $mc) { $rec["marketCapCr"] = $mc }
            $eps = if ($ar.ContainsKey("incEps")) { ConvertTo-Num $ar["incEps"] 2 } else { $null }
            if ($null -ne $eps) { $rec["eps"] = $eps }
            $rv = if ($ar.ContainsKey("rvng")) { ConvertTo-Num $ar["rvng"] 2 } else { $null }
            if ($null -ne $rv) { $rec["revenueGrowth1Y"] = $rv }
            if ($ar.ContainsKey("5YrevChg")) { $rec["revenueGrowth5Y"] = ConvertTo-Num $ar["5YrevChg"] 2 }
            $eg = if ($ar.ContainsKey("epsg")) { ConvertTo-Num $ar["epsg"] 2 } else { $null }
            if ($null -ne $eg) {
                $rec["epsGrowth1Y"] = $eg
                Set-IfNull $rec "netProfitGrowth1Y" $eg
            }
            if ($ar.ContainsKey("ebitg")) { $rec["ebitdaGrowth1Y"] = ConvertTo-Num $ar["ebitg"] 2 }
            $roe = if ($ar.ContainsKey("roe")) { ConvertTo-Num $ar["roe"] 2 } else { $null }
            if ($null -ne $roe) { $rec["roe"] = $roe }
            $roce = if ($ar.ContainsKey("roce")) { ConvertTo-Num $ar["roce"] 2 } else { $null }
            if ($null -ne $roce) { $rec["roce"] = $roce }
            $de = if ($ar.ContainsKey("dbtEqt")) { ConvertTo-Num $ar["dbtEqt"] 2 } else { $null }
            if ($null -ne $de) { $rec["debtToEquity"] = $de }
            $opm = if ($ar.ContainsKey("aopm")) { ConvertTo-Num $ar["aopm"] 2 } else { $null }
            if ($null -ne $opm) { $rec["opmEbitdaPct"] = $opm }
            if ($ar.ContainsKey("pftMrg")) { $rec["netProfitMarginPct"] = ConvertTo-Num $ar["pftMrg"] 2 }

            $pe = if ($ar.ContainsKey("ttmPe")) { ConvertTo-Num $ar["ttmPe"] 2 } else { $null }
            if ($null -eq $pe -and $ar.ContainsKey("apef")) { $pe = ConvertTo-Num $ar["apef"] 2 }
            if ($null -ne $pe) { $rec["peRatio"] = $pe }

            $pb = if ($ar.ContainsKey("pbr")) { ConvertTo-Num $ar["pbr"] 2 } else { $null }
            if ($null -ne $pb) { $rec["pbRatio"] = $pb }
            if ($null -ne $rec["price"] -and $null -ne $rec["pbRatio"] -and $rec["pbRatio"] -gt 0) {
                $rec["bookValuePerShare"] = [Math]::Round([double]$rec["price"] / [double]$rec["pbRatio"], 2)
            }

            $fcf = if ($ar.ContainsKey("cafFcf")) { ConvertTo-Num $ar["cafFcf"] 2 } else { $null }
            if ($null -ne $fcf) { $rec["freeCashFlowCr"] = $fcf }
            if ($ar.ContainsKey("cafCfoa")) { $rec["operatingCashFlowCr"] = ConvertTo-Num $ar["cafCfoa"] 2 }
            if ($ar.ContainsKey("cafCexp")) { $rec["capexCr"] = ConvertTo-Num $ar["cafCexp"] 2 }

            $prom = if ($ar.ContainsKey("strown")) { ConvertTo-Num $ar["strown"] 2 } else { $null }
            $pledTot = if ($ar.ContainsKey("promShrPled")) { ConvertTo-Num $ar["promShrPled"] 2 } else { $null }
            if ($null -ne $prom) { $rec["promoterHoldingPct"] = $prom }
            if ($null -ne $pledTot) {
                $rec["promoterPledgedTotalPct"] = $pledTot
                if ($null -ne $prom -and $prom -gt 0) {
                    $rec["promoterPledgedOfHoldingPct"] = [Math]::Min(100.0, [Math]::Round($pledTot / $prom * 100.0, 2))
                } else {
                    $rec["promoterPledgedOfHoldingPct"] = 0.0
                }
            }

            $fii3 = if ($ar.ContainsKey("forInstHldng3M")) { ConvertTo-Num $ar["forInstHldng3M"] 2 } else { $null }
            $fii6 = if ($ar.ContainsKey("forInstHldng6M")) { ConvertTo-Num $ar["forInstHldng6M"] 2 } else { $null }
            $dii3 = if ($ar.ContainsKey("domInstHldng3M")) { ConvertTo-Num $ar["domInstHldng3M"] 2 } else { $null }
            $dii6 = if ($ar.ContainsKey("domInstHldng6M")) { ConvertTo-Num $ar["domInstHldng6M"] 2 } else { $null }
            if ($ar.ContainsKey("forInstHldng")) { $rec["fiiHoldingPct"] = ConvertTo-Num $ar["forInstHldng"] 2 }
            if ($null -ne $fii3) { $rec["fiiChange3MPct"] = $fii3 }
            if ($null -ne $fii6) { $rec["fiiChange6MPct"] = $fii6 }
            if ($ar.ContainsKey("domInstHldng")) { $rec["diiHoldingPct"] = ConvertTo-Num $ar["domInstHldng"] 2 }
            if ($null -ne $dii3) { $rec["diiChange3MPct"] = $dii3 }
            if ($null -ne $dii6) { $rec["diiChange6MPct"] = $dii6 }
            if ($null -ne $fii3 -or $null -ne $dii3) {
                $vFii3 = if ($null -ne $fii3) { [double]$fii3 } else { 0.0 }
                $vDii3 = if ($null -ne $dii3) { [double]$dii3 } else { 0.0 }
                $rec["instChange3MPct"] = [Math]::Round($vFii3 + $vDii3, 2)
            }
            if ($null -ne $fii6 -or $null -ne $dii6) {
                $vFii6 = if ($null -ne $fii6) { [double]$fii6 } else { 0.0 }
                $vDii6 = if ($null -ne $dii6) { [double]$dii6 } else { 0.0 }
                $rec["instChange6MPct"] = [Math]::Round($vFii6 + $vDii6, 2)
            }
            if ($ar.ContainsKey("instown")) { $rec["mfHoldingPct"] = ConvertTo-Num $ar["instown"] 2 }
            if ($ar.ContainsKey("instown3")) { $rec["mfChange3MPct"] = ConvertTo-Num $ar["instown3"] 2 }
            if ($ar.ContainsKey("chMutHldng6M")) { $rec["mfChange6MPct"] = ConvertTo-Num $ar["chMutHldng6M"] 2 }
            if ($ar.ContainsKey("strown3")) { $rec["promoterChange3MPct"] = ConvertTo-Num $ar["strown3"] 2 }
            if ($ar.ContainsKey("chPromHldng6M")) { $rec["promoterChange6MPct"] = ConvertTo-Num $ar["chPromHldng6M"] 2 }
            if ($ar.ContainsKey("insHolding")) { $rec["insuranceHoldingPct"] = ConvertTo-Num $ar["insHolding"] 2 }
            if ($ar.ContainsKey("retailHolding")) { $rec["retailHoldingPct"] = ConvertTo-Num $ar["retailHolding"] 2 }
            if ($ar.ContainsKey("divDps")) { $rec["dividendYieldPct"] = ConvertTo-Num $ar["divDps"] 2 }

            Add-RecSource $rec "Tickertape"
        }
        $offset += $results.Count
    }
    $logLines.Add("Tickertape loaded: $ttCount, matched to NSE/BSE: $ttMatched")
} catch {
    $logLines.Add("Tickertape error: $($_.Exception.Message)")
}

# 6. Finalize exchange classification & sort by Market Cap descending
$finalList = New-Object 'System.Collections.Generic.List[object]'
$dualCount = 0
$nseOnlyCount = 0
$bseOnlyCount = 0

foreach ($kv in $byKey.GetEnumerator()) {
    $rec = $kv.Value
    $hasNse = -not [string]::IsNullOrWhiteSpace($rec["nseSymbol"])
    $hasBse = (-not [string]::IsNullOrWhiteSpace($rec["bseCode"])) -or (-not [string]::IsNullOrWhiteSpace($rec["bseSymbol"]))
    if (-not $hasNse -and -not $hasBse) { continue }

    if ($hasNse -and $hasBse) {
        $rec["exchange"] = "NSE & BSE"
        $dualCount++
    } elseif ($hasNse) {
        $rec["exchange"] = "NSE"
        $nseOnlyCount++
    } else {
        $rec["exchange"] = "BSE"
        $bseOnlyCount++
    }
    if ([string]::IsNullOrWhiteSpace($rec["primarySymbol"])) {
        $rec["primarySymbol"] = if ($hasNse) { $rec["nseSymbol"] } elseif ($rec["bseSymbol"]) { $rec["bseSymbol"] } else { $rec["bseCode"] }
    }
    $rec["sources"] = $rec["sources"].ToArray()
    $finalList.Add($rec)
}

$sorted = $finalList | Sort-Object -Property @{ Expression = { if ($null -ne $_["marketCapCr"]) { [double]$_["marketCapCr"] } else { -1.0 } }; Descending = $true }
$exportList = New-Object System.Collections.ArrayList
foreach ($item in $sorted) {
    $raw = $item.psobject.BaseObject
    if ($null -ne $raw) {
        [void]$exportList.Add($raw)
    }
}

Write-Host "Reconciling & exporting $($exportList.Count) NSE/BSE companies to JSON and CSV..." -ForegroundColor Green
# Write companies_master.json
$masterJson = $script:JS.Serialize($exportList)
if ($exportList.Count -gt 0 -and $masterJson.StartsWith("[null")) {
    throw "Serialization produced null elements unexpectedly."
}
[System.IO.File]::WriteAllText((Join-Path $OutDir "companies_master.json"), $masterJson, $script:Utf8NoBom)

# Write companies_master.csv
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
foreach ($rec in $sorted) {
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
[System.IO.File]::WriteAllText((Join-Path $OutDir "companies_master.csv"), $sb.ToString(), $script:Utf8NoBom)

$meta = @{
    generatedAt = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
    totalCompanies = $exportList.Count
    dualListedCount = $dualCount
    nseOnlyCount = $nseOnlyCount
    bseOnlyCount = $bseOnlyCount
    nseTotalCount = $dualCount + $nseOnlyCount
    bseTotalCount = $dualCount + $bseOnlyCount
    nseBhavCopyDate = $nseBhavDate
    bseBhavCopyDate = $bseBhavDate
    sources = [string[]]@(
        "NSE India Archives (EQUITY_L.csv & UDiFF BhavCopy)",
        "BSE India (UDiFF Equity BhavCopy)",
        "Tickertape Screener & Holdings API",
        "TradingView India Market Scanner",
        "Screener.in & Yahoo Finance (on-demand deep dive)"
    )
    log = ($logLines -join "`n")
}
$metaJson = $script:JS.Serialize($meta)
[System.IO.File]::WriteAllText((Join-Path $OutDir "metadata.json"), $metaJson, $script:Utf8NoBom)
Write-Output $metaJson
