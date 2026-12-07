#!/bin/zsh
set -e

cd "$(dirname "$0")"

python3 examiner/build_verified_report.py --lab ../testbed/dam-lab

RUN_DIR=$(cat results/LATEST.txt)

if [[ ! -s "$RUN_DIR/research_findings_verified.html" ]]; then
    echo "Verified report missing. Original report preserved."
    exit 1
fi

rm -f "$RUN_DIR/research_findings.html"

# Friendly, relative link follows the original report whenever it is regenerated.
if [[ ! -e "$RUN_DIR/Modbus_Research_Report.html" ]]; then
    ln -s research_findings_verified.html "$RUN_DIR/Modbus_Research_Report.html"
fi
open "$RUN_DIR/Modbus_Research_Report.html"

echo "Verified report is ready."
