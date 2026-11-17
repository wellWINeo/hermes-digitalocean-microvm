# Research: DigitalOcean MicroVM как терминальный бэкенд Hermes Agent

Дата: 2026-11-17. Режим: только исследование (без изменений конфигов/репозиториев/облачных ресурсов).
Источники — сырые страницы официальных доков (markdown-версии `index.html.md`, скачаны curl-ом) и исходники/метаданные репозитория NousResearch/hermes-agent. Локальные копии: `/home/o__ni/.hermes/cache/scratch/do-microvm/` (do-api.md, do-exec.md, do-lifecycle.md, do-files.md, do-net.txt, do-limits.txt, do-price.txt, do-features.txt, do-avail.md, hermes-base.py, hermes-backends.py, hermes-terminal_tool.py, hermes-provider.py, hermes-plugin-doc.txt, hermes-llms-full.txt).

---

## 1. DigitalOcean MicroVM API (авторитетный источник, не Droplets)

Базовый путь: `https://api.digitalocean.com/v2/microvms`; doctl-команды `doctl compute microvm` (нужен doctl ≥ v1.181.0; upload/download/url ≥ v2.0.1; access-token ≥ v2.3.0). Ответы оборачиваются в `microvm`, `microvms`, `checkpoint`, `checkpoints`, `url`, `access_token(s)`. Пагинация `page`/`per_page` (по умолчанию 25, максимум 200), стандартные `links`/`meta`, 429 при rate limit. Ошибки: `{"code": "NOT_FOUND", "message": "..."}`.
Источник: https://docs.digitalocean.com/products/microvms/reference/endpoints-and-commands/ (last verified 2026-11-16; локально do-api.md).

### 1.1 Эндпоинты (полный список из доков)
- `GET/POST /v2/microvms` — список (фильтры `region`, `name` (case-insensitive подстрока), `tag_name`, комбинируются через AND) / создание (201).
- `GET/PATCH/DELETE /v2/microvms/{id}` — get; PATCH меняет только `name`, `tags` (полная замена), `auto_pause.idle_timeout` (200); DELETE → 204 (400, пока creating или идёт checkpoint capture).
- `POST /v2/microvms/{id}/pause`, `POST .../resume` — идемпотентны (повтор в том же состоянии — успех), 400 в состояниях `creating`/`terminated`/`failed`; возвращаются по завершении смены состояния (do-pause.txt).
- `POST /v2/microvms/{id}/urls` (201), `DELETE .../urls/{url_id}` (204).
- `POST /v2/microvms/{id}/access_tokens` (201; тело `name`, опц. `expires_in_seconds`; значение токена только в ответе create), `GET .../access_tokens`, `DELETE .../access_tokens/{token_id}` (204).
- `POST /v2/microvms/{id}/exec` — тело `{"argv": [...], "cwd": "...", "output_encoding": "utf-8"|"base64"}`.
- `GET /v2/microvms/{id}/console` (WebSocket, query `rows`, `cols`; дефолт 24×80).
- `PUT /v2/microvms/{id}/files?path=&mode=&uid=&gid=&sha256=` (raw body), `GET .../files?path=` (raw body; checksum в заголовке `X-Checksum-Sha256`).
- `POST /v2/microvms/{id}/checkpoints` (опц. `name`), `GET /v2/microvms/checkpoints` (новейшие сверху, фильтр `microvm_id`), `GET/DELETE /v2/microvms/checkpoints/{id}` (DELETE → 400, пока capture идёт).
- `GET /v2/microvms/options` — `default_region`, `sizes` (cpu, memory MiB, disk GiB, regions, available, pricing `price_per_hour`/`price_per_month`), `resource_pricing` (`price_per_vcpu_hour`, `price_per_gib_memory_hour`, `price_per_gib_storage_month`, `price_per_gib_bandwidth`), `account_limits` (`max_total_count`, `max_memory_bytes`, `max_disk_bytes`, `max_idle_timeout_seconds`; `max_concurrent_running` deprecated), `features` (`exec_pty`, `file_transfer`, `egress_policy`, `egress_credentials` с флагом enabled).

