#!/usr/bin/env bash
# 動いているか・準備ができているか・どれだけ使っているかを出す（何も変えない）
source "$(dirname "$0")/lib.sh"
wait_docker
step "サービス"
dc --profile lab ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
step "画面"
if curl -fsS "http://127.0.0.1:$(hub_port)/health" >/dev/null 2>/dev/null; then say "  応答あり: $(ui_url)"; else say "  応答なし"; fi
step "CPU・メモリ"
ids="$(dc ps -q)"
if [ -n "$ids" ]; then docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}' $ids; fi
step "記録の置き場"
du -sh "$(data_dir)" 2>/dev/null || say "  $(data_dir) はまだありません"
docker image ls "$(image_name)" --format '  イメージ {{.Repository}}:{{.Tag}} {{.Size}}（{{.CreatedSince}}）'
