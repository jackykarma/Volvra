#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="${1:?Usage: detect-test-tasks.sh <project_root>}"
cd "$PROJECT_ROOT"

if [[ -x ./gradlew ]]; then
  GRADLE=./gradlew
elif [[ -f ./gradlew ]]; then
  chmod +x ./gradlew
  GRADLE=./gradlew
else
  echo "No gradlew in $PROJECT_ROOT" >&2
  exit 1
fi

TASKS_OUT=$("$GRADLE" tasks --all 2>&1 || true)

unit_tasks=()
screenshot_tasks=()
connected_tasks=()

while IFS= read -r line; do
  task=$(echo "$line" | awk '{print $1}')
  [[ "$task" == :* ]] || continue
  if [[ "$task" =~ UnitTest$ ]] && [[ ! "$task" =~ AndroidTest ]]; then
    unit_tasks+=("$task")
  elif [[ "$task" =~ [Cc]onnected.*AndroidTest$ ]]; then
    connected_tasks+=("$task")
  elif [[ "$task" =~ [Ss]creenshot ]] || [[ "$task" =~ [Pp]aparazzi ]] || [[ "$task" =~ [Rr]oborazzi ]]; then
    screenshot_tasks+=("$task")
  fi
done <<< "$TASKS_OUT"

has_maestro=false
[[ -d .maestro ]] && has_maestro=true

compose=false
espresso=false
hilt=false
grep -rq "ui-test-junit4\|compose.ui:ui-test" . --include="*.gradle*" --include="*.toml" 2>/dev/null && compose=true || true
grep -rq "espresso-core\|androidx.test.espresso" . --include="*.gradle*" --include="*.toml" 2>/dev/null && espresso=true || true
grep -rq "hilt-android-testing\|HiltAndroidTest" . --include="*.gradle*" --include="*.kt" 2>/dev/null && hilt=true || true

export PROJECT_ROOT_ABS
PROJECT_ROOT_ABS=$(pwd)
export UNIT_JSON SCREEN_JSON CONN_JSON
UNIT_JSON=$(printf '%s\n' "${unit_tasks[@]:-}" | python3 -c "import sys,json; print(json.dumps([l for l in sys.stdin.read().splitlines() if l.strip()]))")
SCREEN_JSON=$(printf '%s\n' "${screenshot_tasks[@]:-}" | python3 -c "import sys,json; print(json.dumps([l for l in sys.stdin.read().splitlines() if l.strip()]))")
CONN_JSON=$(printf '%s\n' "${connected_tasks[@]:-}" | python3 -c "import sys,json; print(json.dumps([l for l in sys.stdin.read().splitlines() if l.strip()]))")

compose_py=$([ "$compose" = true ] && echo True || echo False)
espresso_py=$([ "$espresso" = true ] && echo True || echo False)
hilt_py=$([ "$hilt" = true ] && echo True || echo False)
maestro_py=$([ "$has_maestro" = true ] && echo True || echo False)

python3 <<PY
import json, os
print(json.dumps({
    "project_root": os.environ["PROJECT_ROOT_ABS"],
    "unit_tasks": json.loads(os.environ["UNIT_JSON"]),
    "screenshot_tasks": json.loads(os.environ["SCREEN_JSON"]),
    "connected_tasks": json.loads(os.environ["CONN_JSON"]),
    "has_maestro": $maestro_py,
    "detected_stack": {
        "compose_ui_tests": $compose_py,
        "espresso": $espresso_py,
        "hilt_android_test": $hilt_py,
        "maestro": $maestro_py,
    },
}, indent=2))
PY