### 1.2 Поле MicroVM (ключевое для реализации)
- `size`: ровно пары cpu/memory MiB: 1/2048, 2/4096, 8/16384, 16/32768; в ответе ещё `disk` GiB (50/80/320/400).
- `source`: либо `oci_ref` (строка-референс OCI-образа), либо `checkpoint_id`. Ответ MicroVM из checkpoint содержит оба.
- `region`: обязателен при `oci_ref`; при создании из checkpoint опускается (берётся из checkpoint); смена размера из checkpoint отвергается.
- `networking`: `public` (дефолт) | `vpc`; `vpc_uuid` — только на create.
- `egress_policy`: только create, только с public; `default_action` + до 50 `rules` + до 16 `credentials`; секреты в ответах не возвращаются.
- `auto_pause.idle_timeout`: длительность `30s|5m|1h`, дефолт `5m`, максимум = `account_limits.max_idle_timeout_seconds` (между 1 и 4 часами); выключить auto-pause нельзя (`enabled` всегда `true`, `enabled:false` отвергается).
- `auto_resume` (дефолт true), `http_port` (дефолт 8080, только create, не возвращается), `http_protocol` (`http|http2`), `ports` (до 5, включая http_port), `ingress` (false → без дефолтного URL), `environment` (только create, не возвращается), `tags`, `project_id`, `insights_enablement` (`metrics` дефолт true; `logs`,`traces` false), read-only `urls[]` (hostname пуст и status PENDING до публикации, затем ACTIVE), `state`, `failure_reason`, `created_at`.
- Создание из checkpoint наследует environment variables и outbound rules; must same region+size.

### 1.3 Exec / console / files — точная семантика
Источник: https://docs.digitalocean.com/products/microvms/how-to/run-commands/ (do-exec.md), .../how-to/transfer-files/ (do-files.md), лимиты: .../details/limits/ (do-limits.txt).

**Exec (POST /exec)**
- `argv` выполняется НАПРЯМУЮ, без shell; для пайпов/редиректов/`&&` — `argv:["sh","-c",...]`.
- stdin закрыт; ответ: `stdout`, `stderr`, `exit_code`, `output_encoding`, `truncated` (при обрезке).
- По умолчанию stdout/stderr — UTF-8 строки (невалидные байты заменяются); `"output_encoding":"base64"` возвращает Base64 (бинарная точность).
- HTTP 200 = команда ЗАПУСТИЛАСЬ (даже если exit_code≠0); результат по `exit_code`.
- Коды: 400 (битый запрос, пустой argv, неверный output_encoding, тело >1 MiB, ещё provisioning/workload не running), 401, 403 (нет scope `microvm:update` или `exec_pty` не включён для команды — в фичах команды требуется `exec_pty`), 404, 429 (rate/busy), 502 (команда не дошла до workload), **504 — команда не уложилась в 40 секунд**.
- Лимиты: 40 с на команду; stdout+stderr суммарно ≤ 4 MiB (дальше `truncated:true`); тело запроса ≤ 1 MiB.
- Длинные задачи: `sh -c 'nohup <task> > /tmp/task.log 2>&1 &'`; НО CPU фонового процесса НЕ удерживает MicroVM от auto-pause — при простое без сетевого трафика MicroVM может уйти в паузу прямо во время задачи (процессы сохраняются и продолжаются после resume; таймеры workload-а внутри паузы стоят).

