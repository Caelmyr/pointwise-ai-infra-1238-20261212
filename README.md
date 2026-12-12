# CleanPressure 洁净室压差漂移与放行台

CleanPressure 把仪表漂移诊断、固定放行策略和实际门禁开门连成一条值班组可直接
执行的流程：主表读数减去共用走廊参考消除共同漂移，再与便携参考对拍形成分区证据，
按唯一固定策略生成放行计划，最后由 SQLite 账本驱动的门禁逐区核验开门。

## 固定放行策略

系统只实现一种可执行策略 **`zone_scoped`**（见
`src/cleanpressure/release_policy.py`）。调用方无法通过 CLI 参数或 HTTP 请求字段
切换到 `suite`：传入任何其它策略都会被 `PolicyError` / HTTP 400 拒绝。计划、状态与
`/api/policy` 都公开实际采用的策略、套间范围（A/B/C/D）、规则代与证据结果。

- A/B/C 修正压差 12/15/18 Pa（≥10 Pa 下限）立即签发凭证并开门；
- D 缺便携参考时保持封闭，补齐 10 Pa 参考后只追加 D 的增量计划，A/B/C 原回执不变；
- 主表与走廊同时上漂 100 Pa 时修正压差不变；主表、走廊、便携共同正增益时健康结论
  不变；乱序、完全重送、不同微批切分都不改变按区结果；
- 同修订异读数、缺参考、非有限值一律不作为正常读数，相关区域进入隔离集。

## 本机验证

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
PYTHONPATH=src python3 -m cleanpressure demo
PYTHONPATH=src python3 -m cleanpressure bench --items 2000
PYTHONPATH=src python3 -m cleanpressure fuzz --iterations 40

# 联合验收 A（漂移诊断）+ B（门禁执行），可复现脚本：
scripts/acceptance.sh cli     # 全流程走 CLI
scripts/acceptance.sh http    # 全流程走标准库 HTTP 服务
```

Python 3.11，无第三方依赖，HTTP 默认端口 24631。

## 值班命令（CLI）

```bash
# 诊断（含共同偏移/增益/乱序/重送不变量）
python3 -m cleanpressure diagnose r12             # 内置样例：D 缺参考
python3 -m cleanpressure diagnose r12:complete    # D 补齐 10 Pa
python3 -m cleanpressure diagnose fixtures/partial.ndjson

# 计划与门禁（持久化到 SQLite，重启一致）
python3 -m cleanpressure plan r12 --db var/cp.sqlite3
python3 -m cleanpressure open  <plan_id> --db var/cp.sqlite3
python3 -m cleanpressure open  <plan_id> --db var/cp.sqlite3   # 重发：返回原回执
python3 -m cleanpressure authorize <plan_id> D --db var/cp.sqlite3  # 封闭区拒绝
python3 -m cleanpressure receipt <plan_id> --db var/cp.sqlite3      # 重启后读回执
python3 -m cleanpressure access --db var/cp.sqlite3
python3 -m cleanpressure rule v2 --register --activate --db var/cp.sqlite3
python3 -m cleanpressure policy --db var/cp.sqlite3

# 显式请求切换策略会被拒绝
python3 -m cleanpressure plan r12 --strategy suite   # exit 2, strategy_not_selectable
```

## HTTP 接口（标准库 http.server）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/healthz` `/routes` `/api/policy` | 健康检查、路由、固定策略与活动规则代 |
| POST | `/api/pressure/diagnose` | 漂移诊断与隔离集 |
| POST | `/api/pressure/plan` | 生成并持久化计划（`strategy` 字段只能等于固定策略） |
| POST | `/api/releases/{id}/open` | 实际开门；重发返回原回执，不重复记账 |
| GET | `/api/releases/{id}/receipt` | 重启/回拨后读历史回执 |
| POST | `/api/releases/{id}/authorize/{zone}` | 逐区入场核验（封闭区/错区 403） |
| GET | `/api/access` `/api/ledger` | 门禁记录与账本一致性 |
| POST | `/api/rules/{v}/register` `/api/rules/{v}/activate` | 规则代注册/切换 |

规则回拨后，旧规则代计划开门返回 409 `stale_generation`，但其历史回执仍可通过
`/receipt` 读取。

## 可选容器

```bash
docker compose up --build
docker compose exec -T app env PYTHONPATH=/app/src python3 -m unittest discover -s tests -p "test_*.py" -v
docker compose down --remove-orphans
```
