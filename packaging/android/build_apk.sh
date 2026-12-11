#!/usr/bin/env bash
# يبني ملف APK لأندرويد. يحتاج Java 17 ووصولًا إلى الإنترنت لتنزيل Android SDK.
set -euo pipefail
cd "$(dirname "$0")"
rm -rf src/nmdp_app/nmdp && mkdir -p src/nmdp_app/nmdp
for d in apps config standalone static templates manage.py; do cp -r "../../$d" src/nmdp_app/nmdp/; done
find src/nmdp_app/nmdp -name __pycache__ -prune -exec rm -rf {} +
pip install "briefcase>=0.3.20"
briefcase create android --no-input
briefcase build android --no-input
ls -la build/nmdp_app/android/gradle/app/build/outputs/apk/debug/