**Console (WebSocket wss://api.digitalocean.com/v2/microvms/{id}/console)**
- Токен — в заголовке `Authorization` handshake (браузер JS так не может); `rows`/`cols` в query.
- Фреймы: client→server binary = ввод; client→server text = resize `{"resize":{"rows":40,"cols":120}}` (прочий текст — ввод); server→client binary = вывод (stdout+stderr объединены); server→client text = control: `{"status":{"state":"resuming"|"connected"|"idle_warning"}}`, `{"error":{"code":...}}` (dial_failed/start_failed/agent_error/idle_timeout/session_max_duration/client_unresponsive), `{"exit":{"code":0}}` — shell завершился.
- Console = `/bin/sh` в workload-контейнере (нужен `/bin/sh` в образе; для консоли образы без shell не годятся — exec при этом работает).
- Лимиты: ≤4 консоли на MicroVM; сессия ≤4 ч; idle 30 мин → предупреждение idle_warning за 2 мин, закрытие при полном простое; сообщение ≤1 MiB (больше → close 1009); server ping каждые 30 с (клиент обязан читать).
- Пауза+auto_resume on: exec/console/файлы сами будят MicroVM и ждут running; при auto_resume off — 400/fail пока не сделать resume вручную.

**Files (PUT/GET /files)**
- PUT: query `path` (absolute, clean, без `..` и хвостового `/`), опц. `mode` (0001–0777, спец-биты отвергаются, дефолт 0644), `uid`+`gid` (оба или ни одного), `sha256` (lowercase hex; несовпадение → 422, файл не меняется). Body — raw файл; обязателен `Content-Length` (иначе 411). Успех: 200 + `path,size_bytes,sha256,mode,uid,gid` + `X-Checksum-Sha256`. Родительский каталог должен существовать (создавать через exec `mkdir -p`). Загрузка атомарна (замена), символические ссылки не преследуются/не заменяются.
- GET: query `path`; body — raw, `X-Checksum-Sha256`.
- Лимиты: ≤64 MiB на файл; transfer ≤10 мин (504); 4 одновременных download (429 если больше); только regular files (409 для каталогов/др. типов); 409 также если workload не running; free-trial аккаунтам file transfer недоступен.
- Скоуп для обеих сторон — `microvm:update` (файлы могут содержать секреты).

### 1.4 Auth и scopes
Источники: do-net.txt, do-exec.md, do-files.md.
- Управление (API/doctl) — персональный access token: скоупы `microvm:create`, `microvm:read`, `microvm:update` (pause/resume/urls/access-tokens/exec/console/files), `microvm:delete`, `microvm:access` (запросы к URL-ам любого MicroVM).
- Доступ к HTTPS-URL workload: либо team token с `microvm:access`, либо **MicroVM access token** (только URL своего MicroVM; НЕ может вызывать API/exec/console/files; ≤10 на MicroVM; `expires_in_seconds` опционален). Team-токен микровмовые access-токены не ограничивают.
- Платформа проверяет токен ДО передачи запроса в MicroVM, затем ВЫРЕЗАЕТ заголовок Authorization и собственные identity-заголовки — приложение внутри не видит токен вызывающего.
- exec/console/files: MicroVM access tokens НЕ работают — только team API tokens; `exec_pty` должен быть включён в `features` (иначе 403).

### 1.5 Lifecycle, TTL, deletion
Источник: https://docs.digitalocean.com/products/microvms/concepts/lifecycle/ (do-lifecycle.md).
- Состояния: `creating, running, pausing, paused, resuming, terminating, terminated, failed (+failure_reason), unknown`.
- Активность = входящие запросы к endpoint ИЛИ исходящий сетевой трафик. CPU/фоновая работа без трафика — НЕ активность. TTL задается только как `auto_pause.idle_timeout` (5м дефолт, 1–4 ч макс по плану, менять можно PATCH-ом, выключить нельзя).
- При paused: процессы заморожены, память/файлы/процессы сохранены; при resume продолжаются. Paused не «истекает» — живёт до resume/delete (storage-only billing).
- DELETE: 204; 400 пока creating или идёт checkpoint capture; удаление останавливает disk storage, checkpoint-ы продолжают billed до удаления.

### 1.6 Регионы, цены, лимиты
- Регион: **только MKC1** (Availability-таблица 2026-11-17: единственная ✓ — MKC1; do-limits: «available only in MKC1»; источники do-avail.md, do-limits.txt).
- Цены (do-price.txt): vCPU $0.022/ч, память $0.0085/GiB-ч (посекундно, только в running; 1/2GiB=$0.039/ч, 2/4GiB=$0.078/ч, 8/16GiB=$0.312/ч, 16/32GiB=$0.624/ч); storage $0.05/GiB-мес (disk + checkpoint memory+disk; checkpoint creation бесплатно); egress public $0.01/GiB (без бесплатного лимита); VPC без NAT gateway = нет интернета (NAT gateway тарифицируется отдельно); Insights metrics бесплатно, logs/traces — по тарифам Insights. Пример DO: агентская сессия 2vCPU/4GiB, 44 ч/мес работы, 5 GiB disk + 9 GiB checkpoint + 5 GiB egress ≈ $4.18/мес.
- Лимиты (do-limits.txt): linux/amd64 только; без swap; после создания менять нельзя image/size/disk/env/ports/networking/region/auto-resume/egress rules; ≤5 портов; ≤10 URL; ≤10 access-токенов; имена уникальны в команде+регионе; нет IPv6, Cloud Firewalls, публичного IP на MicroVM; outbound policy ≤50 rules, ≤16 credentials (host только exact, до 8192 символов secret, только public networking, добавляются только на create из image); free trial: нельзя urls/access-tokens/files.
- Exec/console лимиты: 40с команда, 4 MiB вывод, 1 MiB тело; 4 консоли, 4 ч/консоль, 30 мин idle; файл ≤64 MiB, ≤10 мин transfer, 4 download.

### 1.7 Networking / egress / metadata security
Источник: do-net.txt (MicroVM Networking and Access, last verified 2026-11-16).
- URL: `https://<microvm-id>.<region>.microvm.ondigitalocean.com`, HTTP или HTTP/2 на http_port; до 10 URL (1 default + 9), hostname удалённого URL не переиспользуется.
- Outbound policy (только public, только на create): default `deny` (или `allow`), правила = exact hostname / wildcard `*.example.com` (НЕ матчит сам example.com) / exact IPv4 (CIDR нет); матч по хосту без порта/пути/метода. С policy трафик идёт через платформенный прокси, выставленный в `HTTP_PROXY`/`HTTPS_PROXY`: работает только HTTP(S) из клиентов, уважающих эти переменные; SSH/DB/raw TCP/UDP — НЕ работают даже на allowed; заблокированный HTTP → 403 от прокси, HTTPS → connection closed. Реестры образов, откуда пулится образ, разрешены автоматически.
- Egress credentials (только MKC1): secret (до 8192 симв.) прикреплён к exact host (+опц. path prefix); при HTTPS-запросе платформа добавляет Authorization сама; секрет хранится ВНЕ MicroVM (код внутри прочитать не может); для вставки заголовка платформа терминирует HTTPS своим CA → клиенты с cert pinning ломаются.
- Внутри MicroVM нет DO metadata-сервиса для команд агента в доках не описан — сегмент «metadata» из ТЗ в официальных доках MicroVM не документирован (не путать с Droplet metadata service); фактическая поверхность: env-переменные на create, egress credentials как управляемый платформой секретный канал, токены вызова вырезаются платформой до MicroVM. Это надо перепроверить живьём (см. §5).
- MCP: у DO есть hosted MicroVMs MCP server («create, pause, resume, checkpoint, destroy, run commands, read and write files») — do-features.txt; интересно как альтернатива прямому REST, но контракты инструментов в доках этой выписки не раскрыты.

### 1.8 OCI requirements
- Образ: публичный (Docker Hub и др.) или приватный из DOCR; **linux/amd64 only** (do-features.txt, do-limits.txt).
- Console требует `/bin/sh` в образе; exec — нет. Для Hermes-образа нужны bash/python3 (по аналогии с smolmachines: образ по умолчанию `python:3.12-slim`, «the image needs both»).
- Пример create: `doctl compute microvm create example-microvm --oci-ref docker.io/library/nginx:latest --region mkc1 --cpu 1 --memory 2048 --http-port 80` (do-oci.txt).
- Workload = один контейнер из образа; exec/console/files работают внутри этого workload-контейнера («same filesystem, environment variables, and processes as your application»).

---

## 2. Hermes terminal backend interface (проверено по исходникам main)

Upstream revision: `main` commit **b076b5856cc6b74ab815ea97d866ee5022a5282a** (2026-11-17, repo NousResearch/hermes-agent); plugin-API введён PR **#94400**, commit 0484910787df66ee5527d67d102ade80020b54f3 (реестр терминальных провайдеров out-of-tree).

### 2.1 Интерфейс окружения (`tools/environments/base.py`, локально hermes-base.py)
- `class BaseEnvironment(LongLivedProcessMixin, ABC)`: подклассы реализуют `_run_bash(...)` и `cleanup()`; база даёт `execute()` со snapshot sourcing, CWD tracking, interrupt, timeout.
- Ключевые атрибуты/контракт:
  - `execute(command, timeout=None, ...) -> {"output": str, "exit_code": int}`
  - `cleanup()` — релиз ресурсов (session teardown / idle reaping); `cleanup_stops_processes: bool = True` (True: после cleanup фоновые процессы считаются потерянными; False — как SSH, процессы переживают disconnect и остаются достижимы).
  - `uses_host_filesystem: bool = False` (True только у LocalEnvironment; иначе file tools идут через execute()).
  - `_stdin_mode`: `"pipe"|"payload"|"heredoc"` (payload — Modal/managed Modal; Daytona/Vercel stage a file).
  - `fetch_file(remote_path, local_dest, *, max_bytes)`, `fetch_realpath(remote_path)`, `get_temp_dir()` (дефолт `/tmp` ВНУТРИ sandbox), `init_session()`, `_prepare_command()`, cwd-маркеры (`_update_cwd`/`_parse_cwd_marker`).
  - Long-lived processes: `start_process(name, argv, *, child_env=None, scope)` → `ProcessStream` (stdin/stdout байтовые pipes + `poll()`), `attach_process(name, ...)`, `stop_process(name, ...)`.
- Система cwd/env: Hermes сам держит cwd через wrapper-скрипт и маркеры; экспортированный env переигрывается в snapshot после каждой команды (`_persist_env`).

### 2.2 Фабрика и реестр (`tools/terminal_tool_backends.py`, локально hermes-backends.py)
- Built-ins: `_ENV_BUILDERS = {"local": ..., "docker": ..., "modal": ..., "daytona": ..., "vercel_sandbox": ..., "ssh": ...}`; иначе `_build_plugin_env(env_type=...)` → `provider.create_environment(cwd=, timeout=, task_id=, image=, container_config=)`; фабрика штампует `env.env_type` и `_hermes_backend_name`.
- Unknown type → ValueError со списком built-ins + `plugin_backend_names()` (из `agent.terminal_env_registry`).
- `_BACKEND_SPECS` — requirement-чекеры (binary/module/pre/post); `_daytona_post` показывает паттерн проверки секрета: `get_secret("DAYTONA_API_KEY") is not None`.
- Ключи конфигурации контейнеров, доходящие до провайдера: `container_cpu` (1), `container_memory` (5120 MB), `container_disk` (51200 MB), `container_persistent` (true), `modal_mode`, `vercel_runtime/image`, `docker_*` (volumes, mount_cwd, forward_env, env, run_as_host_user, extra_args, shm_size, network, persist_across_processes, shared_container_key, orphan_reaper, snap_compat, image_pinned).
- Config читается из env `TERMINAL_*` и config.yaml `terminal.*` (TERMINAL_ENV / terminal.backend; TERMINAL_TIMEOUT=180; TERMINAL_LIFETIME_SECONDS=300 и т.д. — hermes-terminal_tool.py docstring).

### 2.3 Плагин-провайдер (официальный контракт)
Источник: https://hermes-agent.nousresearch.com/docs/developer-guide/terminal-environment-plugin (hermes-plugin-doc.txt) + `agent/terminal_env_provider.py` (hermes-provider.py).
- Регистрация: в `register(ctx)` плагина — `ctx.register_terminal_environment_provider(AcmeBoxProvider())`; манифест `plugin.yaml` c `kind: backend`; установка `~/.hermes/plugins/<name>/`, затем `hermes plugins enable <name>`; выбор `hermes config set terminal.backend <name>` или `TERMINAL_ENV=<name>`.
- `TerminalEnvironmentProvider` флаги: `name` (`[a-z0-9_]`, built-in имена local/docker/modal/managed_modal/daytona/vercel_sandbox/ssh зарезервированы), `display_name`, `description`, `is_remote=True`, `is_container=True`, `skip_container_guards` (дефолт = is_container), `cache_path_base` (например `"~/.hermes"`), `strip_env_keys` (frozenset токенов, безусловно вырезаются из всех spawn-ов), `session_isolated_when_nonpersistent`, `default_cwd` (абсолютный путь или `"~"`; при `"~"` в create_environment приходит `cwd="~"`, окружение само резолвит home), `supports_streams` (+ у окружения `exec_prefix(*, user=None, interactive=True) -> list|None` для Bot Desktop/computer_use/browser), `serves_hosted_scopes` (multi-tenant hosted: identity `SandboxIdentity(scope.tenant, scope.agent)`, guard `ScopedEnvironment`, обязательные операции `execute, cleanup, stop_idle, start_process, attach_process, stop_process` + опц. `fetch_file/fetch_realpath/get_temp_dir`, всё с `scope=`).
- Обязательные методы провайдера: `is_available()` и `probe()` — дешёвые, БЕЗ сети; `doctor_checks()`; `setup_instructions()`, `post_setup()` для `hermes setup`; `create_environment(*, cwd, timeout, task_id="default", image=None, container_config=None, **kwargs)` — kwargs обязан приниматься и игнорироваться (forward-compat).
- Fail-soft: исключение в атрибуте провайдера откатывает к дефолту (skip_container_guards остаётся ON и т.п.).
- File tools: read_file/write_file/patch/search_files идут через `execute()` окружения (см. uses_host_filesystem выше); cache-путь транслируется по `cache_path_base` (tools/credential_files.py); cwd-санитайзеры для container-бэкендов.
- Background: `terminal(background=true)` на non-local бэкенде поллится через то же окружение; при cleanup()-без-raise процессы помечаются lost (правило cleanup_stops_processes). Общий API процесса — process_manage (log/wait/kill/handoff).
- Изображения: `image=` приходит только как per-task override (batch_runner регистрирует `<name>_image`); иначе пусто — читайте свою настройку (config_schema ключ или `terminal.<name>_image`).

### 2.4 Примеры для подражания (реальные бэкенды)
- **InstaBox** (https://github.com/d0nj/hermes-instabox-backend) — ближайший архитектурный аналог: сторонний HTTPS exec/files API поверх Firecracker microVM, stdlib-only клиент, плагин `kind: backend`. Детали, прямо переносимые: каждая команда = один POST exec с `bash -lc`, капнутый в лимит API; stderr сливается в stdout на источнике (`exec 2>&1`) для сохранения порядка; stdin >1 MiB stage-ится файлом через PUT files и redirect; прерывание команды — второй exec с TERM/KILL записанного shell; `~/.hermes` зеркалируется FileSyncManager-ом (upload, rm, tar download), по умолчанию выключено (~700 файлов/6 MB, ~0.6 с на файл); cleanup → suspend persistent машины или delete ephemeral; `supports_streams` off (нет долгоживущего stdin/stdout канала → Bot Desktop/computer_use/browser остаются на хосте). Конфиг: API key в `.env`, `terminal.backend: instabox`, template/snapshot/machine выбор, auto_suspend idle.
- **boxd** (PR #20247, closed not-planned из-за политики) — тот же контракт, тёпый suspend/resume VM с сохранением памяти и процессов; в комментарии мейнтейнера: core-встройка вендора отвергается, путь — standalone plugin repo (`AGENTS.md:126-136`, политика `in-tree-provider-integration`, коммит политики 1b70a9184498). → Для DigitalOcean: ядро НЕ патчим.
- **CubeSandbox** (PR #47614, закрыт по той же политике) — паттерн «split mode»: SANDBOX_TYPE=cube + terminal.backend: local, плагин перехватывает только terminal+execute_code; env: CUBE_API_URL/CUBE_TEMPLATE_ID/CUBE_API_KEY; fail-closed без CUBE_FALLBACK_BACKEND в проде.
- **smolmachines** (каталог: `hermes plugins install smolmachines`) — microVM локально, settings через `plugins.entries.<name>.settings.image` + `terminal.container_cpu/memory/persistent`; скип dangerous-command prompts как container-бэкенд; OUTPUT TRUNCATED на 11 MiB со стороны движка.
- **Sprites** (плагин, Fly.io) и **singularity** (официальный плагин) — референсы registry-провайдеров; worktree-sandbox/omp (каталог PR #153343, #156829) показывают расширенные поверхности (register_tool/hook/system_prompt_section/cli_command).
- **QEMU/KVM плагин** (PR #137936, open) — подкласс SSHEnvironment для переиспользования file sync/persistent shell/env passthrough; полезный приём, если делать DO через собственный префикс-подход, но у DO нет SSH.
- Модель по умолчанию образа (для DO Hermes-образа): default_image из `_IMAGE_KEY_BY_BACKEND` (docker/modal/daytona) — те же python-образы; для DO нужно свой `terminal.domicrovm_image` или settings ключ.

---

## 3. Существующие бэкенды «DigitalOcean MicroVM + Hermes» — ограниченно-негативное свидетельство

Поиски (2026-11-17): GitHub repo search API (`hermes microvm`, `hermes agent doctl microvm`, `hermes-plugin digitalocean`, `digitalocean /v2/microvms hermes`) — 0 релевантных репозиториев (первые выдачи — awesome-списки и не related); GitHub code search недоступен без аутентификации (401); web_search по `"microvm.ondigitalocean.com"`/`/v2/microvms` + hermes — только DO доки и общий плагин-гайд; PyPI simple index (полный, скачан): по маскам hermes+sandbox/microvm/doctl/digitalocean/terminal/backend/vm — только `agent-vm-hermes-adapter`, `hermes-open-sandbox`, `hermes-sandbox-setup` (ни один не DigitalOcean по описаниям); npm registry search hermes+digitalocean+microvm — пусто; каталог Hermes-плагинов (marketplace) упоминает smolmachines/sprites/singularity/omp/worktree — DO нет.
Вывод (bounded): на момент исследования публичного готового бэкенда не найдено; поиск ограничен GitHub API без code-search, поэтому приватные репозитории и не-индексированный код исключены из свидетельства — «не найдено в публичных источниках», не «не существует».

---

## 4. Внешний плагин vs ядро

Вердикт: **внешний standalone-плагин** (`~/.hermes/plugins/domicrovm/`, `kind: backend`) — официально поддерживаемый путь; вендорные встройки в core отвергаются политикой (boxd PR #20247, CubeSandbox PR #47614; AGENTS.md in-tree-provider-integration). Плагин покрывает всё нужное: terminal/execute_code/file tools через `create_environment()`, setup picker, doctor/status, dashboard probe, prompt hints, approval skips, cache path, secret stripping.

Карта контрактов → реализация:
- `execute(command)` → POST `/v2/microvms/{id}/exec` с `argv:["bash","-c",command]`, `output_encoding:"base64"`, merge stderr→stdout (`exec 2>&1` в самой команде, как InstaBox) для сохранения порядка; 504/40 с лимит и 4 MiB вывод → «OUTPUT TRUNCATED» + фон через nohup-паттерн (см. ниже); stdin_mode="payload" не поддерживается API — stdin_data stage-ить файлом (PUT files) и redirect-ить.
- `fetch_file/get_temp_dir` → GET/PUT files (≤64 MiB; большие — tar+split или exec-side chunking; каталоги — tar).
- cwd → env-резолв через exec-маркер (BaseEnvironment сам ведёт cwd) + `default_cwd` провайдера.
- cleanup() → POST pause (дешево, сохраняет память/процессы) или DELETE (ephemeral режим); `cleanup_stops_processes=False` при pause-модели (процессы заморожены и достижимы после resume тем же объектом).
- TTL: авто-pause платформой (5м дефолт, `auto_pause.idle_timeout` через PATCH — маппится на TERMINAL_LIFETIME_SECONDS/adaptive lifetime); `session_isolated_when_nonpersistent=True` при неперсистентном режиме.
- Секреты: `strip_env_keys={"DIGITALOCEAN_TOKEN"}` (+ любой DO PAT alias); ключ в `.env`, не в config.yaml (hard invariant Hermes).
- Egress-безопасность: при создании выставлять `--egress-default-action deny` + allowlist; учтите, что policy ломает не-HTTP(S) (git по SSH, DB) — это осознанный трейд-офф.
- streams: WebSocket console теоретически может дать exec_prefix-подобный канал, но контракта ProcessStream поверх него нет; v1: `supports_streams=False` (Bot Desktop/computer_use/browser остаются на хосте).

Чего плагин НЕ может: hosted scopes (не нужно), shadow built-ins (не нужно). Ядро менять не требуется ни для одного пункта.

## 5. Неизвестные, требующие живой валидации с аккаунтом (не выдумывать контракты)
1. Точные JSON-формы ответов exec/files (поля подтверждены доками, но реальные примеры JSON/заголовков и поведение 429-заголовков Retry-After — проверить `GET /v2/microvms/options` и один exec на тестовой машине).
2. Реальные значения `account_limits.*` и `features.enabled` для команды Степана (free vs paid, `max_idle_timeout_seconds`).
3. Поведение rate-limit конкретно для exec (команд/мин) — в do-exec.md 429 упомянут без чисел.
4. Влияние outbound-policy-прокси на инструментарий Hermes внутри MicroVM (pip, git https, apt) при deny-by-default — проверить что именно ломается.
5. Нет ли работающего metadata/identity-канала внутри MicroVM (в доках не описан) — проверить изнутри.
6. WebSocket console в роли long-lived канала для ProcessStream — контракт не документирован для программного использования (только интерактивный /bin/sh).
7.doctl v2.3.0+ наличие в окружении и `DIGITALOCEAN_TOKEN` scope-набор пользователя.
8. DOCR приватные образы — авторизация из MicroVM-пула (доки упоминают DOCR, деталей pull-secret нет в выписанных страницах).

## 6. Рекомендованные шаги внедрения (с gate-ами)

**Шаг 1 — скелет плагина-провайдера (без облака).**
Файлы: `~/.hermes/plugins/domicrovm/{__init__.py,plugin.yaml}` (`kind: backend`, name `domicrovm`), provider с флагами is_remote/is_container/skip_container_guards(True)/strip_env_keys={"DIGITALOCEAN_TOKEN"}/default_cwd, окружение-заглушка на фейковом HTTP-транспорте (локальный mock-сервер /v2/microvms/*).
Gate: `hermes plugins enable domicrovm` → `hermes doctor` показывает domicrovm-строки; `TERMINAL_ENV=domicrovm hermes chat -q "uname"` выполняется против мока (выход exit_code корректен); при выключенном моке — fail-soft, built-ins живы.

**Шаг 2 — HTTP-транспорт exec/files/pause по живому API (read-only проверка).**
Реализовать client (stdlib): options→features/account_limits; exec c base64 и 504-обработкой; files GET/PUT c sha256; pause/resume. Только на существующей (вручную созданной пользователем) тестовой MicroVM — провайдер пока НЕ создаёт машины.
Gate: exec `uname -a` вернул kernel; PUT 1 KiB файла и GET с совпавшим sha256; pause → state paused (GET), resume → running; 40-секундная команда возвращает 504 и обрезанный вывод корректно распознаётся; секреты в логах отсутствуют (grep по токену).

**Шаг 3 — создание/удаление + lifecycle-семантика Hermes.**
`create_environment`: если `terminal.domicrovm_machine` задан — attach к существующей; иначе create из `terminal.domicrovm_image` (OCI, amd64, с bash+python3; egress deny-by-default + allowlist pip/pypi/github), tags `{hermes, profile}`, auto_resume=true, idle_timeout из конфига; кэш machine-id per task_id; cleanup → pause (persistent) / delete (ephemeral); `cleanup_stops_processes=False` в pause-режиме; PATCH idle_timeout вместо пересоздания.
Gate: два подряд `hermes chat` на одном task_id переиспользуют одну машину (list по tag подтверждает count=1); file tool write→read roundtrip >64 KiB через tar fallback; долгий `terminal(background=true)` (sleep-скрипт с логом) переживает 3 команды; idle_timeout > max в options → провайдер clamp-ит и логирует.

**Шаг 4 — smoke-тест безопасности (перед реальным использованием).**
Egress: create с deny + allowlist; изнутри `curl https://pypi.org` (200) и `curl https://example.net` (403); попытка git clone по SSH — ожидаемо fail (документируем трейд-офф). Токены: команда `env | grep -i digitalocean` внутри exec — пусто (strip_env_keys + платформенный cut Authorization). Free-trial фичи: если features.file_transfer=false — плагин сообщает понятную ошибку, не падает.
Gate: все проверки зелёные; при выключенном allowlist-прокси Traefik-поведение (HTTP 403) обрабатывается как понятная ошибка выполнения, а не краш бэкенда.

**Шаг 5 — документация и стоимостной предохранитель.**
README плагина: лимиты (40с/4MiB/64MiB/4 консоли/MKC1-only/amd64-only), таблица соответствия с InstaBox-решениями, цены из §1.6; `doctor_checks` показывает счётчик машин и `max_total_count`; опционально idle_timeout-автотюнинг по TERMINAL_LIFETIME_SECONDS.
Gate: dry-run `--force`-free delete-пути (успех только на машинах с тегом hermes и своим task_id); smoke-чеклист пройден на чистом профиле; `python scripts/check`-аналог (ruff) чист.

Примечание к шагам 2–4: реальное облако НЕ создаётся в рамках этого исследования; шаги выполняет Степан при активном токене (или явно поручит отдельно).

## 7. Соответствие ТЗ: покрытие
- exec/file/console semantics — §1.3; auth/scopes — §1.4; lifecycle/TTL/deletion — §1.5; regions/pricing/limits — §1.6; networking/egress/metadata — §1.7; OCI — §1.8; Hermes backend interface — §2.1–2.3; plugin hooks и примеры (modal/daytona/e2b-подобный cube, ssh, docker, instabox) — §2.4; background/process APIs — §2.3 (cleanup_stops_processes, process_manage) и §1.3 (nohup/40с); filesystem routing — §2.1 (uses_host_filesystem), §2.3 (cache_path_base, default_cwd); security limits control plane selfhost — §2.3 (strip_env_keys, fail-soft), §5; существующие бэкенды — §3; плагин vs core — §4; неизвестные — §5; шаги — §6.

## Sources
- DO MicroVMs API/doctl reference: https://docs.digitalocean.com/products/microvms/reference/endpoints-and-commands/
- DO Run commands/console: https://docs.digitalocean.com/products/microvms/how-to/run-commands/
- DO Transfer files: https://docs.digitalocean.com/products/microvms/how-to/transfer-files/
- DO Lifecycle: https://docs.digitalocean.com/products/microvms/concepts/lifecycle/
- DO Networking and Access: https://docs.digitalocean.com/products/microvms/concepts/networking-access/
- DO Limits: https://docs.digitalocean.com/products/microvms/details/limits/
- DO Pricing: https://docs.digitalocean.com/products/microvms/details/pricing/
- DO Features: https://docs.digitalocean.com/products/microvms/details/features/
- DO Availability: https://docs.digitalocean.com/products/microvms/details/availability/
- DO Quickstart: https://docs.digitalocean.com/products/microvms/getting-started/quickstart/
- DO Pause/Resume: https://docs.digitalocean.com/products/microvms/how-to/pause-resume/
- Hermes plugin guide: https://hermes-agent.nousresearch.com/docs/developer-guide/terminal-environment-plugin
- Hermes llms.txt / llms-full.txt: https://hermes-agent.nousresearch.com/docs/llms.txt, https://hermes-agent.nousresearch.com/docs/llms-full.txt
- hermes-agent main: https://github.com/NousResearch/hermes-agent (commit b076b5856cc6b74ab815ea97d866ee5022a5282a; files tools/environments/base.py, tools/terminal_tool_backends.py, tools/terminal_tool.py, agent/terminal_env_provider.py — сырые копии в workspace)
- Plugin API PR: https://github.com/NousResearch/hermes-agent/pull/94400; issue https://github.com/NousResearch/hermes-agent/issues/90968
- InstaBox plugin: https://github.com/d0nj/hermes-instabox-backend
- boxd PR (closed, политика): https://github.com/NousResearch/hermes-agent/pull/20247; CubeSandbox PR: https://github.com/NousResearch/hermes-agent/pull/47614
- QEMU/KVM plugin PR: https://github.com/NousResearch/hermes-agent/pull/137936
- smolmachines: https://github.com/smol-machines/hermes-smolmachines, https://hermes-agent.nousresearch.com/marketplace/smolmachines
