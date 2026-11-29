param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectRoot,
    [Parameter(Mandatory = $false)]
    [string]$RunDir
)

$ErrorActionPreference = "Continue"
$ProjectRoot = (Resolve-Path $ProjectRoot).Path

$testRoots = @(
    (Join-Path $ProjectRoot "build/test-results"),
    (Join-Path $ProjectRoot "build/outputs/androidTest-results")
)

Get-ChildItem -Path $ProjectRoot -Directory -Filter "build" -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
    $parent = $_.Parent.FullName
    $tr = Join-Path $parent "build/test-results"
    $atr = Join-Path $parent "build/outputs/androidTest-results"
    if (Test-Path $tr) { $testRoots += $tr }
    if (Test-Path $atr) { $testRoots += $atr }
}

$xmlFiles = @()
foreach ($root in ($testRoots | Select-Object -Unique)) {
    if (Test-Path $root) {
        $xmlFiles += Get-ChildItem -Path $root -Recurse -Filter "TEST-*.xml" -ErrorAction SilentlyContinue
    }
}

$total = 0
$failed = 0
$failures = [System.Collections.Generic.List[object]]::new()

foreach ($f in $xmlFiles) {
    try {
        [xml]$doc = Get-Content $f.FullName -Encoding UTF8
        $suite = $doc.testsuite
        if (-not $suite) { continue }
        $t = 0
        $fails = 0
        if ($suite.tests) { [int]::TryParse("$($suite.tests)", [ref]$t) | Out-Null }
        if ($suite.failures) { [int]::TryParse("$($suite.failures)", [ref]$fails) | Out-Null }
        if ($suite.errors) {
            $e = 0
            [int]::TryParse("$($suite.errors)", [ref]$e) | Out-Null
            $fails += $e
        }
        $total += $t
        $failed += $fails
        if ($fails -gt 0) {
            foreach ($case in $suite.testcase) {
                if ($case.failure -or $case.error) {
                    [void]$failures.Add([ordered]@{
                            classname = "$($case.classname)"
                            name      = "$($case.name)"
                            file      = $f.FullName
                            message   = "$(if ($case.failure) { $case.failure.message } else { $case.error.message })"
                        })
                }
            }
        }
    }
    catch {
        Write-Warning "Skip $($f.FullName): $_"
    }
}

$summary = [ordered]@{
    project_root  = $ProjectRoot
    junit_files   = @($xmlFiles | ForEach-Object { $_.FullName })
    tests_total   = $total
    tests_failed  = $failed
    first_failure = if ($failures.Count -gt 0) { $failures[0] } else { $null }
    failures      = @($failures | Select-Object -First 20)
}

$json = $summary | ConvertTo-Json -Depth 6
if ($RunDir) {
    $RunDir = (Resolve-Path $RunDir -ErrorAction SilentlyContinue)
    if (-not $RunDir) {
        New-Item -ItemType Directory -Path $RunDir -Force | Out-Null
        $RunDir = (Resolve-Path $RunDir).Path
    }
    $outPath = Join-Path $RunDir "junit-aggregate.json"
    Set-Content -Path $outPath -Value $json -Encoding UTF8
    Write-Output $outPath
}
else {
    Write-Output $json
}