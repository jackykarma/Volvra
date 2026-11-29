param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectRoot
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path $ProjectRoot).Path

$gradlew = Join-Path $ProjectRoot "gradlew.bat"
if (-not (Test-Path $gradlew)) {
    $gradlew = Join-Path $ProjectRoot "gradlew"
}
if (-not (Test-Path $gradlew)) {
    Write-Error "No gradlew or gradlew.bat in $ProjectRoot"
}

$lines = & $gradlew -p $ProjectRoot tasks --all 2>&1 | ForEach-Object { "$_" }

$unitTasks = [System.Collections.Generic.List[string]]::new()
$screenshotTasks = [System.Collections.Generic.List[string]]::new()
$connectedTasks = [System.Collections.Generic.List[string]]::new()

foreach ($line in $lines) {
    $t = $line.Trim()
    if ($t -notmatch '^:' ) { continue }
    $task = ($t -split '\s+')[0]
    if ($task -match 'UnitTest$' -and $task -notmatch 'AndroidTest') {
        [void]$unitTasks.Add($task)
    }
    elseif ($task -match 'connected.*AndroidTest$' -or $task -match 'Connected.*AndroidTest$') {
        [void]$connectedTasks.Add($task)
    }
    elseif ($task -match 'Screenshot' -or $task -match 'screenshot' -or $task -match 'Paparazzi' -or $task -match 'Roborazzi') {
        [void]$screenshotTasks.Add($task)
    }
}

$maestroDir = Join-Path $ProjectRoot ".maestro"
$hasMaestro = Test-Path $maestroDir

$stack = @{
    compose_ui_tests = $false
    espresso = $false
    hilt_android_test = $false
    maestro = $hasMaestro
}

$toml = Get-ChildItem -Path $ProjectRoot -Recurse -Filter "libs.versions.toml" -ErrorAction SilentlyContinue | Select-Object -First 1
$gradleFiles = Get-ChildItem -Path $ProjectRoot -Recurse -Include "build.gradle","build.gradle.kts" -ErrorAction SilentlyContinue | Select-Object -First 40

function Test-ContentHint([string]$pattern) {
    foreach ($f in $gradleFiles) {
        $c = Get-Content $f.FullName -Raw -ErrorAction SilentlyContinue
        if ($c -and $c -match $pattern) { return $true }
    }
    if ($toml) {
        $c = Get-Content $toml.FullName -Raw -ErrorAction SilentlyContinue
        if ($c -and $c -match $pattern) { return $true }
    }
    return $false
}

$stack.compose_ui_tests = Test-ContentHint "ui-test-junit4|compose.ui:ui-test"
$stack.espresso = Test-ContentHint "espresso-core|androidx.test.espresso"
$stack.hilt_android_test = Test-ContentHint "hilt-android-testing|HiltAndroidTest"

$out = @{
    project_root = $ProjectRoot
    unit_tasks = @($unitTasks | Sort-Object -Unique)
    screenshot_tasks = @($screenshotTasks | Sort-Object -Unique)
    connected_tasks = @($connectedTasks | Sort-Object -Unique)
    has_maestro = $hasMaestro
    detected_stack = $stack
}

$out | ConvertTo-Json -Depth 6